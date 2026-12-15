#!/usr/bin/env python3
"""Deletes finished MediaMTX recordings that contain no movement.

Only keyframes are decoded (one per second with rpicam-vid --intra matching the frame rate),
scaled down to a tiny grayscale image, so a 10 minute segment takes a few seconds to check
on a Pi Zero 2 W. A recording counts as having movement as soon as two consecutive keyframes
differ in more than --area-threshold of their pixels.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

DEFAULT_WIDTH = 80
DEFAULT_HEIGHT = 45


def log(message):
    print(message, flush=True)


def changed_fraction(prev, cur, pixel_threshold):
    """Fraction of pixels that changed, ignoring an overall brightness shift (auto exposure, clouds)."""
    n = len(cur)
    offset = round((sum(cur) - sum(prev)) / n)
    changed = 0
    for a, b in zip(prev, cur):
        if abs(b - a - offset) > pixel_threshold:
            changed += 1
    return changed / n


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


def analyze(path, pixel_threshold, area_threshold, width=DEFAULT_WIDTH, height=DEFAULT_HEIGHT, full=False):
    """Returns (has_motion, frames_checked, max_changed_fraction).

    has_motion is None when there were too few frames to decide. Stops at the first movement
    unless full is set.
    """
    prev = None
    frames = 0
    peak = 0.0
    found = False
    for frame in keyframes(path, width, height):
        frames += 1
        if prev is not None:
            peak = max(peak, changed_fraction(prev, frame, pixel_threshold))
            if peak > area_threshold:
                found = True
                if not full:
                    break
        prev = frame
    if frames < 2:
        return None, frames, peak
    return found, frames, peak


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


def process_directory(directory, state_path, pixel_threshold, area_threshold, min_age, dry_run):
    state = load_state(state_path)
    present = set(name for name in os.listdir(directory) if name.endswith(".mp4"))
    state = {name: info for name, info in state.items() if name in present}

    deleted = kept = 0
    for name in finished_recordings(directory, min_age):
        if name in state:
            continue
        path = os.path.join(directory, name)
        has_motion, frames, peak = analyze(path, pixel_threshold, area_threshold)

        if has_motion is False:
            if dry_run:
                log(f"would delete {name}: no movement in {frames} keyframes (max change {peak:.2%})")
            else:
                os.remove(path)
                log(f"deleted {name}: no movement in {frames} keyframes (max change {peak:.2%})")
            deleted += 1
            continue

        reason = "movement" if has_motion else "too short to check"
        log(f"kept {name}: {reason} ({frames} keyframes, max change {peak:.2%})")
        kept += 1
        if not dry_run:
            state[name] = {"motion": has_motion, "peak": round(peak, 4)}

    if not dry_run:
        save_state(state_path, state)
    return deleted, kept


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dir", default="/home/pi/recordings/cam", help="folder with the .mp4 recordings")
    parser.add_argument("--state", default="/var/lib/picam-motion/state.json",
                        help="remembers recordings already checked so they are not decoded again")
    parser.add_argument("--pixel-threshold", type=int, default=20,
                        help="brightness change (0-255) for a pixel to count as changed")
    parser.add_argument("--area-threshold", type=float, default=0.005,
                        help="fraction of the picture that must change to count as movement (0.005 = 0.5%%)")
    parser.add_argument("--min-age", type=int, default=60,
                        help="seconds since a file was last written before it is checked")
    parser.add_argument("--dry-run", action="store_true", help="report what would be deleted without deleting")
    parser.add_argument("--check", metavar="FILE",
                        help="only print the movement score of one file, to help pick thresholds")
    args = parser.parse_args()

    if args.check:
        has_motion, frames, peak = analyze(args.check, args.pixel_threshold, args.area_threshold, full=True)
        verdict = {True: "movement", False: "no movement", None: "too short to check"}[has_motion]
        log(f"{verdict}: {frames} keyframes, max change {peak:.2%} (threshold {args.area_threshold:.2%})")
        return 0

    if not os.path.isdir(args.dir):
        log(f"recordings folder not found: {args.dir}")
        return 1

    deleted, kept = process_directory(
        args.dir, args.state, args.pixel_threshold, args.area_threshold, args.min_age, args.dry_run)
    log(f"done: {deleted} {'to delete' if args.dry_run else 'deleted'}, {kept} kept")
    return 0


if __name__ == "__main__":
    sys.exit(main())
