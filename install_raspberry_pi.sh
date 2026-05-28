#!/usr/bin/env bash
set -euo pipefail

HOSTNAME="${HOSTNAME:-lune}"
SERVICE_NAME="${SERVICE_NAME:-phases-de-la-lune}"
APP_USER="${APP_USER:-${SUDO_USER:-pi}}"
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_UID="$(id -u "${APP_USER}")"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run with sudo: sudo $0" >&2
  exit 1
fi

echo "Installing system packages..."
apt update
apt install -y \
  avahi-daemon \
  ffmpeg \
  python3-gpiozero \
  python3-opencv \
  python3-pip \
  python3-venv \
  v4l-utils

echo "Creating Python environment..."
sudo -u "${APP_USER}" python3 -m venv --system-site-packages "${APP_DIR}/.venv"
sudo -u "${APP_USER}" "${APP_DIR}/.venv/bin/python" -m pip install --upgrade pip
sudo -u "${APP_USER}" "${APP_DIR}/.venv/bin/python" -m pip install flask numpy

echo "Preparing app folders and permissions..."
sudo -u "${APP_USER}" mkdir -p "${APP_DIR}/videos"
chmod +x "${APP_DIR}/run_lune_service.sh" "${APP_DIR}/setup_lune_local.sh" "${APP_DIR}/setup_nginx_lune.sh"
usermod -aG video,gpio,input "${APP_USER}" || true

echo "Configuring mDNS hostname '${HOSTNAME}.local'..."
hostnamectl set-hostname "${HOSTNAME}"
systemctl enable --now avahi-daemon

echo "Writing /etc/default/${SERVICE_NAME}..."
cat >"/etc/default/${SERVICE_NAME}" <<EOF
# Phases de la Lune runtime settings.
# Edit this file, then run: sudo systemctl restart ${SERVICE_NAME}

DISPLAY_BACKEND=both
CAMERA_INDEX=0
WIDTH=3840
HEIGHT=2160
FPS=30
WEB_FPS=10
HOST=0.0.0.0
PORT=8080
VIDEOS_DIR=${APP_DIR}/videos
SETTINGS_FILE=${APP_DIR}/camera_settings.json

# FULLSCREEN=1 omits --windowed. Set to 0 for a window during debugging.
FULLSCREEN=1

# Optional physical switch. Example:
# GPIO_PIN=17
# GPIO_PULL_UP=1
GPIO_PIN=
GPIO_PULL_UP=1

# GUI display environment for fullscreen ffplay.
DISPLAY=:0
XDG_RUNTIME_DIR=/run/user/${APP_UID}
EOF

echo "Writing systemd service..."
cat >"/etc/systemd/system/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=Phases de la Lune camera switcher
After=network-online.target graphical.target avahi-daemon.service
Wants=network-online.target

[Service]
Type=simple
User=${APP_USER}
WorkingDirectory=${APP_DIR}
EnvironmentFile=/etc/default/${SERVICE_NAME}
Environment=DISPLAY=:0
Environment=XDG_RUNTIME_DIR=/run/user/${APP_UID}
ExecStartPre=/bin/sleep 5
ExecStart=${APP_DIR}/run_lune_service.sh
Restart=always
RestartSec=2

[Install]
WantedBy=graphical.target
EOF

echo "Enabling boot service..."
systemctl daemon-reload
systemctl enable --now "${SERVICE_NAME}.service"

echo
echo "Install complete."
echo "After reboot, the app should start automatically in fullscreen."
echo "Controls URL: http://${HOSTNAME}.local:8080"
echo
echo "Useful commands:"
echo "  sudo systemctl status ${SERVICE_NAME}"
echo "  sudo systemctl restart ${SERVICE_NAME}"
echo "  sudo journalctl -u ${SERVICE_NAME} -f"
echo
echo "If fullscreen does not appear, make sure the Pi boots into a desktop session"
echo "with display output attached, then restart the service."
