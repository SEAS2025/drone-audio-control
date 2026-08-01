#!/usr/bin/env python3
"""
X-56 joystick/throttle → PPM-over-audio for RC control via Baofeng APRS/mic cables.

Outputs a classic RC trainer PPM stream as audio so a ground-side PPM decoder
(or companion radio modem) can recover stick channels.

IMPORTANT LEGAL / SAFETY NOTES
- Operate only on frequencies and modes you are licensed and authorized to use.
- Amateur radio model-craft control is restricted (see FCC Part 97.215 and local rules).
- Baofengs are not aircraft-certified control links; use only for experiments where
  loss of link is safe (no people nearby, line-of-sight, kill switch ready).
- Keep TX power, duty cycle, and band plan legal. Do not key up without a valid reason.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np

try:
    import pygame
except ImportError as exc:
    raise SystemExit("Install pygame: pip install pygame") from exc

try:
    import sounddevice as sd
except ImportError as exc:
    raise SystemExit("Install sounddevice: pip install sounddevice") from exc

CONFIG_PATH = Path(__file__).with_name("mapping.json")
SAMPLE_RATE = 44100
PPM_FRAME_MS = 22.5  # ~22.5 ms frame (classic 8-ch trainer)
PPM_SYNC_LOW_MS = 0.3
PPM_PULSE_MS = 0.3
CHANNEL_CENTER_US = 1500
CHANNEL_MIN_US = 1000
CHANNEL_MAX_US = 2000


@dataclass
class AxisMap:
    device: int
    axis: int
    invert: bool = False
    deadzone: float = 0.05


DEFAULT_MAP = {
    # Channel order: roll, pitch, throttle, yaw, aux1, aux2, aux3, aux4
    "channels": [
        {"name": "roll", "device": 0, "axis": 0, "invert": False, "deadzone": 0.05},
        {"name": "pitch", "device": 0, "axis": 1, "invert": True, "deadzone": 0.05},
        {"name": "throttle", "device": 1, "axis": 0, "invert": False, "deadzone": 0.02},
        {"name": "yaw", "device": 0, "axis": 2, "invert": False, "deadzone": 0.05},
        {"name": "aux1", "device": 1, "axis": 1, "invert": False, "deadzone": 0.05},
        {"name": "aux2", "device": 1, "axis": 2, "invert": False, "deadzone": 0.05},
        {"name": "aux3", "device": 0, "axis": 3, "invert": False, "deadzone": 0.05},
        {"name": "aux4", "device": 1, "axis": 3, "invert": False, "deadzone": 0.05},
    ],
    "failsafe_us": [1500, 1500, 1000, 1500, 1000, 1000, 1000, 1000],
    "volume": 0.55,
    "carrier_hz": 0.0,  # 0 = baseband PPM square wave; set e.g. 1800 for AFSK-ish tone keying
}


def list_devices() -> None:
    pygame.init()
    pygame.joystick.init()
    n = pygame.joystick.get_count()
    print(f"Joysticks found: {n}")
    for i in range(n):
        j = pygame.joystick.Joystick(i)
        j.init()
        print(
            f"  [{i}] {j.get_name()}  axes={j.get_numaxes()}  "
            f"buttons={j.get_numbuttons()}  hats={j.get_numhats()}"
        )
    print("\nAudio output devices:")
    print(sd.query_devices())


def load_map(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(DEFAULT_MAP, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote default mapping: {path}")
    return DEFAULT_MAP


def apply_deadzone(v: float, dz: float) -> float:
    if abs(v) < dz:
        return 0.0
    sign = 1.0 if v > 0 else -1.0
    return sign * (abs(v) - dz) / (1.0 - dz)


def axis_to_us(value: float, invert: bool, deadzone: float) -> int:
    v = apply_deadzone(float(value), deadzone)
    if invert:
        v = -v
    v = max(-1.0, min(1.0, v))
    us = CHANNEL_CENTER_US + int(v * (CHANNEL_MAX_US - CHANNEL_CENTER_US))
    return max(CHANNEL_MIN_US, min(CHANNEL_MAX_US, us))


def read_channels(joys: list, cfg: dict, armed: bool) -> list[int]:
    if not armed:
        return list(cfg["failsafe_us"])
    out: list[int] = []
    for ch in cfg["channels"]:
        dev = ch["device"]
        axis = ch["axis"]
        if dev >= len(joys) or axis >= joys[dev].get_numaxes():
            out.append(CHANNEL_CENTER_US)
            continue
        raw = joys[dev].get_axis(axis)
        out.append(axis_to_us(raw, ch.get("invert", False), ch.get("deadzone", 0.05)))
    # Pad / trim to 8 channels
    while len(out) < 8:
        out.append(CHANNEL_CENTER_US)
    return out[:8]


def synthesize_ppm_frame(channels_us: list[int], sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Generate one PPM frame: low sync pulse between channels, high gaps = pulse width."""
    samples: list[np.ndarray] = []
    pulse = int(sample_rate * PPM_PULSE_MS / 1000.0)
    low = np.full(pulse, -1.0, dtype=np.float32)
    frame_samples = int(sample_rate * PPM_FRAME_MS / 1000.0)

    for us in channels_us:
        # Classic negative-going sync + channel high time
        high_ms = us / 1000.0
        high_n = max(1, int(sample_rate * high_ms / 1000.0) - pulse)
        samples.append(low)
        samples.append(np.full(high_n, 1.0, dtype=np.float32))

    frame = np.concatenate(samples) if samples else np.zeros(1, dtype=np.float32)
    # Trailing sync fill to fixed frame length
    if len(frame) < frame_samples:
        fill = frame_samples - len(frame)
        frame = np.concatenate([frame, np.full(fill, 1.0, dtype=np.float32)])
    else:
        frame = frame[:frame_samples]
    return frame


