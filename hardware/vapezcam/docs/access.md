# Connecting to run commands

## 1. Tailscale SSH (remote, primary)

After WiFi + Tailscale are up:

```bash
# from any machine on your tailnet
ssh vapezcam@<tailscale-ip>
# or
ssh vapezcam@vapezcam   # if MagicDNS is on
```

First boot uses the setup script in `/software` to:
- join the tailnet (`tailscale up`)
- enable `sshd`
- optionally advertise the node name `vapezcam`

You can then run camera tools, updates, and power tweaks over SSH with no local cable.

## 2. USB-C gadget serial (local cable)

Same USB-C jack used for 5 V power exposes a USB serial gadget when the OS is configured (`dtoverlay=dwc2` + `g_serial` / libcomposite — see `/software`).

On the host:

```bash
# Linux example
screen /dev/ttyACM0 115200
# macOS often shows /dev/cu.usbmodem*
```

Log in as the `vapezcam` (or `pi`) user. No extra PCB header.

## 3. Recovery / flash

Hold **BOOT** while plugging USB-C into a PC, then use Raspberry Pi `rpiboot` to load an image onto the microSD or to rescue the board.

## Why not a UART header?

A 2.54 mm debug header needs free board edge and keeps the outline larger than the CM4. USB gadget serial + Tailscale SSH cover day-to-day command access without that space.
