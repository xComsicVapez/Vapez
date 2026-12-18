#!/usr/bin/env python3
"""Web page that lists MediaMTX recordings with preview and download buttons for each one."""

import argparse
import html
import os
import re
import struct
import time
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

import fmp4_index

# MediaMTX names segments like 2026-12-14_07-39-46-017595.mp4 (optionally with a %z suffix).
NAME_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})-(\d{2})")

# A segment modified this recently is still being written by MediaMTX.
RECORDING_GRACE_SECONDS = 15

# Page titles for the MediaMTX path names used by the picam installers; other folders use their own name.
CAMERA_LABELS = {"cam": "Pi camera", "hubble": "Hubble camera"}
CAMERA_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{label} recordings</title>
<style>
  :root {{ color-scheme: dark; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: system-ui, -apple-system, Segoe UI, sans-serif;
         background: #0f1115; color: #e6e8ee; }}
  main {{ max-width: 900px; margin: 0 auto; padding: 32px 20px; }}
  header {{ display: flex; align-items: baseline; justify-content: space-between;
           gap: 12px; flex-wrap: wrap; margin-bottom: 20px; }}
  h1 {{ font-size: 1.5rem; margin: 0; }}
  .meta {{ color: #9aa3b2; font-size: .9rem; }}
  a.live {{ color: #7cc4ff; text-decoration: none; font-size: .95rem; }}
  a.live:hover {{ text-decoration: underline; }}
  h2 {{ font-size: 1rem; color: #9aa3b2; margin: 28px 0 8px; font-weight: 600; }}
  ul {{ list-style: none; margin: 0; padding: 0; }}
  li {{ display: flex; align-items: center; gap: 16px; padding: 12px 16px;
       background: #171a21; border: 1px solid #232733; border-radius: 10px;
       margin-bottom: 8px; }}
  .time {{ font-weight: 600; font-variant-numeric: tabular-nums; min-width: 92px; }}
  .info {{ color: #9aa3b2; font-size: .9rem; flex: 1; font-variant-numeric: tabular-nums; }}
  .badge {{ background: #3a1d1d; color: #ff8a8a; border-radius: 999px;
           padding: 2px 10px; font-size: .8rem; font-weight: 600; }}
  a.btn {{ background: #2f6fed; color: #fff; text-decoration: none; padding: 8px 16px;
          border-radius: 8px; font-weight: 600; font-size: .9rem; white-space: nowrap; }}
  a.btn:hover {{ background: #2559c4; }}
  button.btn {{ background: #232a38; color: #e6e8ee; border: 1px solid #323a4b; padding: 7px 16px;
               border-radius: 8px; font: inherit; font-weight: 600; font-size: .9rem; cursor: pointer; }}
  button.btn:hover {{ background: #2c3446; }}
  .empty {{ color: #9aa3b2; padding: 40px 0; text-align: center; }}
  nav {{ display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 20px; }}
  nav a {{ color: #9aa3b2; text-decoration: none; padding: 7px 14px; border-radius: 999px;
          border: 1px solid #2a3040; font-weight: 600; font-size: .9rem; }}
  nav a:hover {{ color: #e6e8ee; }}
  nav a[aria-current] {{ background: #2f6fed; border-color: #2f6fed; color: #fff; }}
  dialog {{ width: min(960px, 94vw); padding: 0; border: 1px solid #2a3040; border-radius: 12px;
           background: #12151b; color: #e6e8ee; }}
  dialog::backdrop {{ background: rgba(0, 0, 0, .75); }}
  .player-bar {{ display: flex; align-items: center; justify-content: space-between; gap: 12px;
                padding: 12px 16px; }}
  .player-title {{ font-weight: 600; }}
  dialog video {{ display: block; width: 100%; max-height: 72vh; background: #000; }}
  #player-close {{ background: none; border: 0; color: #9aa3b2; font-size: 1.6rem; line-height: 1;
                  cursor: pointer; padding: 0 4px; }}
  #player-close:hover {{ color: #fff; }}
  @media (max-width: 560px) {{
    li {{ flex-wrap: wrap; gap: 10px 16px; }}
    .info {{ flex-basis: calc(100% - 110px); }}
  }}
</style>
</head>
<body>
<main>
  <header>
    <div>
      <h1>{label} recordings</h1>
      <div class="meta">{summary}</div>
    </div>
    <a class="live" href="{live_url}" target="_blank" rel="noopener">Open live view</a>
  </header>
  {nav}
  {body}
</main>
<dialog id="player">
  <div class="player-bar">
    <span class="player-title" id="player-title"></span>
    <button id="player-close" aria-label="Close">&times;</button>
  </div>
  <video id="player-video" controls playsinline preload="metadata"></video>
  <div class="player-bar">
    <span class="meta">Drag the timeline to skip through the recording.</span>
    <a class="btn" id="player-download" download>Download</a>
  </div>
</dialog>
<script>{script}</script>
</body>
</html>
"""

SCRIPT = """
const player = document.getElementById("player");
const video = document.getElementById("player-video");

document.querySelectorAll("button[data-preview]").forEach((button) => {
  button.addEventListener("click", () => {
    document.getElementById("player-title").textContent = button.dataset.title;
    document.getElementById("player-download").href = button.dataset.download;
    // A recording still being written grows every second; the token pins one snapshot of it.
    video.src = button.dataset.preview + "?snapshot=" + Date.now();
    player.showModal();
    video.play().catch(() => {});
  });
});

document.getElementById("player-close").addEventListener("click", () => player.close());
player.addEventListener("click", (event) => {
  if (event.target === player) player.close();
});
// Stop streaming from the Pi as soon as the player is closed.
player.addEventListener("close", () => {
  video.pause();
  video.removeAttribute("src");
  video.load();
});
"""

RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def human_size(num_bytes):
    for unit in ("B", "KB", "MB", "GB"):
        if num_bytes < 1024 or unit == "GB":
            return f"{num_bytes:.0f} {unit}" if unit == "B" else f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024


def human_duration(seconds):
    if seconds < 60:
        return f"{seconds:.0f} sec"
    return f"{seconds / 60:.0f} min"


def recording_start(name, mtime):
    match = NAME_RE.match(name)
    if match:
        return datetime(*(int(part) for part in match.groups()))
    return datetime.fromtimestamp(mtime)


def list_recordings(directory):
    now = time.time()
    recordings = []
    for entry in os.scandir(directory):
        if not entry.is_file() or not entry.name.endswith(".mp4"):
            continue
        stat = entry.stat()
        start = recording_start(entry.name, stat.st_mtime)
        recordings.append({
            "name": entry.name,
            "start": start,
            "size": stat.st_size,
            "seconds": max(0, stat.st_mtime - start.timestamp()),
            "recording": now - stat.st_mtime < RECORDING_GRACE_SECONDS,
        })
    recordings.sort(key=lambda r: r["start"], reverse=True)
    return recordings


def camera_label(camera):
    return CAMERA_LABELS.get(camera, camera)


def find_cameras(directory=None, root=None):
    """Maps each camera's id (its MediaMTX path name) to its recordings folder."""
    if not root:
        return {os.path.basename(os.path.normpath(directory)): directory}
    try:
        names = [entry.name for entry in os.scandir(root) if entry.is_dir() and CAMERA_ID_RE.match(entry.name)]
    except OSError:
        names = []
    names.sort(key=lambda name: (name != "cam", name.lower()))
    return {name: os.path.join(root, name) for name in names}


def render_nav(cameras, current):
    if len(cameras) < 2:
        return ""
    links = []
    for camera in cameras:
        selected = ' aria-current="page"' if camera == current else ""
        links.append(f'<a href="/?camera={quote(camera)}"{selected}>{html.escape(camera_label(camera))}</a>')
    return "<nav>" + "".join(links) + "</nav>"


def render_page(recordings, live_url, camera="cam", cameras=None):
    prefix = quote(camera)
    if not recordings:
        body = '<p class="empty">No recordings yet.</p>'
        summary = "0 recordings"
    else:
        total = sum(r["size"] for r in recordings)
        summary = f"{len(recordings)} recordings, {human_size(total)} total"
        sections = []
        current_day = None
        for rec in recordings:
            day = rec["start"].strftime("%A, %B %d, %Y")
            if day != current_day:
                if current_day is not None:
                    sections.append("</ul>")
                sections.append(f"<h2>{html.escape(day)}</h2><ul>")
                current_day = day
            badge = '<span class="badge">Recording now</span>' if rec["recording"] else ""
            start_time = rec["start"].strftime("%I:%M:%S %p").lstrip("0")
            title = f'{rec["start"].strftime("%a %b %d")}, {start_time}'
            name = f'{prefix}/{quote(rec["name"])}'
            sections.append(
                "<li>"
                f'<span class="time">{start_time}</span>'
                f'<span class="info">{human_duration(rec["seconds"])} &middot; {human_size(rec["size"])}</span>'
                f"{badge}"
                f'<button class="btn" type="button" data-preview="/video/{name}" '
                f'data-download="/download/{name}" data-title="{html.escape(title)}">Preview</button>'
                f'<a class="btn" href="/download/{name}" download>Download</a>'
                "</li>"
            )
        sections.append("</ul>")
        body = "\n".join(sections)
    return PAGE.format(label=html.escape(camera_label(camera)), summary=html.escape(summary),
                       live_url=html.escape(live_url.replace("{camera}", prefix)),
                       nav=render_nav(cameras or [camera], camera), body=body, script=SCRIPT)


def parse_range(header, size):
    """Returns (start, end) inclusive for a single "bytes=" range, or None if it can't be served."""
    match = RANGE_RE.match(header.strip())
    if not match or size == 0:
        return None
    first, last = match.groups()
    if first:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1
    elif last:
        start = max(size - int(last), 0)
        end = size - 1
    else:
        return None
    if start > end or start >= size:
        return None
    return start, end


def read_file(f, start, end, chunk_size=1024 * 1024):
    f.seek(start)
    remaining = end - start + 1
    while remaining > 0:
        chunk = f.read(min(chunk_size, remaining))
        if not chunk:
            return
        yield chunk
        remaining -= len(chunk)


_index_cache = {}
_snapshot_cache = {}


def preview_index(path, stat, snapshot=None):
    """Segment index to splice into a recording for fast previews, or None to serve it as is.

    A recording that is still being written is indexed up to its last complete fragment. Its
    size changes every second, so every request carrying the same snapshot token (one per
    preview opened in the page) gets the same index and sees the same file.
    """
    key = (path, snapshot)
    if snapshot and key in _snapshot_cache:
        return _snapshot_cache[key]
    if time.time() - stat.st_mtime < RECORDING_GRACE_SECONDS:
        try:
            index = fmp4_index.build_index(path, partial=True)
        except (OSError, struct.error):
            index = None
        if snapshot:
            if len(_snapshot_cache) >= 32:
                _snapshot_cache.clear()
            _snapshot_cache[key] = index
        return index
    key = (stat.st_mtime_ns, stat.st_size)
    cached = _index_cache.get(path)
    if cached and cached[0] == key:
        return cached[1]
    try:
        index = fmp4_index.build_index(path)
    except (OSError, struct.error):
        index = None
    if len(_index_cache) >= 128:
        _index_cache.clear()
    _index_cache[path] = (key, index)
    return index


def make_handler(directory, live_url, root=None):
    """Serves one recordings folder, or with root, one tab per camera folder inside root."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "PicamRecordings/1.0"

        def do_GET(self):
            url = urlparse(self.path)
            path = url.path
            query = parse_qs(url.query)
            if path == "/":
                self.send_page(query.get("camera", [None])[0])
            elif path.startswith("/download/"):
                self.send_recording(*self.split_target(path[len("/download/"):]), attachment=True)
            elif path.startswith("/video/"):
                snapshot = query.get("snapshot", [None])[0]
                self.send_recording(*self.split_target(path[len("/video/"):]), attachment=False,
                                    snapshot=snapshot)
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        @staticmethod
        def split_target(target):
            """Splits "<camera>/<file>" (or a bare "<file>" for the first camera) before unquoting."""
            camera, _, name = target.rpartition("/")
            return unquote(camera) or None, unquote(name)

        def send_page(self, camera):
            cameras = find_cameras(directory, root)
            if not cameras:
                recordings, camera = [], camera or "cam"
            elif camera not in cameras:
                if camera is not None:
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                camera = next(iter(cameras))
                recordings = list_recordings(cameras[camera])
            else:
                recordings = list_recordings(cameras[camera])
            content = render_page(recordings, live_url, camera, list(cameras)).encode()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)

        def send_recording(self, camera, name, attachment, snapshot=None):
            cameras = find_cameras(directory, root)
            if camera is None and cameras:
                camera = next(iter(cameras))
            # Only serve plain .mp4 file names that exist directly in a camera's recordings folder.
            if camera not in cameras or name != os.path.basename(name) or not name.endswith(".mp4"):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            file_path = os.path.join(cameras[camera], name)
            try:
                f = open(file_path, "rb")
            except OSError:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            with f:
                stat = os.fstat(f.fileno())
                index = None if attachment else preview_index(file_path, stat, snapshot)
                size = index.virtual_size if index else stat.st_size
                start, end = 0, size - 1
                range_header = self.headers.get("Range")
                if range_header:
                    byte_range = parse_range(range_header, size)
                    if byte_range is None:
                        self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    start, end = byte_range
                    self.send_response(HTTPStatus.PARTIAL_CONTENT)
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                else:
                    self.send_response(HTTPStatus.OK)
                length = end - start + 1 if size else 0
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(length))
                self.send_header("Accept-Ranges", "bytes")
                disposition = "attachment" if attachment else "inline"
                self.send_header("Content-Disposition", f'{disposition}; filename="{name}"')
                self.end_headers()
                if not length:
                    return
                chunks = index.read(f, start, end) if index else read_file(f, start, end)
                try:
                    for chunk in chunks:
                        self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", default="/home/pi/recordings/cam", help="folder with the .mp4 recordings")
    parser.add_argument("--root", help="folder with one recordings folder per camera (e.g. /home/pi/recordings); "
                                       "each one gets its own tab, and --dir is ignored")
    parser.add_argument("--bind", default="127.0.0.1", help="address to listen on, e.g. the Pi's Tailscale IP")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--live-url", default="",
                        help="link for the 'Open live view' button; {camera} is replaced by the camera folder name")
    args = parser.parse_args()

    live_url = args.live_url or f"http://{args.bind}:8889/{{camera}}"
    server = ThreadingHTTPServer((args.bind, args.port), make_handler(args.dir, live_url, args.root))
    print(f"Serving {args.root or args.dir} on http://{args.bind}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
