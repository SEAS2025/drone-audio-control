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

import json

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



DEFAULT_CONFIG = {

    "input_device": None,

    "mavlink": "/dev/ttyUSB0",

    "baud": 57600,

    "sysid": 1,

    "timeout_ms": 500,

    "rate_hz": 10.0,

    "monitor": False,

    "override_channel": 16,

    "override_on_us": 2000,

    "override_off_us": 1000,

}





def load_config(path: Path | None) -> dict:

    cfg = dict(DEFAULT_CONFIG)

    if path is None:

        for candidate in (

            Path(__file__).with_name("config.json"),

            Path(__file__).with_name("pi") / "config.json",

            Path(__file__).with_name("mapping.json"),

        ):

            if candidate.is_file():

                path = candidate

                break

    if path is None or not path.is_file():

        return cfg



    with path.open(encoding="utf-8") as f:

        raw = json.load(f)



    for key in DEFAULT_CONFIG:

        if key in raw and raw[key] is not None:

            cfg[key] = raw[key]



    # mapping.json nests override keys at top level too

    for key in ("override_channel", "override_on_us", "override_off_us"):

        if key in raw and raw[key] is not None:

            cfg[key] = raw[key]



    cfg["_config_path"] = str(path)

    return cfg





def override_active(channels_us: list[int], cfg: dict) -> bool:

    ch = int(cfg["override_channel"])

    on = int(cfg["override_on_us"])

    off = int(cfg["override_off_us"])

    threshold = (on + off) // 2

    if len(channels_us) < ch:

        return False

    return int(channels_us[ch - 1]) >= threshold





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





def run(cfg: dict) -> None:

    input_device = cfg["input_device"]

    if input_device is not None:

        input_device = int(input_device)



    rc = MavlinkRc(str(cfg["mavlink"]), int(cfg["baud"]), int(cfg["sysid"]))

    buffer = np.zeros(0, dtype=np.float32)

    last_good = 0.0

    last_channels = [PWM_CENTER] * NUM_CHANNELS

    block = int(SAMPLE_RATE * 0.05)  # 50 ms blocks

    timeout_ms = int(cfg["timeout_ms"])

    rate_hz = float(cfg["rate_hz"])

    monitor = bool(cfg["monitor"])



    print(f"Listening on audio device {input_device} @ {SAMPLE_RATE} Hz")

    print(f"Override rate {rate_hz} Hz, link timeout {timeout_ms} ms")

    print(

        f"Override gate: ch{cfg['override_channel']} >= "

        f"{(int(cfg['override_on_us']) + int(cfg['override_off_us'])) // 2} us"

    )

    if cfg.get("_config_path"):

        print(f"Config: {cfg['_config_path']}")

    if monitor:

        print("Monitor mode - status line updates each override tick")



    last_status = 0.0



    def callback(indata, _frames, _time, _status):  # noqa: ARG001

        nonlocal buffer, last_good, last_channels

        buffer = np.concatenate([buffer, indata[:, 0].astype(np.float32)])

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

                link_ok = (now - last_good) * 1000.0 <= timeout_ms

                if link_ok:

                    if override_active(last_channels, cfg):

                        rc.send_override(last_channels)

                        tag = "APM"

                    else:

                        rc.send_override(None)

                        tag = "RC"

                else:

                    rc.send_override(None)

                    tag = "LOST"



                if monitor or (now - last_status) >= 2.0:

                    last_status = now

                    ch = " ".join(f"{u:4d}" for u in last_channels)

                    age_ms = int((now - last_good) * 1000) if last_good else -1

                    print(f"\r{tag:4s}  age={age_ms:4d}ms  {ch}  ", end="", flush=True)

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





def mavlink_test(cfg: dict) -> None:

    rc = MavlinkRc(str(cfg["mavlink"]), int(cfg["baud"]), int(cfg["sysid"]))

    print("MAVLink OK. Press Ctrl+C to exit (override released on exit).")

    try:

        while True:

            time.sleep(1)

    except KeyboardInterrupt:

        print("\nDone.")

    finally:

        rc.close()





def apply_cli_overrides(cfg: dict, args: argparse.Namespace) -> dict:

    if args.input_device is not None:

        cfg["input_device"] = args.input_device

    if args.mavlink is not None:

        cfg["mavlink"] = args.mavlink

    if args.baud is not None:

        cfg["baud"] = args.baud

    if args.sysid is not None:

        cfg["sysid"] = args.sysid

    if args.timeout is not None:

        cfg["timeout_ms"] = args.timeout

    if args.rate is not None:

        cfg["rate_hz"] = args.rate

    if args.monitor:

        cfg["monitor"] = True

    return cfg





def main() -> int:

    p = argparse.ArgumentParser(description="Pi: audio → ArduPilot RC_CHANNELS_OVERRIDE")

    p.add_argument("--config", type=Path, help="JSON config (default: config.json or mapping.json)")

    p.add_argument("--list", action="store_true", help="List audio devices")

    p.add_argument("--decode-wav", type=Path, help="Test decode on a WAV file")

    p.add_argument("--mavlink-test", action="store_true", help="Verify MAVLink heartbeat only")

    p.add_argument("--input-device", type=int, help="sounddevice input index")

    p.add_argument("--mavlink", default=None, help="MAVLink connection (serial path or udp:host:port)")

    p.add_argument("--baud", type=int, default=None)

    p.add_argument("--sysid", type=int, default=None, help="Expected autopilot system id")

    p.add_argument("--timeout", type=int, default=None, help="Link lost after N ms silence")

    p.add_argument("--rate", type=float, default=None, help="MAVLink override send rate Hz")

    p.add_argument("--monitor", action="store_true", help="Fast status line updates")

    args = p.parse_args()



    if args.list:

        list_devices()

        return 0

    if args.decode_wav:

        decode_wav(args.decode_wav)

        return 0



    cfg = load_config(args.config)

    cfg = apply_cli_overrides(cfg, args)



    if args.mavlink_test:

        mavlink_test(cfg)

        return 0



    run(cfg)

    return 0





if __name__ == "__main__":

    sys.exit(main())

