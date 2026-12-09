#!/usr/bin/env python3
"""Render a dimensioned floorplan SVG for the Invisible Cam PCB."""

from __future__ import annotations

from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "pcb" / "preview" / "board-layout.svg"

# Board is 22 x 30 mm. SVG uses 1 unit = 1 mm, scaled in viewBox.
W, H = 22.0, 30.0


def rect(x: float, y: float, w: float, h: float, **attrs: str) -> str:
    a = " ".join(f'{k.replace("_", "-")}="{v}"' for k, v in attrs.items())
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" {a} />'


def text(x: float, y: float, body: str, size: float = 1.2, **attrs: str) -> str:
    a = " ".join(f'{k.replace("_", "-")}="{v}"' for k, v in attrs.items())
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" '
        f'font-family="IBM Plex Mono, ui-monospace, monospace" {a}>{body}</text>'
    )


def main() -> None:
    parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-6 -6 {W + 12} {H + 14}" '
        f'width="640" height="860">',
        '<rect x="-6" y="-6" width="100%" height="100%" fill="#0f1115"/>',
        # board
        rect(0, 0, W, H, fill="#1a2332", stroke="#7dd3a7", stroke_width="0.15"),
        # antenna keepout
        rect(0.5, 0.4, 21, 3.2, fill="#243044", stroke="#e8b86d", stroke_width="0.1",
             stroke_dasharray="0.4 0.3"),
        text(1, 2.4, "ANTENNA KEEPOUT (no copper)", size=1.05, fill="#e8b86d"),
        # ESP32-S3-MINI module 15.4 x 20.5, centered-ish under antenna edge
        rect(3.3, 4.0, 15.4, 20.5, fill="#2a3548", stroke="#9ecbff", stroke_width="0.12"),
        text(4.0, 6.0, "U1 ESP32-S3-MINI-1", size=1.15, fill="#9ecbff"),
        text(4.0, 7.4, "N8R8 / N16R8", size=1.0, fill="#8b9bb4"),
        text(4.0, 22.5, "antenna → top edge", size=1.0, fill="#8b9bb4"),
        # USB-C at bottom edge
        rect(5.5, 27.2, 11.0, 2.6, fill="#3a4559", stroke="#c5d0e0", stroke_width="0.12"),
        text(7.2, 28.9, "J1 USB-C", size=1.1, fill="#c5d0e0"),
        # FPC at top (under keepout visually offset to right for cable exit)
        rect(0.8, 3.6, 12.5, 1.2, fill="#3a4559", stroke="#f0a6ca", stroke_width="0.12"),
        text(1.0, 4.5, "J2 24P FPC → OV3660", size=0.95, fill="#f0a6ca"),
        # LDOs cluster
        rect(19.0, 10.0, 2.2, 3.0, fill="#334155", stroke="#a3e635", stroke_width="0.1"),
        text(16.8, 9.5, "U2 3V3", size=0.9, fill="#a3e635"),
        rect(19.0, 14.0, 2.2, 3.0, fill="#334155", stroke="#a3e635", stroke_width="0.1"),
        text(16.8, 13.5, "U3 2V8", size=0.9, fill="#a3e635"),
        rect(19.0, 18.0, 2.2, 3.0, fill="#334155", stroke="#a3e635", stroke_width="0.1"),
        text(16.8, 17.5, "U4 1V5", size=0.9, fill="#a3e635"),
        # pads
        rect(1.0, 25.5, 2.0, 1.2, fill="#525e72", stroke="#c5d0e0", stroke_width="0.08"),
        text(1.1, 26.4, "BOOT", size=0.7, fill="#c5d0e0"),
        rect(3.5, 25.5, 2.0, 1.2, fill="#525e72", stroke="#c5d0e0", stroke_width="0.08"),
        text(3.7, 26.4, "RST", size=0.7, fill="#c5d0e0"),
        # dimensions
        text(0, -2.2, "INVISIBLE CAM  ·  22.0 × 30.0 mm  ·  2-layer", size=1.3, fill="#e8eef7"),
        text(0, H + 3.2, "USB-C power bank  ·  OV3660 on 75 mm flex  ·  no ESP32-CAM board",
             size=1.0, fill="#8b9bb4"),
        # dim arrows
        text(W / 2 - 2, -0.7, "22.0 mm", size=1.0, fill="#7dd3a7"),
        text(W + 1.2, H / 2, "30.0 mm", size=1.0, fill="#7dd3a7",
             transform=f"rotate(90 {W + 1.2} {H / 2})"),
        "</svg>",
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
