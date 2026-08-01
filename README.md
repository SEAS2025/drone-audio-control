# RC Audio Control (Baofeng → Raspberry Pi → ArduPilot)

Joystick/throttle audio link for **bench or experimental** RC over ham Baofeng radios with APRS audio cables.

## Architecture

```
[Laptop]  X-56 stick + throttle
    ↓ rc_tx.py (tone frames @ 8 kHz)
[PC audio out] → APRS mic cable → [Ground Baofeng] ~~RF~~ [Air Baofeng]
    ↓ speaker/earphone out → USB sound card
[Raspberry Pi] rc_rx_ardupilot.py
    ↓ MAVLink RC_CHANNELS_OVERRIDE
[ArduPilot] flight controller
```

### Tone protocol (`protocol.py`)

Each frame (~645 ms):

1. **Sync** — 2400 Hz, 60 ms  
2. **16 channels** — 35 ms each, frequency 1100–2100 Hz (= PWM 1000–2000 µs)  
3. **Gap** — 25 ms silence  

~1.5 updates/sec over the voice link. Fine for slow testing; not competition FPV latency.

## Ground station (Windows laptop)

Your X-56 is detected as device **0** (stick) and **1** (throttle).

```powershell
cd C:\Users\User\drone-audio-control
$py = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
& $py -m pip install -r requirements.txt

# List joysticks + audio devices
& $py rc_tx.py --list

# Watch stick values (µs)
& $py rc_tx.py --monitor

# Stream audio (SPACE=arm, ESC=quit)
& $py rc_tx.py --device 3

# 5-second test WAV for loopback / Pi decode test
& $py rc_tx.py --wav test_frame.wav
```

### X-56 button mapping (ArduPilot)

All **53 buttons** (17 stick + 36 throttle) are cataloged in `x56_buttons.json` with labels, locations, and RC channel assignments. Channels 6–16 aggregate buttons from the catalog (any pressed = 2000 µs).

| Ch | Function | Controls |
|----|----------|----------|
| 1–4 | Roll / pitch / throttle / yaw | Stick + throttle axes |
| 5 | Flight mode | Mode knob M1/M2/S1 |
| 6–16 | Aux | All remaining stick + throttle buttons (see catalog) |

Edit `x56_buttons.json` to change which RC channel a button maps to. Run `python probe_buttons.py` to verify button indices on your driver.

ArduPilot params (see `mapping.json` `apm_params`):
- `FLTMODE_CH=5`, map modes at PWM 1000 / 1500 / 2000
- Assign `RCx_OPTION` on aux channels as needed


## Aircraft Raspberry Pi

See **[pi/README.md](pi/README.md)** for the full Pi 2 install guide (systemd service, config file, deploy bundle).

Quick deploy from Windows:

```powershell
cd pi
.\bundle.ps1
scp ..\rc-audio-pi-bundle.zip pi@<pi-ip>:~
```

On the Pi:

```bash
unzip rc-audio-pi-bundle.zip && cd pi && sudo bash install.sh
sudo nano /opt/rc-audio-rx/config.json   # set input_device + mavlink port
sudo systemctl enable rc-audio-rx && sudo systemctl start rc-audio-rx
```

Manual run (no install):

```bash
python3 rc_rx_ardupilot.py --list
python3 rc_rx_ardupilot.py --config pi/config.example.json --monitor
python3 rc_rx_ardupilot.py --mavlink udp:127.0.0.1:14550 --monitor
```

### ArduPilot parameters

| Parameter | Suggested |
|-----------|-----------|
| `SERIALx_PROTOCOL` | 2 (MAVLink2) on telem port |
| `RC_OVERRIDE_TIME` | 3–10 (seconds) |
| Failsafe | Configure RTL / HOLD when override stops |

When the Pi loses audio for 500 ms (default), it **releases** override (`65535`) so the FC failsafes normally.

### Pi wiring

| Baofeng | Pi |
|---------|-----|
| Speaker / earphone out (via APRS cable) | USB sound **line in** |
| GND | USB ground |

| ArduPilot TELEM | Pi |
|-----------------|-----|
| TX | RX (via level shifter if 5V) |
| RX | TX |
| GND | GND |

Use a **3.3 V USB-TTL** adapter; many flight controllers are 3.3 V logic.

## Baofeng setup

1. Same simplex frequency on **both** radios ( licensed band only ).  
2. Ground: PC audio → mic, **VOX** or manual PTT.  
3. Air: volume mid-high; disable squelch artifacts if possible.  
4. Start **disarmed** on ground (TX sends failsafe: throttle low).

## Legal / safety

- FCC Part 97 limits automated / model control on amateur bands — verify rules before flying.  
- Baofeng + voice FM is **not** an certified RC link.  
- Test tethered / prop-off first. Use a physical kill switch.  
- Never fly over people with this link.

## Files

| File | Role |
|------|------|
| `protocol.py` | Shared encode/decode |
| `rc_tx.py` | Ground transmitter |
| `rc_rx_ardupilot.py` | Pi receiver + MAVLink |
| `pi/` | Pi 2 install script, systemd unit, config, deploy bundle |
| `x56_buttons.json` | Full X-56 button catalog (53 buttons) |
| `mapping.json` | 16-channel APM layout |
| `rc_audio.py` | Legacy PPM experiment (optional) |
