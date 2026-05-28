#!/usr/bin/env bash
set -euo pipefail

# Reverse-proxy port 80 -> the Phases de la Lune web app (default :8080)
# so you can open http://lune.local without a port number.
#
# Usage:
#   chmod +x setup_nginx_lune.sh
#   sudo ./setup_nginx_lune.sh
#
# Optional environment variables:
#   HOSTNAME=lune          # server_name in nginx
#   APP_PORT=8080          # port where pi_camera_switcher listens
#   SITE_NAME=phases-de-la-lune

HOSTNAME="${HOSTNAME:-lune}"
APP_PORT="${APP_PORT:-8080}"
SITE_NAME="${SITE_NAME:-phases-de-la-lune}"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run with sudo: sudo $0" >&2
  exit 1
fi

if ! command -v nginx >/dev/null 2>&1; then
  echo "Installing nginx..."
  apt update
  apt install -y nginx
fi

SITE_AVAILABLE="/etc/nginx/sites-available/${SITE_NAME}"
SITE_ENABLED="/etc/nginx/sites-enabled/${SITE_NAME}"

echo "Writing nginx site config..."
cat >"${SITE_AVAILABLE}" <<EOF
# Managed by setup_nginx_lune.sh — proxy http://${HOSTNAME}.local to the app on port ${APP_PORT}.

server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name ${HOSTNAME}.local ${HOSTNAME} _;

    location / {
        proxy_pass http://127.0.0.1:${APP_PORT};
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }

    location /stream.mjpg {
        proxy_pass http://127.0.0.1:${APP_PORT}/stream.mjpg;
        proxy_buffering off;
        proxy_read_timeout 3600s;
        proxy_set_header Host \$host;
    }
}
EOF

echo "Enabling site..."
ln -sf "${SITE_AVAILABLE}" "${SITE_ENABLED}"

if [[ -e /etc/nginx/sites-enabled/default ]]; then
  echo "Disabling default nginx site..."
  rm -f /etc/nginx/sites-enabled/default
fi

echo "Testing nginx configuration..."
nginx -t

echo "Reloading nginx..."
systemctl enable --now nginx
systemctl reload nginx

echo
echo "Done. The control page should be available at:"
echo "  http://${HOSTNAME}.local"
echo
echo "The app still runs on port ${APP_PORT} internally."
echo "If the page does not load, check the service:"
echo "  sudo systemctl status phases-de-la-lune"
echo "  curl -I http://127.0.0.1:${APP_PORT}/"
