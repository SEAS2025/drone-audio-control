#!/usr/bin/env python3
"""
Aircraft Raspberry Pi: Baofeng speaker audio → decode tone frames → ArduPilot RC override.

Wiring (typical APRS/digirig-style cable on aircraft Baofeng):
  Radio speaker/earphone out → USB sound card LINE IN
  Pi UART/USB → ArduPilot TELEM port (57600 default)

ArduPilot setup (Mission Planner / params):
  SERIALx_PROTOCOL = 2 (MAVLink2) on the telem port used
  RC_OVERRIDE_TIME = 3 (seconds; extend if needed for slow link)
  Optionally test on bench with USB before flying.

Failsafe: if no valid frame for --timeout ms, RC override is released so ArduPilot
uses normal RC/failsafe (RTL, etc.).
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

try:
    import sounddevice as sd
except ImportError as exc:
    raise SystemExit("Install sounddevice: pip install sounddevice numpy") from exc

from protocol import NUM_CHANNELS, SAMPLE_RATE, decode_stream, find_and_decode, PWM_CENTER

RELEASE = 65535  # UINT16_MAX = release override on that channel


class MavlinkRc:
    def __init__(self, connect: str, baud: int, sysid: int) -> None:
        try:
            from pymavlink import mavutil
        except ImportError as exc:
            raise SystemExit("Install pymavlink: pip install pymavlink") from exc

        if connect.startswith("/dev") or connect.startswith("COM"):
            self.master = mavutil.mavlink_connection(connect, baud=baud)
        else:
            self.master = mavutil.mavlink_connection(connect)
        self.target_system = sysid
        self.target_component = 1
        print(f"Waiting for heartbeat on {connect}...")
        self.master.wait_heartbeat(timeout=30)
        self.target_system = self.master.target_system
        print(f"Heartbeat from system {self.target_system}")

    def send_override(self, channels_us: list[int] | None) -> None:
        if channels_us is None:
            chans = [RELEASE] * 18
        else:
            chans = list(channels_us[:NUM_CHANNELS]) + [RELEASE] * (18 - NUM_CHANNELS)
            while len(chans) < 18:
                chans.append(RELEASE)
        self.master.mav.rc_channels_override_send(
            self.target_system,
            self.target_component,
            *chans[:18],
        )

    def close(self) -> None:
        self.send_override(None)


def run(
    input_device: int | None,
    mavlink: str,
    baud: int,
    sysid: int,
    timeout_ms: int,
    rate_hz: float,
    monitor: bool,
) -> None:
    rc = MavlinkRc(mavlink, baud, sysid)
    buffer = np.zeros(0, dtype=np.float32)
    last_good = 0.0
    last_channels = [PWM_CENTER] * NUM_CHANNELS
    block = int(SAMPLE_RATE * 0.05)  # 50 ms blocks

    print(f"Listening on audio device {input_device} @ {SAMPLE_RATE} Hz")
    print(f"Override rate {rate_hz} Hz, link timeout {timeout_ms} ms")
    if monitor:
        print("Monitor mode - decoded channels printed, MAVLink override active")

    def callback(indata, _frames, _time, _status):  # noqa: ARG001
        nonlocal buffer, last_good, last_channels
        buffer = np.concatenate([buffer, indata[:, 0].astype(np.float32)])
        # Keep ~2 frames of history
        max_len = int(SAMPLE_RATE * 0.5)
        if len(buffer) > max_len:
            buffer = buffer[-max_len:]
        result, _end = find_and_decode(buffer, SAMPLE_RATE)
        if result:
            last_good = time.time()
            last_channels = result.channels_us

    try:
        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
            device=input_device,
            blocksize=block,
            callback=callback,
        ):
            period = 1.0 / rate_hz
            while True:
                now = time.time()
                if (now - last_good) * 1000.0 <= timeout_ms:
                    rc.send_override(last_channels)
                    if monitor:
                        ch = " ".join(f"{u:4d}" for u in last_channels)
                        print(f"\rOK  {ch}  conf   ", end="", flush=True)
                else:
                    rc.send_override(None)
                    if monitor:
                        print("\rLOST LINK - override released     ", end="", flush=True)
                time.sleep(period)
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        rc.close()


def list_devices() -> None:
    print(sd.query_devices())


def decode_wav(path: Path) -> None:
    import wave

    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if sr != SAMPLE_RATE:
        # Simple decimation if needed
        factor = max(1, int(round(sr / SAMPLE_RATE)))
        samples = samples[::factor]
    frames = decode_stream(samples, SAMPLE_RATE)
    if not frames:
        result, _ = find_and_decode(samples, SAMPLE_RATE)
        if result:
            print("Decoded:", result.channels_us, "sync=", result.sync_ok, "conf=", round(result.confidence, 1))
        else:
            print("No frame decoded")
        return
    print(f"Decoded {len(frames)} frame(s); last channels:", frames[-1].channels_us)
    print("sync=", frames[-1].sync_ok, "conf=", round(frames[-1].confidence, 1))


def main() -> int:
    p = argparse.ArgumentParser(description="Pi: audio → ArduPilot RC_CHANNELS_OVERRIDE")
    p.add_argument("--list", action="store_true", help="List audio devices")
    p.add_argument("--decode-wav", type=Path, help="Test decode on a WAV file")
    p.add_argument("--input-device", type=int, help="sounddevice input index")
    p.add_argument(
        "--mavlink",
        default="/dev/ttyUSB0",
        help="MAVLink connection (serial path or udp:host:port)",
    )
    p.add_argument("--baud", type=int, default=57600)
    p.add_argument("--sysid", type=int, default=1, help="Expected autopilot system id")
    p.add_argument("--timeout", type=int, default=500, help="Link lost after N ms silence")
    p.add_argument("--rate", type=float, default=10.0, help="MAVLink override send rate Hz")
    p.add_argument("--monitor", action="store_true")
    args = p.parse_args()

    if args.list:
        list_devices()
        return 0
    if args.decode_wav:
        decode_wav(args.decode_wav)
        return 0

    run(args.input_device, args.mavlink, args.baud, args.sysid, args.timeout, args.rate, args.monitor)
    return 0


if __name__ == "__main__":
    sys.exit(main())
