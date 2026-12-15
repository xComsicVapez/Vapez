#!/usr/bin/env python3
"""Deletes finished MediaMTX recordings that contain no movement.

Only keyframes are decoded (one per second with rpicam-vid --intra matching the frame rate),
scaled down to a tiny grayscale image, so a 10 minute segment takes seconds to check on a
Pi Zero 2 W. Each keyframe is compared with the one before it:

- Brightness and exposure changes are cancelled out by fitting the new frame as a gain and
  offset of the old one, so auto exposure, clouds and dimming don't count as movement.
- Changed pixels only count when enough of their neighbours changed too, which drops sensor
  noise and compression speckle.
- Areas listed with --ignore-zone (for example curtains or a window) are skipped.

A recording is kept when at least --min-motion-seconds of these one-second comparisons show
movement over --area-threshold of the picture. A light switching on changes the picture once
and then stays still, so it only counts as one second and doesn't keep a recording by itself.
"""

import argparse
import json
import operator
import os
import subprocess
import sys
import tempfile
import time

DEFAULT_WIDTH = 80
DEFAULT_HEIGHT = 45

# Bump when the detection changes so recordings kept by an older version are checked again.
ALGORITHM_VERSION = 2

# A changed pixel needs at least this many changed neighbours (out of 8) to count.
MIN_CHANGED_NEIGHBOURS = 2


def log(message):
    print(message, flush=True)


def parse_zone(text):
    """Parses "x,y,w,h" given as fractions of the picture (0-1)."""
    try:
        x, y, w, h = (float(part) for part in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("zone must be x,y,w,h as fractions, e.g. 0.75,0,0.25,1")
    if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 and 0 < h <= 1):
        raise argparse.ArgumentTypeError("zone values must be fractions between 0 and 1")
    return x, y, w, h


def build_mask(zones, width, height):
    """Returns a bytes object with 1 for pixels to check and 0 for ignored ones, or None."""
    if not zones:
        return None
    mask = bytearray(b"\x01" * (width * height))
    for x, y, w, h in zones:
        x0, y0 = int(x * width), int(y * height)
        x1, y1 = min(width, round((x + w) * width)), min(height, round((y + h) * height))
        for row in range(y0, y1):
            mask[row * width + x0:row * width + x1] = b"\x00" * (x1 - x0)
    return bytes(mask)


def changed_fraction(prev, cur, pixel_threshold, width=DEFAULT_WIDTH, height=DEFAULT_HEIGHT, mask=None):
    """Fraction of the checked picture that moved between two grayscale frames."""
    if mask is not None:
        idx = [i for i, keep in enumerate(mask) if keep]
        a = [prev[i] for i in idx]
        b = [cur[i] for i in idx]
    else:
        idx = None
        a, b = prev, cur
    n = len(a)
    if n == 0:
        return 0.0

    # Least-squares fit cur ~ gain * prev + offset over the whole picture.
    sum_a, sum_b = sum(a), sum(b)
    sum_aa = sum(map(operator.mul, a, a))
    sum_ab = sum(map(operator.mul, a, b))
    var_a = n * sum_aa - sum_a * sum_a
    gain = (n * sum_ab - sum_a * sum_b) / var_a if var_a else 1.0
    gain = min(max(gain, 0.5), 2.0)
    offset = (sum_b - gain * sum_a) / n

    changed = bytearray(width * height)
    positions = idx if idx is not None else range(n)
    candidates = []
    for pos, x, y in zip(positions, a, b):
        if abs(y - gain * x - offset) > pixel_threshold:
            changed[pos] = 1
            candidates.append(pos)
    if not candidates:
        return 0.0

    counted = 0
    for pos in candidates:
        row, col = divmod(pos, width)
        neighbours = 0
        for r in (row - 1, row, row + 1):
            if r < 0 or r >= height:
                continue
            base = r * width
            for c in (col - 1, col, col + 1):
                if 0 <= c < width and (r != row or c != col) and changed[base + c]:
                    neighbours += 1
        if neighbours >= MIN_CHANGED_NEIGHBOURS:
            counted += 1
    return counted / n


def keyframes(path, width, height):
    """Yields each keyframe of the video as width*height grayscale bytes."""
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error",
        "-skip_frame", "nokey", "-i", path,
        "-an", "-vf", f"scale={width}:{height}:flags=area,format=gray",
        "-fps_mode", "passthrough", "-f", "rawvideo", "-",
    ]
    frame_size = width * height
    # stderr goes to a file so a flood of decode errors can't fill a pipe and stall ffmpeg.
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err)
        try:
            while True:
                frame = proc.stdout.read(frame_size)
                if len(frame) < frame_size:
                    break
                yield frame
        finally:
            proc.stdout.close()
            proc.kill()
            proc.wait()
            if proc.returncode not in (0, -9):
                err.seek(0)
                message = err.read(2000).decode(errors="replace").strip()
                log(f"ffmpeg failed on {path}: {message or f'exit code {proc.returncode}'}")


class Result:
    def __init__(self, has_motion, frames, peak, motion_seconds):
        self.has_motion = has_motion
        self.frames = frames
        self.peak = peak
        self.motion_seconds = motion_seconds

    def describe(self):
        return (f"{len(self.motion_seconds)}s of movement in {self.frames} keyframes, "
                f"max change {self.peak:.2%}")


