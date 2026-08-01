#!/bin/bash
# Install RC Audio RX on Raspberry Pi (Pi 2 / Pi 3 / Pi 4 / Pi Zero).
# Run on the Pi after copying the bundle or cloning the repo:
#   cd pi && sudo bash install.sh

set -euo pipefail

INSTALL_DIR="/opt/rc-audio-rx"
SERVICE="rc-audio-rx.service"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root: sudo bash install.sh"
  exit 1
fi

echo "==> Installing system packages..."
apt-get update -qq
apt-get install -y --no-install-recommends \
  python3 python3-venv python3-pip \
  portaudio19-dev libportaudio2 \
  libatlas-base-dev || true

echo "==> Creating install directory $INSTALL_DIR ..."
mkdir -p "$INSTALL_DIR"

echo "==> Copying application files..."
cp "$ROOT_DIR/protocol.py" "$INSTALL_DIR/"
cp "$ROOT_DIR/rc_rx_ardupilot.py" "$INSTALL_DIR/"
cp "$ROOT_DIR/requirements-pi.txt" "$INSTALL_DIR/"

if [[ -f "$INSTALL_DIR/config.json" ]]; then
  echo "    Keeping existing config.json"
else
  cp "$SCRIPT_DIR/config.example.json" "$INSTALL_DIR/config.json"
  echo "    Wrote config.json from example (edit before flying)"
fi

echo "==> Creating Python venv..."
python3 -m venv "$INSTALL_DIR/venv"
"$INSTALL_DIR/venv/bin/pip" install --upgrade pip
"$INSTALL_DIR/venv/bin/pip" install -r "$INSTALL_DIR/requirements-pi.txt"

chown -R pi:pi "$INSTALL_DIR"

echo "==> Installing systemd service..."
cp "$SCRIPT_DIR/$SERVICE" "/etc/systemd/system/$SERVICE"
systemctl daemon-reload

echo ""
echo "Installed to $INSTALL_DIR"
echo ""
echo "Next steps:"
echo "  1. Edit config:  sudo nano $INSTALL_DIR/config.json"
echo "  2. List audio:   sudo -u pi $INSTALL_DIR/venv/bin/python3 $INSTALL_DIR/rc_rx_ardupilot.py --list"
echo "  3. Bench test:   sudo -u pi $INSTALL_DIR/venv/bin/python3 $INSTALL_DIR/rc_rx_ardupilot.py --config $INSTALL_DIR/config.json --monitor"
echo "  4. Enable boot:  sudo systemctl enable $SERVICE && sudo systemctl start $SERVICE"
echo "  5. View logs:    journalctl -u $SERVICE -f"
