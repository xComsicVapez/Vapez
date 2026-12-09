# Discord via OBS

Discord cannot open `http://…/stream` as a camera. Bridge with OBS.

## Recommended (any OS)

1. Power the board from the bank; wait until Tailscale / Wi‑Fi is up.
2. Open OBS → **Sources** → **Browser** (or **Media Source**).
3. URL: `http://<tailscale-ip>:80/` or `http://invisible-cam.local/`  
   For ESPHome web server use port `8080` for raw MJPEG.
4. Width/height match your profile (e.g. 1280×1024).
5. **Start Virtual Camera**.
6. Discord → Voice & Video → Camera → **OBS Virtual Camera**.

Crop/zoom in OBS if the 68° lens sees too much wall.

## Linux ffmpeg path

```bash
sudo modprobe v4l2loopback devices=1 video_nr=10 card_label='InvisibleCam' exclusive_caps=1
CAM_URL=http://100.x.y.z/stream ./host/ffmpeg-virtualcam.sh
```

Then pick **InvisibleCam** in Discord.

## Tailscale tips

- Prefer the device’s `100.x` address so it works when you’re not on the same LAN.
- Keep the cam and streaming PC as Tailscale peers (or use a subnet router).
- Don’t port-forward the cam to the public internet.
