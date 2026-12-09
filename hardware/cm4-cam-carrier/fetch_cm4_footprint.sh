#!/usr/bin/env bash
# Download Raspberry Pi's official CM4IO KiCad package and build the two
# DF40 footprints this board uses into lib/CM4Carrier.pretty.
set -euo pipefail
cd "$(dirname "$0")"

URL="https://datasheets.raspberrypi.com/cm4io/CM4IO-KiCAD.zip"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

curl -fsSL -o "$TMP/cm4io.zip" "$URL"
unzip -q "$TMP/cm4io.zip" -d "$TMP/cm4io"

python3 split_cm4_footprint.py \
  "$TMP/cm4io/CM4IO.pretty/Raspberry-Pi-4-Compute-Module.kicad_mod" \
  lib/CM4Carrier.pretty

mkdir -p lib/3dshapes
cp "$TMP/cm4io/CM4IO.3dshapes/DF40C-100DS.stp" lib/3dshapes/ 2>/dev/null || true
