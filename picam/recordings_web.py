#!/usr/bin/env python3
"""Web page that lists MediaMTX recordings with a download button for each one."""

import argparse
import html
import os
import re
import shutil
import time
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlparse

# MediaMTX names segments like 2026-12-14_07-39-46-017595.mp4 (optionally with a %z suffix).
NAME_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})-(\d{2})")

# A segment modified this recently is still being written by MediaMTX.
RECORDING_GRACE_SECONDS = 15

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pi camera recordings</title>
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
  .empty {{ color: #9aa3b2; padding: 40px 0; text-align: center; }}
</style>
</head>
<body>
<main>
  <header>
    <div>
      <h1>Pi camera recordings</h1>
      <div class="meta">{summary}</div>
    </div>
    <a class="live" href="{live_url}" target="_blank" rel="noopener">Open live view</a>
  </header>
  {body}
</main>
</body>
</html>
"""


def human_size(num_bytes):
    for unit in ("B", "KB", "MB", "GB"):
        if num_bytes < 1024 or unit == "GB":
            return f"{num_bytes:.0f} {unit}" if unit == "B" else f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024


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
            "minutes": max(0, (stat.st_mtime - start.timestamp()) / 60),
            "recording": now - stat.st_mtime < RECORDING_GRACE_SECONDS,
        })
    recordings.sort(key=lambda r: r["start"], reverse=True)
    return recordings


def render_page(recordings, live_url):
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
            sections.append(
                "<li>"
                f'<span class="time">{rec["start"].strftime("%I:%M:%S %p").lstrip("0")}</span>'
                f'<span class="info">{rec["minutes"]:.0f} min &middot; {human_size(rec["size"])}</span>'
                f"{badge}"
                f'<a class="btn" href="/download/{quote(rec["name"])}" download>Download</a>'
                "</li>"
            )
        sections.append("</ul>")
        body = "\n".join(sections)
    return PAGE.format(summary=html.escape(summary), live_url=html.escape(live_url), body=body)


def make_handler(directory, live_url):
    class Handler(BaseHTTPRequestHandler):
        server_version = "PicamRecordings/1.0"

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/":
                self.send_page()
            elif path.startswith("/download/"):
                self.send_recording(unquote(path[len("/download/"):]))
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        def send_page(self):
            content = render_page(list_recordings(directory), live_url).encode()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)

        def send_recording(self, name):
            # Only serve plain .mp4 file names that exist directly in the recordings folder.
            if name != os.path.basename(name) or not name.endswith(".mp4"):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            file_path = os.path.join(directory, name)
            try:
                f = open(file_path, "rb")
            except OSError:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            with f:
                size = os.fstat(f.fileno()).st_size
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(size))
                self.send_header("Content-Disposition", f'attachment; filename="{name}"')
                self.end_headers()
                try:
                    shutil.copyfileobj(f, self.wfile, 1024 * 1024)
                except (BrokenPipeError, ConnectionResetError):
                    pass

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", default="/home/pi/recordings/cam", help="folder with the .mp4 recordings")
    parser.add_argument("--bind", default="127.0.0.1", help="address to listen on, e.g. the Pi's Tailscale IP")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--live-url", default="", help="link for the 'Open live view' button")
    args = parser.parse_args()

    live_url = args.live_url or f"http://{args.bind}:8889/cam"
    server = ThreadingHTTPServer((args.bind, args.port), make_handler(args.dir, live_url))
    print(f"Serving {args.dir} on http://{args.bind}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