def analyze(path, pixel_threshold, area_threshold, min_motion_seconds=2, zones=None,
            width=DEFAULT_WIDTH, height=DEFAULT_HEIGHT, full=False):
    """Checks one recording. has_motion is None when there were too few keyframes to decide.

    Stops as soon as enough movement is found unless full is set.
    """
    mask = build_mask(zones, width, height)
    prev = None
    frames = 0
    peak = 0.0
    motion_seconds = []
    for frame in keyframes(path, width, height):
        if prev is not None:
            fraction = changed_fraction(prev, frame, pixel_threshold, width, height, mask)
            peak = max(peak, fraction)
            if fraction > area_threshold:
                motion_seconds.append(frames)
                if len(motion_seconds) >= min_motion_seconds and not full:
                    frames += 1
                    break
        frames += 1
        prev = frame
    if frames < 2:
        return Result(None, frames, peak, motion_seconds)
    return Result(len(motion_seconds) >= min_motion_seconds, frames, peak, motion_seconds)


def load_state(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(path, state):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


def finished_recordings(directory, min_age):
    """Recording files MediaMTX has stopped writing to, oldest first. The newest file is always skipped."""
    names = sorted(name for name in os.listdir(directory) if name.endswith(".mp4"))
    if names:
        names.pop()
    now = time.time()
    result = []
    for name in names:
        path = os.path.join(directory, name)
        try:
            if now - os.path.getmtime(path) >= min_age:
                result.append(name)
        except OSError:
            pass
    return result


def settings_key(pixel_threshold, area_threshold, min_motion_seconds, zones):
    return [ALGORITHM_VERSION, pixel_threshold, area_threshold, min_motion_seconds, sorted(zones or [])]


def process_directory(directory, state_path, pixel_threshold, area_threshold, min_age, dry_run,
                      min_motion_seconds=2, zones=None):
    state = load_state(state_path)
    present = set(name for name in os.listdir(directory) if name.endswith(".mp4"))
    settings = json.loads(json.dumps(settings_key(pixel_threshold, area_threshold, min_motion_seconds, zones)))
    # Recordings kept under different settings or an older version are checked again.
    state = {name: info for name, info in state.items()
             if name in present and isinstance(info, dict) and info.get("settings") == settings}

    deleted = kept = 0
    for name in finished_recordings(directory, min_age):
        if name in state:
            continue
        path = os.path.join(directory, name)
        result = analyze(path, pixel_threshold, area_threshold, min_motion_seconds, zones)

        if result.has_motion is False:
            verb = "would delete" if dry_run else "deleted"
            if not dry_run:
                os.remove(path)
            log(f"{verb} {name}: no movement ({result.describe()})")
            deleted += 1
            continue

        reason = "movement" if result.has_motion else "too short to check"
        log(f"kept {name}: {reason} ({result.describe()})")
        kept += 1
        if not dry_run:
            state[name] = {"motion": result.has_motion, "peak": round(result.peak, 4), "settings": settings}

    if not dry_run:
        save_state(state_path, state)
    return deleted, kept


def format_time(seconds):
    return f"{seconds // 60}:{seconds % 60:02d}"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dir", default="/home/pi/recordings/cam", help="folder with the .mp4 recordings")
    parser.add_argument("--state", default="/var/lib/picam-motion/state.json",
                        help="remembers recordings already checked so they are not decoded again")
    parser.add_argument("--pixel-threshold", type=int, default=20,
                        help="brightness change (0-255) for a pixel to count as changed")
    parser.add_argument("--area-threshold", type=float, default=0.005,
                        help="fraction of the picture that must change to count as movement (0.005 = 0.5%%)")
    parser.add_argument("--min-motion-seconds", type=int, default=2,
                        help="seconds with movement needed to keep a recording")
    parser.add_argument("--ignore-zone", type=parse_zone, action="append", default=[], metavar="X,Y,W,H",
                        help="area to ignore as fractions of the picture, e.g. 0.75,0,0.25,1 for the right "
                             "quarter; can be given more than once")
    parser.add_argument("--min-age", type=int, default=60,
                        help="seconds since a file was last written before it is checked")
    parser.add_argument("--dry-run", action="store_true", help="report what would be deleted without deleting")
    parser.add_argument("--check", metavar="FILE",
                        help="only print the movement found in one file, to help pick thresholds")
    args = parser.parse_args()

    if args.check:
        result = analyze(args.check, args.pixel_threshold, args.area_threshold, args.min_motion_seconds,
                         args.ignore_zone, full=True)
        verdict = {True: "movement", False: "no movement", None: "too short to check"}[result.has_motion]
        log(f"{verdict}: {result.describe()} (threshold {args.area_threshold:.2%}, "
            f"needs {args.min_motion_seconds}s)")
        if result.motion_seconds:
            log("movement at: " + ", ".join(format_time(s) for s in result.motion_seconds[:40])
                + (" ..." if len(result.motion_seconds) > 40 else ""))
        return 0

    if not os.path.isdir(args.dir):
        log(f"recordings folder not found: {args.dir}")
        return 1

    deleted, kept = process_directory(
        args.dir, args.state, args.pixel_threshold, args.area_threshold, args.min_age, args.dry_run,
        args.min_motion_seconds, args.ignore_zone)
    log(f"done: {deleted} {'to delete' if args.dry_run else 'deleted'}, {kept} kept")
    return 0


if __name__ == "__main__":
    sys.exit(main())
