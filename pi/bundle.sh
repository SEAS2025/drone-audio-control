#!/bin/bash
# Build a minimal deploy tarball from the dev machine (Linux/macOS/Git Bash).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
OUT="$ROOT_DIR/rc-audio-pi-bundle.tar.gz"

cd "$ROOT_DIR"
tar czf "$OUT" \
  protocol.py \
  rc_rx_ardupilot.py \
  requirements-pi.txt \
  pi/config.example.json \
  pi/install.sh \
  pi/rc-audio-rx.service \
  pi/README.md

echo "Created $OUT"
echo "Copy to Pi:  scp $OUT pi@<pi-ip>:~"
echo "On Pi:       tar xzf rc-audio-pi-bundle.tar.gz && cd pi && sudo bash install.sh"
