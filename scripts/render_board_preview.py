#!/usr/bin/env python3
"""Render a dimensioned floorplan SVG for the Invisible Cam PCB."""

from __future__ import annotations

from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "pcb" / "preview" / "board-layout.svg"

# Board is 26 x 36 mm (Rev A2 with microSD).
W, H = 26.0, 36.0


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
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-6 -6 {W + 14} {H + 14}" '
        f'width="720" height="980">',
        '<rect x="-6" y="-6" width="100%" height="100%" fill="#0f1115"/>',
        rect(0, 0, W, H, fill="#1a2332", stroke="#7dd3a7", stroke_width="0.15"),
        rect(0.5, 0.4, 25, 3.2, fill="#243044", stroke="#e8b86d", stroke_width="0.1",
             stroke_dasharray="0.4 0.3"),
        text(1, 2.4, "ANTENNA KEEPOUT (no copper)", size=1.05, fill="#e8b86d"),
        rect(1.5, 4.0, 15.4, 20.5, fill="#2a3548", stroke="#9ecbff", stroke_width="0.12"),
        text(2.2, 6.0, "U1 ESP32-S3-MINI-1", size=1.15, fill="#9ecbff"),
        text(2.2, 7.4, "N8R8 / N16R8", size=1.0, fill="#8b9bb4"),
        text(2.2, 22.5, "antenna → top edge", size=1.0, fill="#8b9bb4"),
        rect(0.8, 3.6, 12.5, 1.2, fill="#3a4559", stroke="#f0a6ca", stroke_width="0.12"),
        text(1.0, 4.5, "J2 24P FPC → OV3660", size=0.95, fill="#f0a6ca"),
        # microSD along right edge
        rect(17.8, 8.0, 7.4, 15.0, fill="#334155", stroke="#fbbf24", stroke_width="0.12"),
        text(18.2, 10.0, "J3", size=1.1, fill="#fbbf24"),
        text(18.2, 11.6, "microSD", size=1.0, fill="#fbbf24"),
        text(18.2, 13.0, "push-push", size=0.9, fill="#8b9bb4"),
        text(18.2, 20.5, "SPI", size=0.9, fill="#8b9bb4"),
        # LDOs
        rect(17.8, 24.0, 7.4, 2.2, fill="#334155", stroke="#a3e635", stroke_width="0.1"),
        text(18.2, 25.5, "U2 3V3", size=0.9, fill="#a3e635"),
        rect(17.8, 26.6, 7.4, 2.2, fill="#334155", stroke="#a3e635", stroke_width="0.1"),
        text(18.2, 28.1, "U3 2V8  U4 1V5", size=0.85, fill="#a3e635"),
        # USB-C
        rect(7.5, 33.2, 11.0, 2.6, fill="#3a4559", stroke="#c5d0e0", stroke_width="0.12"),
        text(9.2, 34.9, "J1 USB-C", size=1.1, fill="#c5d0e0"),
        rect(1.0, 31.0, 2.0, 1.2, fill="#525e72", stroke="#c5d0e0", stroke_width="0.08"),
        text(1.1, 31.9, "BOOT", size=0.7, fill="#c5d0e0"),
        rect(3.5, 31.0, 2.0, 1.2, fill="#525e72", stroke="#c5d0e0", stroke_width="0.08"),
        text(3.7, 31.9, "RST", size=0.7, fill="#c5d0e0"),
        text(0, -2.2, "INVISIBLE CAM  ·  26.0 × 36.0 mm  ·  Rev A2 + microSD", size=1.25, fill="#e8eef7"),
        text(0, H + 3.2, "USB-C bank · OV3660 flex · SPI microSD · Arduino/PlatformIO",
             size=1.0, fill="#8b9bb4"),
        text(W / 2 - 2.5, -0.7, "26.0 mm", size=1.0, fill="#7dd3a7"),
        text(W + 1.4, H / 2, "36.0 mm", size=1.0, fill="#7dd3a7",
             transform=f"rotate(90 {W + 1.4} {H / 2})"),
        "</svg>",
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
