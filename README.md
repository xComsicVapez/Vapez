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
