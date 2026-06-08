# Raspberry Pi Camera Switcher

This prototype displays a live camera feed in an OpenCV window, switches to a
video from `videos/`, and hosts a local webpage for live tuning:

- brightness
- contrast
- saturation
- exposure

On a laptop, press `v` in the camera window to toggle between the camera feed
and the video. Press `q` to quit.

## Setup on Ubuntu

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
mkdir -p videos
```

Add a test video file to `videos/`, then run:

```bash
python pi_camera_switcher.py --windowed --camera-index 2
```

The default display backend is `ffplay`, which keeps the 4K camera stream out of
Python's per-frame loop. The default capture request is `3840x2160` at `30fps`
using `MJPG`. That matters for many USB cameras: raw `YUYV` may only support 4K
at about `1fps`.

Open the controls at:

```text
http://localhost:8080
```

To show the live feed inside the webpage, run with the web backend:

```bash
python pi_camera_switcher.py --display-backend web --camera-index 2 --width 3840 --height 2160 --fps 30
```

The web backend uses `ffmpeg` to stream MJPEG frames to the browser, so it avoids
decoding every 4K frame inside Python. Because this USB camera only allows one
reader at a time, use either `--display-backend ffplay` or `--display-backend web`,
not both.

To show the fast local display in `ffplay` and a slower preview in the webpage,
use the combined backend:

```bash
python pi_camera_switcher.py --display-backend both --camera-index 2 --width 1920 --height 1080 --fps 30 --web-fps 10
```

This captures the camera once, sends the compressed frames to `ffplay`, and
reuses the latest frame for the browser preview.
Keeping the browser preview around `10fps` makes the controls more responsive on
phones while the local `ffplay` display still receives the 30fps stream.
Omit `--windowed` for fullscreen. Add `--windowed` only while debugging on a
desktop.

The webpage has a `Save Settings` button. It writes the current camera controls
and camera mode to `camera_settings.json`, and the app loads that file on
startup. Use `--settings-file path/to/settings.json` to store it somewhere else.
The webpage also lets you switch between common camera resolutions and FPS
values. On a Raspberry Pi 3, prefer `1920x1080` or `1280x720`.
The `Courbe` controls apply an ffmpeg tone-curve filter to the **camera feed only**
(not to files in `videos/`). Video files are streamed without scaling or curve
filters. In `both` mode, `ffplay` stays open fullscreen and only the ffmpeg
source is swapped when toggling, so the desktop should not flash through.
This can be CPU-heavy on the camera path, especially on Raspberry Pi 3; use
`1280x720` or `1920x1080` if the stream stutters.

If your camera is not index `0`, try:

```bash
python pi_camera_switcher.py --windowed --camera-index 0
```

You can override the capture settings if needed:

```bash
python pi_camera_switcher.py --windowed --camera-index 2 --width 3840 --height 2160 --fps 30 --fourcc MJPG
```

By default, the web controls are sent to the camera driver. If the camera does
not support those controls and you need software filtering, add
`--display-backend opencv --software-controls`, but expect lower frame rates at
4K.

For UVC cameras, exposure is usually in `100us` units. The UI caps exposure at
`333`, which is about `1/30s`; higher values physically force the camera below
30fps.

## Raspberry Pi Notes

For a full Raspberry Pi install with dependencies, `lune.local`, and automatic
startup in fullscreen:

```bash
chmod +x install_raspberry_pi.sh
sudo ./install_raspberry_pi.sh
sudo reboot
```

After reboot, the app should start automatically and the controls should be at:

```text
http://lune.local:8080
```

Runtime settings are written to:

```text
/etc/default/phases-de-la-lune
```

The physical camera/video switch uses **BCM GPIO pin 17** with an internal
pull-up. In `/etc/default/phases-de-la-lune` that is:

```bash
GPIO_PIN=17
GPIO_PULL_UP=1
```

Edit that file to change camera index, GPIO pin, resolution, port, or fullscreen
mode, then restart:

```bash
sudo systemctl restart phases-de-la-lune
```

Useful service commands:

```bash
sudo systemctl status phases-de-la-lune
sudo journalctl -u phases-de-la-lune -f
```

On the Pi, install system camera/OpenCV dependencies first. If you use the
standard Raspberry Pi OS packages, this is usually a good starting point:

```bash
sudo apt update
sudo apt install python3-venv python3-opencv python3-gpiozero
```

Then install the Python web dependencies:

```bash
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
pip install flask numpy
```

Run fullscreen with the GPIO switch (same pin as production — BCM `17`):

```bash
python pi_camera_switcher.py --gpio-pin 17 --gpio-pull-up
```

The control webpage binds to `0.0.0.0:8080`, so it will be reachable from a
device connected to the Pi hotspot at:

```text
http://<pi-hotspot-ip>:8080
```

To make the address easier to remember, configure mDNS on the Pi:

```bash
chmod +x setup_lune_local.sh
sudo ./setup_lune_local.sh
sudo reboot
```

After reboot, devices connected to the Pi hotspot should be able to open:

```text
http://lune.local:8080
```

You can choose another name by passing it to the script:

```bash
sudo ./setup_lune_local.sh phases-lune
```

The hotspot itself should be configured at the OS level with NetworkManager,
`hostapd`, or Raspberry Pi OS's built-in hotspot tooling.

If your Pi uses NetworkManager and you want a quick hotspot helper:

```bash
chmod +x setup_hotspot_networkmanager.sh
sudo SSID="Phases-de-la-Lune" PASSWORD="lune12345" ./setup_hotspot_networkmanager.sh
```

Be careful running hotspot setup over SSH, because changing Wi-Fi can disconnect
your session.

To open the controls at `http://lune.local` without `:8080`, install an nginx
reverse proxy:

```bash
chmod +x setup_nginx_lune.sh
sudo ./setup_nginx_lune.sh
```

The app keeps listening on port `8080`; nginx serves it on port `80`. If you
changed the app port in `/etc/default/phases-de-la-lune`, run:

```bash
sudo APP_PORT=8081 ./setup_nginx_lune.sh
```
