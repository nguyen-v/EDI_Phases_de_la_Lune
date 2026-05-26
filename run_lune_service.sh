#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

DISPLAY_BACKEND="${DISPLAY_BACKEND:-both}"
CAMERA_INDEX="${CAMERA_INDEX:-0}"
WIDTH="${WIDTH:-3840}"
HEIGHT="${HEIGHT:-2160}"
FPS="${FPS:-30}"
WEB_FPS="${WEB_FPS:-10}"
HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8080}"
VIDEOS_DIR="${VIDEOS_DIR:-${APP_DIR}/videos}"
SETTINGS_FILE="${SETTINGS_FILE:-${APP_DIR}/camera_settings.json}"
FULLSCREEN="${FULLSCREEN:-1}"
GPIO_PIN="${GPIO_PIN:-}"
GPIO_PULL_UP="${GPIO_PULL_UP:-1}"

args=(
  --display-backend "${DISPLAY_BACKEND}"
  --camera-index "${CAMERA_INDEX}"
  --width "${WIDTH}"
  --height "${HEIGHT}"
  --fps "${FPS}"
  --web-fps "${WEB_FPS}"
  --host "${HOST}"
  --port "${PORT}"
  --videos-dir "${VIDEOS_DIR}"
  --settings-file "${SETTINGS_FILE}"
)

if [[ "${FULLSCREEN}" != "1" ]]; then
  args+=(--windowed)
fi

if [[ -n "${GPIO_PIN}" ]]; then
  args+=(--gpio-pin "${GPIO_PIN}")
  if [[ "${GPIO_PULL_UP}" == "1" ]]; then
    args+=(--gpio-pull-up)
  fi
fi

cd "${APP_DIR}"
exec "${APP_DIR}/.venv/bin/python" "${APP_DIR}/pi_camera_switcher.py" "${args[@]}"
