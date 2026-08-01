# Raspberry Pi 2 — RC Audio RX

Decode tone frames from the aircraft Baofeng speaker audio and send **MAVLink RC_CHANNELS_OVERRIDE** to ArduPilot.

Tested target: **Raspberry Pi 2** (and newer) running Raspberry Pi OS with Python 3.

## What gets installed

| Path | Purpose |
|------|---------|
| `/opt/rc-audio-rx/` | Application + venv |
| `/opt/rc-audio-rx/config.json` | Audio device, MAVLink port, override gate |
| `rc-audio-rx.service` | systemd unit (auto-start on boot) |

## Hardware

```
Air Baofeng speaker out ──► USB sound card LINE IN ──► Pi
Pi UART/USB-TTL ──► ArduPilot TELEM (57600)
Onboard RC receiver ──► ArduPilot RC IN (used when ch16=1000 / override released)
```

Use a **3.3 V USB-TTL** adapter. Many flight controllers are 3.3 V logic.

### Pi 2 notes

- Prefer a **USB sound card** for line-in (built-in audio has no mic/line input on most Pi boards).
- Pi 2 is slow but sufficient: decode runs at ~8 kHz in 50 ms blocks (~1.5 Hz frame rate from ground TX).
- If CPU is tight, disable desktop: `sudo raspi-config` → Boot → Console.

## Deploy from your laptop

### Option A — zip bundle (Windows)

On the ground PC:

```powershell
cd C:\Users\User\drone-audio-control\pi
.\bundle.ps1
scp ..\rc-audio-pi-bundle.zip pi@<pi-ip>:~
```

On the Pi:

```bash
unzip rc-audio-pi-bundle.zip
cd pi
sudo bash install.sh
```

### Option B — git / full repo

```bash
git clone https://github.com/SEAS2025/drone-audio-control.git
cd drone-audio-control/pi
sudo bash install.sh
```

## Configuration

Edit `/opt/rc-audio-rx/config.json`:

```json
{
  "input_device": 1,
  "mavlink": "/dev/ttyUSB0",
  "baud": 57600,
  "timeout_ms": 500,
  "monitor": true,
  "override_channel": 16,
  "override_on_us": 2000,
  "override_off_us": 1000
}
```

| Key | Meaning |
|-----|---------|
| `input_device` | USB sound card index from `--list` (`null` = system default) |
| `mavlink` | Serial device or `udp:127.0.0.1:14550` for SITL |
| `override_channel` | Ground TX sets ch16 **2000** = Pi sends override; **1000** = release to onboard RC |
| `timeout_ms` | No valid audio frame → release override (failsafe) |

## Bench test (before wiring the radio)

1. **List audio devices**

   ```bash
   sudo -u pi /opt/rc-audio-rx/venv/bin/python3 /opt/rc-audio-rx/rc_rx_ardupilot.py --list
   ```

2. **Decode a WAV from the ground PC**

   Copy `test_frame.wav` (from `rc_tx.py --wav`) to the Pi:

   ```bash
   /opt/rc-audio-rx/venv/bin/python3 /opt/rc-audio-rx/rc_rx_ardupilot.py --decode-wav test_frame.wav
   ```

3. **MAVLink only** (FC connected, no audio)

   ```bash
   /opt/rc-audio-rx/venv/bin/python3 /opt/rc-audio-rx/rc_rx_ardupilot.py --config /opt/rc-audio-rx/config.json --mavlink-test
   ```

4. **Live audio + MAVLink**

   ```bash
   sudo -u pi /opt/rc-audio-rx/venv/bin/python3 /opt/rc-audio-rx/rc_rx_ardupilot.py --config /opt/rc-audio-rx/config.json --monitor
   ```

   Status line:

   - `APM` — override active (ch16 high, all 16 channels forwarded)
   - `RC` — audio OK but ch16 low (override released, onboard RC in control)
   - `LOST` — no recent frame (override released)

## Run as a service

```bash
sudo systemctl enable rc-audio-rx
sudo systemctl start rc-audio-rx
journalctl -u rc-audio-rx -f
```

Stop/disable:

```bash
sudo systemctl stop rc-audio-rx
sudo systemctl disable rc-audio-rx
```

## ArduPilot parameters

| Parameter | Value |
|-----------|-------|
| `SERIALx_PROTOCOL` | 2 (MAVLink2) on the telem port wired to Pi |
| `RC_OVERRIDE_TIME` | 3–10 s (extend for slow audio link) |
| Failsafe | RTL / HOLD when override stops |

Ground-side mapping (Mission Planner `RCx_OPTION`, flight modes on ch5) lives in the repo `mapping.json` — configure on the FC once; the Pi only forwards PWM values.

## Troubleshooting

| Symptom | Check |
|---------|-------|
| No audio decode | `input_device` index, Baofeng volume, cable to **line in** not mic |
| Always `LOST` | Ground TX armed? Same RF freq? Acoustic feedback if testing in one room |
| Always `RC`, never `APM` | Ground TX in **APM CONTROL** mode with ch16 at 2000 |
| No heartbeat | `/dev/ttyUSB0` vs `/dev/serial0`, baud 57600, TELEM port protocol |
| Permission denied on serial | `sudo usermod -aG dialout pi` then re-login |
