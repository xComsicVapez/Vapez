import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

import motion_cleanup

GRAY_NOISE = "color=c=0x606060:s=1280x720:r=25,noise=alls=10:allf=t"
TEXTURE = ("nullsrc=s=640x360:r=25,geq=lum='65+90*X/W+10*sin(Y/9)':cb=128:cr=128,"
           "noise=alls=10:allf=t")


def make_video(path, filters, seconds=12):
    """Encodes a clip the way the Pi records: H.264, a keyframe every second, fragmented MP4."""
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", filters, "-t", str(seconds),
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
         "-g", "25", "-keyint_min", "25", "-sc_threshold", "0",
         "-movflags", "+frag_keyframe+empty_moov+default_base_moof", path],
        check=True,
    )


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required")
class MotionCleanupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = tempfile.mkdtemp()
        cls.still = os.path.join(cls.src, "still.mp4")
        cls.brightening = os.path.join(cls.src, "brightening.mp4")
        cls.moving = os.path.join(cls.src, "moving.mp4")
        cls.exposure = os.path.join(cls.src, "exposure.mp4")
        cls.lamp = os.path.join(cls.src, "lamp.mp4")
        cls.corner = os.path.join(cls.src, "corner.mp4")
        make_video(cls.still, GRAY_NOISE)
        make_video(cls.brightening, GRAY_NOISE + ",eq=brightness=0.025*t:eval=frame")
        make_video(cls.moving, GRAY_NOISE + "[bg];color=c=white:s=110x160:r=25[box];"
                               "[bg][box]overlay=x='mod(t*150,1100)':y=300")
        # Auto exposure adjusting over two seconds: on a textured scene bright and dark areas
        # change by different amounts, which a brightness offset alone can't cancel.
        make_video(cls.exposure, TEXTURE + ",eq=contrast='1+0.4*clip(t-4,0,2)':"
                                 "brightness='0.04*clip(t-4,0,2)':eval=frame")
        # A lamp on the left switches on between two keyframes and stays on.
        make_video(cls.lamp, GRAY_NOISE + "[bg];color=c=0x9a9a9a:s=640x720:r=25[lamp];"
                             "[bg][lamp]overlay=x=0:y=0:enable='gte(t,5.5)'")
        # Something moving only in the right quarter, e.g. curtains.
        make_video(cls.corner, GRAY_NOISE + "[bg];color=c=white:s=110x160:r=25[box];"
                               "[bg][box]overlay=x='1000+mod(t*90,150)':y='200+mod(t*70,200)'")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.src)

    def analyze(self, path, **kwargs):
        return motion_cleanup.analyze(path, pixel_threshold=20, area_threshold=0.005, full=True, **kwargs)

    def test_still_scene_with_sensor_noise_has_no_motion(self):
        result = self.analyze(self.still)
        self.assertFalse(result.has_motion)
        self.assertGreaterEqual(result.frames, 10)
        self.assertLess(result.peak, 0.005)

    def test_overall_brightness_change_is_not_motion(self):
        self.assertFalse(self.analyze(self.brightening).has_motion)

    def test_exposure_change_on_textured_scene_is_not_motion(self):
        result = self.analyze(self.exposure)
        self.assertFalse(result.has_motion)
        self.assertEqual(result.motion_seconds, [])

    def test_light_switching_on_once_is_not_motion(self):
        result = self.analyze(self.lamp)
        self.assertEqual(result.motion_seconds, [6])
        self.assertFalse(result.has_motion)

    def test_moving_object_is_motion(self):
        result = self.analyze(self.moving)
        self.assertTrue(result.has_motion)
        self.assertGreater(result.peak, 0.02)
        self.assertGreaterEqual(len(result.motion_seconds), 10)

    def test_ignore_zone(self):
        self.assertTrue(self.analyze(self.corner).has_motion)
        self.assertFalse(self.analyze(self.corner, zones=[(0.75, 0, 0.25, 1)]).has_motion)
        self.assertTrue(self.analyze(self.moving, zones=[(0.75, 0, 0.25, 1)]).has_motion)

    def test_scattered_pixel_noise_is_ignored(self):
        w, h = motion_cleanup.DEFAULT_WIDTH, motion_cleanup.DEFAULT_HEIGHT
        prev = bytes([100]) * (w * h)
        speckle = bytearray(prev)
        for i in range(0, w * h, 37):
            speckle[i] = 200
        self.assertEqual(motion_cleanup.changed_fraction(prev, bytes(speckle), 20), 0.0)

        blob = bytearray(prev)
        for row in range(10, 16):
            blob[row * w + 30:row * w + 36] = bytes([200]) * 6
        self.assertAlmostEqual(motion_cleanup.changed_fraction(prev, bytes(blob), 20), 36 / (w * h))

    def test_unreadable_file_is_not_judged(self):
        broken = os.path.join(self.src, "broken.mp4")
        with open(broken, "wb") as f:
            f.write(b"\x00" * 754)
        result = self.analyze(broken)
        self.assertIsNone(result.has_motion)
        self.assertEqual(result.frames, 0)

    def test_process_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            rec = os.path.join(tmp, "cam")
            os.mkdir(rec)
            state = os.path.join(tmp, "state", "state.json")
            old = time.time() - 3600
            files = {
                "2026-12-14_07-00-00-000000.mp4": self.still,
                "2026-12-14_07-10-00-000000.mp4": self.moving,
                "2026-12-14_07-20-00-000000.mp4": self.brightening,
                "2026-12-14_07-30-00-000000.mp4": self.still,  # newest: still being recorded
            }
            for name, source in files.items():
                dest = os.path.join(rec, name)
                shutil.copy(source, dest)
                os.utime(dest, (old, old))

            deleted, kept = motion_cleanup.process_directory(rec, state, 20, 0.005, 60, dry_run=True)
            self.assertEqual((deleted, kept), (2, 1))
            self.assertEqual(sorted(os.listdir(rec)), sorted(files))
            self.assertFalse(os.path.exists(state))

            deleted, kept = motion_cleanup.process_directory(rec, state, 20, 0.005, 60, dry_run=False)
            self.assertEqual((deleted, kept), (2, 1))
            self.assertEqual(sorted(os.listdir(rec)),
                             ["2026-12-14_07-10-00-000000.mp4", "2026-12-14_07-30-00-000000.mp4"])

            # The kept file is remembered and not decoded again.
            self.assertEqual(motion_cleanup.process_directory(rec, state, 20, 0.005, 60, dry_run=False), (0, 0))

            # Different settings, or a newer detector version, check kept files again.
            self.assertEqual(
                motion_cleanup.process_directory(rec, state, 20, 0.005, 60, dry_run=False, min_motion_seconds=3),
                (0, 1))
            with open(state) as f:
                saved = json.load(f)
            saved["2026-12-14_07-10-00-000000.mp4"]["settings"][0] = 1
            with open(state, "w") as f:
                json.dump(saved, f)
            self.assertEqual(
                motion_cleanup.process_directory(rec, state, 20, 0.005, 60, dry_run=False, min_motion_seconds=3),
                (0, 1))

    def test_recently_written_files_are_skipped(self):
        with tempfile.TemporaryDirectory() as rec:
            for name in ("a.mp4", "b.mp4"):
                shutil.copy(self.still, os.path.join(rec, name))
            self.assertEqual(motion_cleanup.finished_recordings(rec, min_age=60), [])


if __name__ == "__main__":
    unittest.main()
