import os
import shutil
import subprocess
import tempfile
import time
import unittest

import motion_cleanup

GRAY_NOISE = "color=c=0x606060:s=1280x720:r=25,noise=alls=10:allf=t"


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
        make_video(cls.still, GRAY_NOISE)
        make_video(cls.brightening, GRAY_NOISE + ",eq=brightness=0.025*t:eval=frame")
        make_video(cls.moving, GRAY_NOISE + "[bg];color=c=white:s=110x160:r=25[box];"
                               "[bg][box]overlay=x='mod(t*150,1100)':y=300")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.src)

    def analyze(self, path):
        return motion_cleanup.analyze(path, pixel_threshold=20, area_threshold=0.005, full=True)

    def test_still_scene_with_sensor_noise_has_no_motion(self):
        has_motion, frames, peak = self.analyze(self.still)
        self.assertFalse(has_motion)
        self.assertGreaterEqual(frames, 10)
        self.assertLess(peak, 0.005)

    def test_overall_brightness_change_is_not_motion(self):
        has_motion, _, _ = self.analyze(self.brightening)
        self.assertFalse(has_motion)

    def test_moving_object_is_motion(self):
        has_motion, _, peak = self.analyze(self.moving)
        self.assertTrue(has_motion)
        self.assertGreater(peak, 0.02)

    def test_unreadable_file_is_not_judged(self):
        broken = os.path.join(self.src, "broken.mp4")
        with open(broken, "wb") as f:
            f.write(b"\x00" * 754)
        has_motion, frames, _ = self.analyze(broken)
        self.assertIsNone(has_motion)
        self.assertEqual(frames, 0)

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

    def test_recently_written_files_are_skipped(self):
        with tempfile.TemporaryDirectory() as rec:
            for name in ("a.mp4", "b.mp4"):
                shutil.copy(self.still, os.path.join(rec, name))
            self.assertEqual(motion_cleanup.finished_recordings(rec, min_age=60), [])


if __name__ == "__main__":
    unittest.main()
