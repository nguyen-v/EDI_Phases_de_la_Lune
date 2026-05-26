#!/usr/bin/env bash
set -euo pipefail

HOSTNAME="${1:-lune}"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run with sudo: sudo $0 ${HOSTNAME}" >&2
  exit 1
fi

echo "Installing mDNS support..."
apt update
apt install -y avahi-daemon

echo "Setting hostname to '${HOSTNAME}'..."
hostnamectl set-hostname "${HOSTNAME}"

echo "Enabling Avahi/mDNS..."
systemctl enable --now avahi-daemon

echo
echo "Done. Reboot the Raspberry Pi, then open:"
echo "  http://${HOSTNAME}.local:8080"
echo
echo "If your phone does not resolve .local names, use the Pi hotspot IP instead."
