#!/usr/bin/env python3
"""
Ground station: Saitek X-56 stick + throttle -> tone-frame audio -> Baofeng mic (APRS cable).

Pair with rc_rx_ardupilot.py on a Raspberry Pi in the aircraft.
"""

from __future__ import annotations

import argparse
import json
import sys
import wave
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

from controls import (
    channel_label,
    load_button_catalog,
    mode_switch_pressed,
    pressed_button_labels,
    read_channels,
)
from protocol import NUM_CHANNELS, SAMPLE_RATE, encode_frame, FRAME_MS
from rc_gui import ControlPanel

CONFIG_PATH = Path(__file__).with_name("mapping.json")

DEFAULT_MAP = {
    "channels": [
        {"name": "ch1", "apm": "roll", "type": "axis", "device": 0, "axis": 0, "deadzone": 0.05},
        {"name": "ch2", "apm": "pitch", "type": "axis", "device": 0, "axis": 1, "invert": True, "deadzone": 0.05},
        {"name": "ch3", "apm": "throttle", "type": "axis", "device": 1, "axis": 0, "invert": True, "deadzone": 0.02},
        {"name": "ch4", "apm": "yaw", "type": "axis", "device": 0, "axis": 2, "deadzone": 0.05},
        {
            "name": "ch5",
            "apm": "mode",
            "type": "mode3",
            "device": 1,
            "default_us": 1500,
            "positions": [
                {"button": 33, "us": 1000},
                {"button": 34, "us": 1500},
                {"button": 35, "us": 2000},
            ],
        },
    ]
    + [
        {
            "name": f"ch{i}",
            "apm": f"aux{i - 5}" if i > 5 else "aux",
            "type": "catalog",
            "rc_channel": i,
            "released_us": 1000,
            "pressed_us": 2000,
        }
        for i in range(6, NUM_CHANNELS + 1)
    ],
    "failsafe_us": [1500, 1500, 1000, 1500, 1500] + [1000] * (NUM_CHANNELS - 5),
    "volume": 0.75,
}


