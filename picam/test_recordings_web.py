import http.client
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

import fmp4_index
import recordings_web

NAME = "2026-12-14_07-39-46-017595.mp4"


class ParseRangeTest(unittest.TestCase):
    def test_ranges(self):
        cases = {
            "bytes=0-": (0, 999),
            "bytes=0-1": (0, 1),
            "bytes=500-": (500, 999),
            "bytes=900-5000": (900, 999),
            "bytes=-100": (900, 999),
            "bytes=-5000": (0, 999),
        }
        for header, expected in cases.items():
            self.assertEqual(recordings_web.parse_range(header, 1000), expected, header)

    def test_unsatisfiable_or_invalid(self):
        for header in ("bytes=1000-", "bytes=5-2", "bytes=-", "bytes=0-1,5-9", "items=0-1", "bytes=-0"):
            self.assertIsNone(recordings_web.parse_range(header, 1000), header)
        self.assertIsNone(recordings_web.parse_range("bytes=0-", 0))


class HumanDurationTest(unittest.TestCase):
    def test_short_clips_show_seconds(self):
        self.assertEqual(recordings_web.human_duration(20.4), "20 sec")
        self.assertEqual(recordings_web.human_duration(600), "10 min")


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.rec = os.path.join(cls.tmp.name, "cam")
        os.mkdir(cls.rec)
        cls.data = os.urandom(3 * 1024 * 1024 + 123)
        with open(os.path.join(cls.rec, NAME), "wb") as f:
            f.write(cls.data)
        with open(os.path.join(cls.tmp.name, "secret.mp4"), "wb") as f:
            f.write(b"secret")
        handler = recordings_web.make_handler(cls.rec, "http://example/cam")
        handler.log_message = lambda *args: None
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def get(self, path, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1])
        conn.request("GET", path, headers=headers or {})
        resp = conn.getresponse()
        body = resp.read()
        conn.close()
        return resp, body

    def test_page_has_preview_and_download(self):
        resp, body = self.get("/")
        page = body.decode()
        self.assertEqual(resp.status, 200)
        self.assertIn(f'data-preview="/video/{NAME}"', page)
        self.assertIn(f'href="/download/{NAME}" download', page)
        self.assertIn('<dialog id="player">', page)

    def test_video_full(self):
        resp, body = self.get(f"/video/{NAME}")
        self.assertEqual(resp.status, 200)
        self.assertEqual(body, self.data)
        self.assertEqual(resp.getheader("Accept-Ranges"), "bytes")
        self.assertTrue(resp.getheader("Content-Disposition").startswith("inline"))
        self.assertEqual(resp.getheader("Content-Type"), "video/mp4")

    def test_video_range(self):
        resp, body = self.get(f"/video/{NAME}", {"Range": "bytes=1000-2047"})
        self.assertEqual(resp.status, 206)
        self.assertEqual(body, self.data[1000:2048])
        self.assertEqual(resp.getheader("Content-Range"), f"bytes 1000-2047/{len(self.data)}")
        self.assertEqual(resp.getheader("Content-Length"), "1048")

    def test_video_open_ended_and_suffix_ranges(self):
        start = len(self.data) - 5000
        resp, body = self.get(f"/video/{NAME}", {"Range": f"bytes={start}-"})
        self.assertEqual((resp.status, body), (206, self.data[start:]))
        resp, body = self.get(f"/video/{NAME}", {"Range": "bytes=-10"})
        self.assertEqual((resp.status, body), (206, self.data[-10:]))

    def test_unsatisfiable_range(self):
        resp, body = self.get(f"/video/{NAME}", {"Range": f"bytes={len(self.data)}-"})
        self.assertEqual(resp.status, 416)
        self.assertEqual(resp.getheader("Content-Range"), f"bytes */{len(self.data)}")
        self.assertEqual(body, b"")

    def test_download_is_attachment(self):
        resp, body = self.get(f"/download/{NAME}")
        self.assertEqual(resp.status, 200)
        self.assertEqual(body, self.data)
        self.assertEqual(resp.getheader("Content-Disposition"), f'attachment; filename="{NAME}"')

    def test_only_files_in_folder_are_served(self):
        for path in ("/video/..%2Fsecret.mp4", "/download/..%2Fsecret.mp4", "/video/%2Fetc%2Fpasswd",
                     "/video/missing.mp4", "/video/notes.txt", "/elsewhere"):
            resp, _ = self.get(path)
            self.assertEqual(resp.status, 404, path)



@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required")
class GrowingRecordingTest(unittest.TestCase):
    def test_preview_of_recording_in_progress_is_a_stable_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source.mp4")
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=25", "-t", "8",
                 "-c:v", "libx264", "-preset", "ultrafast", "-g", "25", "-sc_threshold", "0",
                 "-movflags", "+frag_keyframe+empty_moov+default_base_moof", source],
                check=True)
            with open(source, "rb") as f:
                data = f.read()
                moofs = [b for b in fmp4_index._boxes(f, 0, len(data)) if b[1] == b"moof"]
            rec = os.path.join(tmp, "cam")
            os.mkdir(rec)
            path = os.path.join(rec, NAME)
            with open(path, "wb") as f:
                f.write(data[:moofs[3][0] + 50])

            handler = recordings_web.make_handler(rec, "http://example/cam")
            handler.log_message = lambda *args: None
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()

            def total(snapshot):
                conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1])
                conn.request("GET", f"/video/{NAME}?snapshot={snapshot}", headers={"Range": "bytes=0-99"})
                resp = conn.getresponse()
                resp.read()
                conn.close()
                self.assertEqual(resp.status, 206)
                return int(resp.getheader("Content-Range").rsplit("/", 1)[1])

            try:
                first = total("a")
                expected = fmp4_index.build_index(path, partial=True).virtual_size
                self.assertEqual(first, expected)
                self.assertLess(first, os.path.getsize(path) + 200)

                with open(path, "ab") as f:
                    f.write(data[moofs[3][0] + 50:moofs[6][0] + 50])
                self.assertEqual(total("a"), first)
                self.assertGreater(total("b"), first)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
