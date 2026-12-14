# Vapez

## picam

Download page for the Pi Zero 2 W camera's MediaMTX recordings. It lists every recording in
`/home/pi/recordings/cam` with a Download button and only listens on the Pi's Tailscale IP.

Install or update it on the Pi:

```bash
curl -fsSL https://raw.githubusercontent.com/xComsicVapez/Vapez/master/picam/install-recordings-web.sh | sudo bash
```

Then open `http://<pi-tailscale-ip>:8080` from any device on your tailnet.