def modulate(frame: np.ndarray, carrier_hz: float, sample_rate: int, volume: float) -> np.ndarray:
    # Map bipolar PPM (-1/1) to 0..1 duty then optionally AM onto a carrier
    duty = (frame + 1.0) * 0.5
    if carrier_hz and carrier_hz > 0:
        t = np.arange(len(duty), dtype=np.float64) / sample_rate
        tone = np.sin(2 * np.pi * carrier_hz * t)
        audio = (duty * tone).astype(np.float32)
    else:
        audio = frame.astype(np.float32)
    return (audio * volume).astype(np.float32)


def monitor_loop(cfg: dict) -> None:
    pygame.init()
    pygame.joystick.init()
    joys = []
    for i in range(pygame.joystick.get_count()):
        j = pygame.joystick.Joystick(i)
        j.init()
        joys.append(j)
        print(f"Opened [{i}] {j.get_name()}")
    if not joys:
        raise SystemExit("No joysticks found. Plug in the X-56 stick/throttle and retry.")

    print("Monitor mode — move sticks. Ctrl+C to exit.")
    try:
        while True:
            pygame.event.pump()
            ch = read_channels(joys, cfg, armed=True)
            names = [c["name"] for c in cfg["channels"]]
            parts = [f"{n}:{us}" for n, us in zip(names, ch)]
            print("\r" + "  ".join(parts) + "   ", end="", flush=True)
            time.sleep(0.05)
    except KeyboardInterrupt:
        print("\nStopped.")


def play_loop(cfg: dict, device: int | None, dry_run: bool) -> None:
    pygame.init()
    pygame.joystick.init()
    joys = []
    for i in range(pygame.joystick.get_count()):
        j = pygame.joystick.Joystick(i)
        j.init()
        joys.append(j)
        print(f"Opened [{i}] {j.get_name()}")
    if not joys:
        raise SystemExit("No joysticks found.")

    volume = float(cfg.get("volume", 0.55))
    carrier = float(cfg.get("carrier_hz", 0.0))
    armed = False

    print("")
    print("Controls:")
    print("  SPACE  arm/disarm audio TX stream (disarmed = failsafe PPM)")
    print("  ESC    quit")
    print("  Tip: route Speakers/Headphones → Baofeng mic via APRS audio cable.")
    print("  Start DISARMED. Arm only when radios are set, VOX/PTT ready, area clear.")
    print("")

    frame_len = int(SAMPLE_RATE * PPM_FRAME_MS / 1000.0)

    def callback(outdata, frames, time_info, status):  # noqa: ARG001
        nonlocal armed
        pygame.event.pump()
        for event in pygame.event.get():
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_SPACE:
                    armed = not armed
                    print(f"\n[{'ARMED' if armed else 'DISARMED'}]")
                elif event.key == pygame.K_ESCAPE:
                    raise sd.CallbackStop()
        ch = read_channels(joys, cfg, armed=armed)
        frame = synthesize_ppm_frame(ch)
        audio = modulate(frame, carrier, SAMPLE_RATE, volume)
        # Stream may request more/less than one frame; tile/trim
        buf = np.resize(audio, frames)
        outdata[:] = buf.reshape(-1, 1)

    if dry_run:
        print("Dry-run: generating 2 seconds of PPM wav preview...")
        frames = []
        for _ in range(int(2.0 / (PPM_FRAME_MS / 1000.0))):
            pygame.event.pump()
            ch = read_channels(joys, cfg, armed=True)
            frames.append(modulate(synthesize_ppm_frame(ch), carrier, SAMPLE_RATE, volume))
        audio = np.concatenate(frames)
        out = Path(__file__).with_name("ppm_preview.wav")
        import wave

        pcm = np.clip(audio, -1, 1)
        with wave.open(str(out), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes((pcm * 32767).astype(np.int16).tobytes())
        print(f"Saved {out} ({len(audio)/SAMPLE_RATE:.1f}s)")
        return

    # Need a window for keyboard events
    pygame.display.set_mode((420, 120))
    pygame.display.set_caption("RC Audio TX — SPACE arm, ESC quit")

    with sd.OutputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        device=device,
        blocksize=frame_len,
        callback=callback,
    ):
        print("Streaming PPM audio... (SPACE to arm)")
        while True:
            pygame.event.pump()
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return
                if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                    return
                if event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE:
                    armed = not armed
                    print(f"[{'ARMED' if armed else 'DISARMED'}]")
            time.sleep(0.02)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="X-56 → PPM audio for Baofeng RC experiments")
    p.add_argument("--list", action="store_true", help="List joysticks and audio devices")
    p.add_argument("--monitor", action="store_true", help="Print channel microseconds")
    p.add_argument("--dry-run", action="store_true", help="Write ppm_preview.wav and exit")
    p.add_argument("--device", type=int, help="sounddevice output device index")
    p.add_argument("--config", type=Path, default=CONFIG_PATH)
    p.add_argument("--carrier", type=float, help="Override carrier Hz (0=baseband PPM)")
    p.add_argument("--volume", type=float, help="Override volume 0-1")
    args = p.parse_args(argv)

    if args.list:
        list_devices()
        return 0

    cfg = load_map(args.config)
    if args.carrier is not None:
        cfg["carrier_hz"] = args.carrier
    if args.volume is not None:
        cfg["volume"] = args.volume

    if args.monitor:
        monitor_loop(cfg)
        return 0

    play_loop(cfg, args.device, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
