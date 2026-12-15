import io
import os
import random
import shutil
import struct
import subprocess
import tempfile
import unittest

import fmp4_index


def encode(path, movflags, seconds=8):
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=25", "-t", str(seconds),
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
         "-g", "25", "-keyint_min", "25", "-sc_threshold", "0", "-movflags", movflags, path],
        check=True,
    )


def probe_duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         check=True, capture_output=True, text=True).stdout
    return float(out)


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required")
class Fmp4IndexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        # Same layout MediaMTX writes: ftyp, moov, then one moof/mdat per keyframe, default-base-is-moof.
        cls.fragmented = os.path.join(cls.tmp.name, "fragmented.mp4")
        encode(cls.fragmented, "+frag_keyframe+empty_moov+default_base_moof")
        cls.absolute_offsets = os.path.join(cls.tmp.name, "absolute.mp4")
        encode(cls.absolute_offsets, "+frag_keyframe+empty_moov")
        cls.regular = os.path.join(cls.tmp.name, "regular.mp4")
        encode(cls.regular, "+faststart")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def virtual_bytes(self, path, index):
        with open(path, "rb") as f:
            return b"".join(index.read(f, 0, index.virtual_size - 1))

    def test_index_lists_every_fragment(self):
        index = fmp4_index.build_index(self.fragmented)
        self.assertIsNotNone(index)
        sidx = index.sidx
        self.assertEqual(sidx[4:8], b"sidx")
        _, _, timescale, earliest, first_offset, _, count = struct.unpack_from(">IIIQQHH", sidx, 8)
        self.assertEqual(count, 8)
        self.assertEqual(first_offset, 0)
        refs = [struct.unpack_from(">III", sidx, 40 + i * 12) for i in range(count)]
        self.assertEqual(len(sidx), 40 + count * 12)
        with open(self.fragmented, "rb") as f:
            fragment_bytes = sum(b[2] for b in fmp4_index._boxes(f, 0, os.path.getsize(self.fragmented))
                                 if b[1] in (b"moof", b"mdat"))
        self.assertEqual(sum(r[0] for r in refs), fragment_bytes)
        self.assertAlmostEqual(sum(r[1] for r in refs) / timescale, 8.0, places=1)
        self.assertTrue(all(r[2] == fmp4_index.SAP_KEYFRAME for r in refs))

    def test_indexed_file_plays_and_matches_original(self):
        index = fmp4_index.build_index(self.fragmented)
        data = self.virtual_bytes(self.fragmented, index)
        self.assertEqual(len(data), index.virtual_size)
        with open(self.fragmented, "rb") as f:
            original = f.read()
        self.assertEqual(data[:index.head_end] + data[index.head_end + len(index.sidx):], original)

        out = os.path.join(self.tmp.name, "indexed.mp4")
        with open(out, "wb") as f:
            f.write(data)
        self.assertAlmostEqual(probe_duration(out), probe_duration(self.fragmented), places=2)
        decode = subprocess.run(["ffmpeg", "-v", "error", "-i", out, "-f", "null", "-"], capture_output=True, text=True)
        self.assertEqual(decode.returncode, 0, decode.stderr)
        self.assertEqual(decode.stderr, "")

    def test_ranges_match_full_virtual_file(self):
        index = fmp4_index.build_index(self.fragmented)
        full = self.virtual_bytes(self.fragmented, index)
        sidx_end = index.head_end + len(index.sidx)
        edges = [0, index.head_end - 1, index.head_end, sidx_end - 1, sidx_end, index.virtual_size - 1]
        rng = random.Random(1)
        ranges = [(a, b) for a in edges for b in edges if a <= b]
        ranges += [tuple(sorted(rng.sample(range(index.virtual_size), 2))) for _ in range(50)]
        with open(self.fragmented, "rb") as f:
            for start, end in ranges:
                got = b"".join(index.read(f, start, end, chunk_size=777))
                self.assertEqual(got, full[start:end + 1], (start, end))

    def test_files_that_cannot_be_indexed_safely(self):
        self.assertIsNone(fmp4_index.build_index(self.regular))
        self.assertIsNone(fmp4_index.build_index(self.absolute_offsets))
        junk = os.path.join(self.tmp.name, "junk.mp4")
        with open(junk, "wb") as f:
            f.write(os.urandom(5000))
        self.assertIsNone(fmp4_index.build_index(junk))
        truncated = os.path.join(self.tmp.name, "truncated.mp4")
        with open(self.fragmented, "rb") as f:
            data = f.read()
        with open(truncated, "wb") as f:
            f.write(data[:-1000])
        self.assertIsNone(fmp4_index.build_index(truncated))

    def test_recording_still_being_written(self):
        with open(self.fragmented, "rb") as f:
            data = f.read()
            boxes = list(fmp4_index._boxes(f, 0, len(data)))
        moofs = [b for b in boxes if b[1] == b"moof"]
        sixth = moofs[5]
        cuts = {
            "inside mdat": sixth[0] + sixth[2] + 100,
            "after moof": sixth[0] + sixth[2],
            "inside moof": sixth[0] + 20,
        }
        for label, cut in cuts.items():
            with self.subTest(label):
                partial = os.path.join(self.tmp.name, "partial.mp4")
                with open(partial, "wb") as f:
                    f.write(data[:cut])
                self.assertIsNone(fmp4_index.build_index(partial))
                index = fmp4_index.build_index(partial, partial=True)
                self.assertIsNotNone(index)
                self.assertEqual(index.file_size, sixth[0])
                self.assertEqual(struct.unpack_from(">H", index.sidx, 38)[0], 5)

                out = os.path.join(self.tmp.name, "partial-indexed.mp4")
                with open(out, "wb") as f:
                    f.write(self.virtual_bytes(partial, index))
                self.assertAlmostEqual(probe_duration(out), 5.0, places=1)
                decode = subprocess.run(["ffmpeg", "-v", "error", "-i", out, "-f", "null", "-"],
                                        capture_output=True, text=True)
                self.assertEqual(decode.returncode, 0, decode.stderr)
                self.assertEqual(decode.stderr, "")


class IndexReadTest(unittest.TestCase):
    def test_read_splices_sidx(self):
        index = fmp4_index.Index(head_end=4, sidx=b"SIDX", file_size=10)
        f = io.BytesIO(b"0123456789")
        self.assertEqual(b"".join(index.read(f, 0, 13)), b"0123SIDX456789")
        self.assertEqual(b"".join(index.read(f, 3, 9, chunk_size=2)), b"3SIDX45")


if __name__ == "__main__":
    unittest.main()
