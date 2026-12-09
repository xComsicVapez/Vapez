#!/usr/bin/env python3
"""Render a dimensioned floorplan SVG for the Invisible Cam PCB (Rev A3)."""

from __future__ import annotations

from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "pcb" / "preview" / "board-layout.svg"
W, H = 40.0, 50.0


def rect(x, y, w, h, **attrs):
    a = " ".join(f'{k.replace("_", "-")}="{v}"' for k, v in attrs.items())
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" {a} />'


def text(x, y, body, size=1.2, **attrs):
    a = " ".join(f'{k.replace("_", "-")}="{v}"' for k, v in attrs.items())
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" '
        f'font-family="IBM Plex Mono, ui-monospace, monospace" {a}>{body}</text>'
    )


def main():
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-6 -6 {W + 14} {H + 14}" width="720" height="900">',
        '<rect x="-6" y="-6" width="100%" height="100%" fill="#0f1115"/>',
        rect(0, 0, W, H, fill="#1a2332", stroke="#7dd3a7", stroke_width="0.15"),
        rect(0.5, 0.4, 27, 4.5, fill="#243044", stroke="#e8b86d", stroke_width="0.1",
             stroke_dasharray="0.4 0.3"),
        text(1, 2.8, "ANTENNA KEEPOUT", size=1.2, fill="#e8b86d"),
        rect(6.3, 7.5, 15.4, 20.5, fill="#2a3548", stroke="#9ecbff", stroke_width="0.12"),
        text(7, 10, "U1 ESP32-S3-MINI-1", size=1.2, fill="#9ecbff"),
        rect(7.5, 30.5, 13, 3.2, fill="#3a4559", stroke="#f0a6ca", stroke_width="0.12"),
        text(8, 32.5, "J2 OV3660 FPC", size=1.1, fill="#f0a6ca"),
        rect(29, 12, 8, 15, fill="#334155", stroke="#fbbf24", stroke_width="0.12"),
        text(29.5, 15, "J3 microSD", size=1.1, fill="#fbbf24"),
        rect(14.5, 45.5, 11, 3.2, fill="#3a4559", stroke="#c5d0e0", stroke_width="0.12"),
        text(16, 47.6, "J1 USB-C", size=1.1, fill="#c5d0e0"),
        rect(28, 34, 8, 8, fill="#334155", stroke="#a3e635", stroke_width="0.1"),
        text(28.5, 38, "LDOs", size=1.1, fill="#a3e635"),
        text(0, -2.2, "INVISIBLE CAM A3  ·  40 × 50 mm  ·  JLCPCB Gerber package", size=1.3, fill="#e8eef7"),
        text(0, H + 3.0, "Upload pcb/jlcpcb/InvisibleCam-A3-JLCPCB-Gerbers.zip", size=1.05, fill="#8b9bb4"),
        text(W / 2 - 3, -0.7, "40.0 mm", size=1.0, fill="#7dd3a7"),
        text(W + 1.4, H / 2, "50.0 mm", size=1.0, fill="#7dd3a7",
             transform=f"rotate(90 {W + 1.4} {H / 2})"),
        "</svg>",
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
