# Assembly

## Electronics

1. Reflow / hand-solder LDOs, passives, USB-C, FPC, and **microSD** connector first.
2. Place ESP32-S3-MINI with **antenna toward the keepout edge** (top of the floorplan).
3. Inspect USB CC resistors (both 5.1 kΩ to GND) — without them many banks won’t supply 5 V.
4. Continuity: `VBUS`↛`GND`, `3V3`≈3.3 V with USB connected (before seating camera).
5. Insert a FAT32 microSD before first boot if you want `/sd/save` to work.

## Camera flex

1. Open the FPC latch.
2. Contacts face **down** toward the PCB; stiffener up.
3. Pin 1 matches the silkscreen mark (same side as NC on the module drawing).
4. Close latch firmly. Do not crease the 75 mm ribbon sharper than ~2 mm radius.

## First boot / flash

1. Plug USB-C into a PC (data cable).
2. Hold **BOOT**, tap **RST**, release BOOT (if auto-download doesn’t catch).
3. `cd firmware && cp include/secrets.example.h include/secrets.h` → edit Wi‑Fi.
4. `pio run -t upload && pio device monitor`
5. Open `http://invisible-cam.local/` — you should see MJPEG.

If PID isn’t `0x3660`, recheck flex orientation and 2.8 V / 1.5 V rails.

## Puck

1. Print `mechanical/lens-puck.scad`.
2. Press the OV3660 lens barrel into the bore (friction fit; a drop of glue optional).
3. Route flex out the slot toward the hidden brain PCB.
4. Mount puck in the room corner; hide PCB + bank.

## Power bank

Use a pack that can sustain **≥1 A @ 5 V** without cable voltage sag. Cheap banks that blink/sleep under light load may brown out Wi‑Fi — pick one with an “always on” / LED-lantern mode or keep a tiny load if needed.
