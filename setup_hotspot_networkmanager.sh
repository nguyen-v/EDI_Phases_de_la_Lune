#!/usr/bin/env bash
set -euo pipefail

SSID="${SSID:-Phases-de-la-Lune}"
PASSWORD="${PASSWORD:-lune12345}"
CONNECTION_NAME="${CONNECTION_NAME:-phases-de-la-lune-hotspot}"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run with sudo: sudo $0" >&2
  exit 1
fi

if ! command -v nmcli >/dev/null 2>&1; then
  echo "NetworkManager/nmcli is not installed. Install or configure the hotspot manually." >&2
  exit 1
fi

if [[ "${#PASSWORD}" -lt 8 ]]; then
  echo "Hotspot password must be at least 8 characters." >&2
  exit 1
fi

echo "Creating/updating hotspot '${SSID}'..."
nmcli connection delete "${CONNECTION_NAME}" >/dev/null 2>&1 || true
nmcli device wifi hotspot \
  ifname wlan0 \
  con-name "${CONNECTION_NAME}" \
  ssid "${SSID}" \
  password "${PASSWORD}"

nmcli connection modify "${CONNECTION_NAME}" connection.autoconnect yes

echo
echo "Hotspot configured."
echo "SSID: ${SSID}"
echo "Password: ${PASSWORD}"
echo
echo "After connecting to the hotspot, open:"
echo "  http://lune.local:8080"
