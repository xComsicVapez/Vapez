# Vapez

## picam

Download page for the Pi Zero 2 W camera's MediaMTX recordings. It lists every recording in
`/home/pi/recordings/cam` with Preview and Download buttons and only listens on the Pi's
Tailscale IP. Preview plays the recording in the page and supports skipping through it.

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

Run the tests with `cd picam && python3 -m unittest -v` (needs `ffmpeg`).
