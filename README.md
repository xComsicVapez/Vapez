# Vapez

## picam

### Rebuild after a new microSD card

On a fresh Raspberry Pi OS (64-bit Lite is fine for a Zero 2 W):

1. In Raspberry Pi Imager, set hostname `picam`, user `pi`, Wi‑Fi, and enable SSH.
2. Boot, then install Tailscale and join your tailnet:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --ssh --hostname=picam-1
```

3. Install the full stack (MediaMTX + Pi camera, recordings page, motion cleanup, Hubble bridge). Until the PRs are merged, use the Hubble bridge branch, which includes everything:

```bash
curl -fsSL https://raw.githubusercontent.com/xComsicVapez/Vapez/cursor/hubble-bridge-86a4/picam/bootstrap-pi.sh \
  | sudo BRANCH=cursor/hubble-bridge-86a4 bash
```

Put `/etc/hubble-bridge.json` on the Pi first (mode `0600`, owner `pi`) if you still have a copy of the Hubble login, so the installer does not ask for it. Old recordings that lived only on the dead card are gone unless you copied them elsewhere.

Download page for the Pi Zero 2 W camera's MediaMTX recordings. It lists every recording in
`/home/pi/recordings` with Preview and Download buttons and only listens on the Pi's
Tailscale IP. Preview plays the recording in the page and supports skipping through it. Each
camera (each folder MediaMTX records into, such as `cam` and `hubble`) gets its own tab.

Install or update it on the Pi:

```bash
curl -fsSL https://raw.githubusercontent.com/xComsicVapez/Vapez/master/picam/install-recordings-web.sh | sudo bash
```

Then open `http://<pi-tailscale-ip>:8080` from any device on your tailnet.

### Delete recordings with no movement

`motion_cleanup.py` checks each finished recording and deletes it if nothing moved. It decodes
one keyframe per second at 80x45 grayscale, so a 10 minute segment takes seconds to check. It
ignores sensor noise and compression speckle, brightness and auto exposure changes, and a light
switching on or off: a recording is only kept when at least 2 seconds show movement.

```bash
curl -fsSL https://raw.githubusercontent.com/xComsicVapez/Vapez/master/picam/install-motion-cleanup.sh | sudo bash
```

The installer prints a dry run of what would be deleted. If it looks right, turn on automatic
deletion every 5 minutes:

```bash
sudo systemctl enable --now motion-cleanup.timer
```

Check how much movement a recording has, and when, with
`python3 /usr/local/bin/motion_cleanup.py --check <file>`. Settings are passed by reinstalling
with `sudo EXTRA_ARGS="..." bash`:

- `--area-threshold 0.01`: less sensitive (delete more); the default is `0.005` (0.5% of the picture).
- `--min-motion-seconds 3`: need more seconds of movement to keep a recording; the default is `2`.
- `--ignore-zone 0.75,0,0.25,1`: ignore an area such as curtains or a window, given as x,y,width,height
  fractions of the picture (this one is the right quarter). Repeat it for more areas.

Recordings kept earlier are checked again whenever the settings or the detector change.

### Record a Hubble camera (experimental)

Hubble cameras have no local RTSP stream; video only comes through an encrypted Orbweb tunnel
that needs credentials from the Hubble cloud. `hubble_bridge.py` signs in with your Hubble
account, opens that tunnel using the code from the community
[Home Assistant integration](https://github.com/jingle-jew/hubble-connected-home-assistant)
(downloaded by the installer), and serves the camera's stream on `127.0.0.1:8655`. The installer
adds a `hubble` MediaMTX path that records it to `/home/pi/recordings/hubble`, with the audio
converted to AAC because MP4 can't hold the camera's G.711 audio.

```bash
curl -fsSL https://raw.githubusercontent.com/xComsicVapez/Vapez/master/picam/install-hubble-bridge.sh -o install-hubble-bridge.sh
sudo bash install-hubble-bridge.sh
```

It asks for the Hubble email and password once and keeps them in `/etc/hubble-bridge.json`,
readable only by the service user. The camera's 1080p stream is about 4 MB a minute. Check
the bridge with `journalctl -u hubble-bridge`, and watch live at `rtsp://<pi-tailscale-ip>:8554/hubble`.
Reinstall the recordings page to get the Hubble tab.

Run the tests with `cd picam && python3 -m unittest -v` (needs `ffmpeg`).