def load_map(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(DEFAULT_MAP, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote default mapping: {path}")
    return DEFAULT_MAP


def open_joysticks() -> list:
    pygame.init()
    pygame.joystick.init()
    joys = []
    for i in range(pygame.joystick.get_count()):
        j = pygame.joystick.Joystick(i)
        j.init()
        joys.append(j)
        print(f"  [{i}] {j.get_name()}  axes={j.get_numaxes()} buttons={j.get_numbuttons()}")
    return joys


def channel_names(cfg: dict) -> list[str]:
    return [channel_label(ch) for ch in cfg.get("channels", [])]


def list_devices() -> None:
    print("Joysticks:")
    open_joysticks()
    print("\nAudio outputs:")
    print(sd.query_devices())


def mode_switch_exclude(cfg: dict) -> list[tuple[int, int]]:
    sw = cfg.get("control_mode_switch", {})
    return [(int(sw.get("device", 0)), int(sw.get("button", 10)))]


def monitor(cfg: dict) -> None:
    joys = open_joysticks()
    if not joys:
        raise SystemExit("No joysticks found.")
    catalog = load_button_catalog()
    names = channel_names(cfg)
    gui = ControlPanel(names)
    armed = True
    link_mode = "regular"
    mode_btn_prev = False
    exclude = mode_switch_exclude(cfg)
    gui.set_state(armed=armed, channels_us=cfg["failsafe_us"], link_mode=link_mode, status="Monitor mode")
    try:
        while True:
            pygame.event.pump()
            if mode_switch_pressed(joys, cfg) and not mode_btn_prev:
                link_mode = "apm" if link_mode == "regular" else "regular"
                print(f"[{link_mode.upper()}]")
            mode_btn_prev = mode_switch_pressed(joys, cfg)
            ch = read_channels(joys, cfg, armed=armed, catalog=catalog, link_mode=link_mode)
            active = pressed_button_labels(joys, catalog, exclude=exclude)
            gui.set_state(armed=armed, channels_us=ch, link_mode=link_mode, active_buttons=active)
            quit_req, toggle_arm, toggle_mode = gui.poll()
            if toggle_mode:
                link_mode = "apm" if link_mode == "regular" else "regular"
                print(f"[{link_mode.upper()}]")
            if toggle_arm:
                armed = not armed
            if quit_req:
                break
    finally:
        gui.close()


def stream(cfg: dict, device: int | None, wav_out: Path | None, wav_frames: int) -> None:
    joys = open_joysticks()
    if not joys:
        raise SystemExit("No joysticks found.")

    catalog = load_button_catalog()
    volume = float(cfg.get("volume", 0.75))
    armed = False
    frame = encode_frame(cfg["failsafe_us"], volume)
    frame_idx = 0

    if wav_out:
        frames: list[np.ndarray] = []
        for _ in range(max(1, wav_frames)):
            pygame.event.pump()
            ch = read_channels(joys, cfg, armed=True, catalog=catalog)
            frames.append(encode_frame(ch, volume))
        audio = np.concatenate(frames)
        pcm = np.clip(audio, -1, 1)
        with wave.open(str(wav_out), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes((pcm * 32767).astype(np.int16).tobytes())
        print(f"Saved {wav_out} ({len(frames)} frames)")
        pygame.quit()
        return

    print("\nControls: SPACE=arm TX  M or Mode btn=Regular/APM  ESC=quit")
    print("Route PC headphone -> Baofeng APRS mic. Use VOX or manual PTT.\n")

    names = channel_names(cfg)
    gui = ControlPanel(names)
    link_mode = "regular"
    mode_btn_prev = False
    exclude = mode_switch_exclude(cfg)
    dev_label = "default"
    if device is not None:
        try:
            dev_label = str(sd.query_devices(device)["name"])
        except Exception:
            dev_label = f"device {device}"
    gui.set_state(armed=False, channels_us=cfg["failsafe_us"], link_mode=link_mode, audio_device=dev_label)

    block = min(512, int(SAMPLE_RATE * FRAME_MS / 1000.0))
    latest_ch = list(cfg["failsafe_us"])

    def callback(outdata, frames, _time, _status):  # noqa: ARG001
        nonlocal frame, frame_idx, latest_ch
        pos = 0
        while pos < frames:
            if frame_idx >= len(frame):
                frame = encode_frame(latest_ch, volume)
                frame_idx = 0
            take = min(len(frame) - frame_idx, frames - pos)
            outdata[pos : pos + take, 0] = frame[frame_idx : frame_idx + take]
            frame_idx += take
            pos += take

    with sd.OutputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        device=device,
        blocksize=block,
        callback=callback,
    ):
        while True:
            pygame.event.pump()
            if mode_switch_pressed(joys, cfg) and not mode_btn_prev:
                link_mode = "apm" if link_mode == "regular" else "regular"
                print(f"[LINK: {link_mode.upper()}]")
            mode_btn_prev = mode_switch_pressed(joys, cfg)
            latest_ch = read_channels(joys, cfg, armed=armed, catalog=catalog, link_mode=link_mode)
            active = pressed_button_labels(joys, catalog, exclude=exclude)
            gui.set_state(armed=armed, channels_us=latest_ch, link_mode=link_mode, active_buttons=active)
            quit_req, toggle_arm, toggle_mode = gui.poll()
            if toggle_mode:
                link_mode = "apm" if link_mode == "regular" else "regular"
                print(f"[LINK: {link_mode.upper()}]")
            if toggle_arm:
                armed = not armed
                print(f"[{'ARMED' if armed else 'DISARMED'}]")
                if not armed:
                    latest_ch = list(cfg["failsafe_us"])
            if quit_req:
                break

    gui.close()
    print("Stopped.")


def main() -> int:
    p = argparse.ArgumentParser(description="X-56 -> tone audio for Baofeng RC link")
    p.add_argument("--list", action="store_true")
    p.add_argument("--monitor", action="store_true", help="GUI monitor only (no audio)")
    p.add_argument("--device", type=int, help="sounddevice output index")
    p.add_argument("--config", type=Path, default=CONFIG_PATH)
    p.add_argument("--wav", type=Path, help="Write test WAV instead of streaming")
    p.add_argument("--wav-frames", type=int, default=3, help="Frames to record with --wav")
    args = p.parse_args()

    if args.list:
        list_devices()
        return 0

    cfg = load_map(args.config)
    if args.monitor:
        monitor(cfg)
        return 0
    stream(cfg, args.device, args.wav, args.wav_frames)
    return 0


if __name__ == "__main__":
    sys.exit(main())
