"""Read RC channel values from axes, buttons, hats, and X-56 button catalog."""

from __future__ import annotations

import json
from pathlib import Path

from protocol import NUM_CHANNELS, PWM_CENTER, PWM_MAX, PWM_MIN

BUTTONS_PATH = Path(__file__).with_name("x56_buttons.json")


def apply_deadzone(v: float, dz: float) -> float:
    if abs(v) < dz:
        return 0.0
    sign = 1.0 if v > 0 else -1.0
    return sign * (abs(v) - dz) / (1.0 - dz)


def axis_to_us(value: float, invert: bool = False, deadzone: float = 0.05) -> int:
    v = apply_deadzone(float(value), deadzone)
    if invert:
        v = -v
    v = max(-1.0, min(1.0, v))
    return int(1500 + v * 500)


def load_button_catalog(path: Path = BUTTONS_PATH) -> list[dict]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("buttons", [])


def catalog_for_channel(catalog: list[dict], rc_channel: int) -> list[dict]:
    return [b for b in catalog if int(b.get("rc_channel", 0)) == rc_channel]


def _joy_ok(joys: list, device: int) -> bool:
    return 0 <= device < len(joys)


def _button_pressed(joys: list, device: int, button: int) -> bool:
    if not _joy_ok(joys, device):
        return False
    joy = joys[device]
    if button < 0 or button >= joy.get_numbuttons():
        return False
    return bool(joy.get_button(button))


def _read_axis(joys: list, ch: dict) -> int:
    device = int(ch["device"])
    axis = int(ch["axis"])
    if not _joy_ok(joys, device) or axis >= joys[device].get_numaxes():
        return PWM_CENTER
    return axis_to_us(
        joys[device].get_axis(axis),
        ch.get("invert", False),
        ch.get("deadzone", 0.05),
    )


def _read_button(joys: list, ch: dict) -> int:
    pressed = _button_pressed(joys, int(ch["device"]), int(ch["button"]))
    if pressed:
        return int(ch.get("pressed_us", PWM_MAX))
    return int(ch.get("released_us", PWM_MIN))


def _read_hat(joys: list, ch: dict) -> int:
    device = int(ch["device"])
    hat_idx = int(ch.get("hat", 0))
    direction = ch.get("direction", "up")
    dir_map = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}
    want = dir_map.get(direction, (0, 1))
    if not _joy_ok(joys, device) or hat_idx >= joys[device].get_numhats():
        return int(ch.get("released_us", PWM_MIN))
    val = joys[device].get_hat(hat_idx)
    if val == want:
        return int(ch.get("pressed_us", PWM_MAX))
    return int(ch.get("released_us", PWM_MIN))


def _read_mode3(joys: list, ch: dict) -> int:
    device = int(ch["device"])
    default_us = int(ch.get("default_us", PWM_CENTER))
    for pos in ch.get("positions", []):
        btn = int(pos["button"])
        if _button_pressed(joys, device, btn):
            return int(pos["us"])
    return default_us


def _read_axis3(joys: list, ch: dict) -> int:
    device = int(ch["device"])
    axis = int(ch["axis"])
    values = [int(v) for v in ch.get("values_us", [PWM_MIN, PWM_CENTER, PWM_MAX])]
    if not _joy_ok(joys, device) or axis >= joys[device].get_numaxes():
        return values[1] if len(values) > 1 else PWM_CENTER
    v = joys[device].get_axis(axis)
    if v < -0.33:
        return values[0]
    if v > 0.33:
        return values[2]
    return values[1]


def _read_button_group(joys: list, ch: dict) -> int:
    pressed_us = int(ch.get("pressed_us", PWM_MAX))
    released_us = int(ch.get("released_us", PWM_MIN))
    for btn in ch.get("buttons", []):
        if _button_pressed(joys, int(btn["device"]), int(btn["button"])):
            return pressed_us
    return released_us


def _read_catalog(joys: list, ch: dict, catalog: list[dict]) -> int:
    rc_ch = int(ch.get("rc_channel", 0))
    pressed_us = int(ch.get("pressed_us", PWM_MAX))
    released_us = int(ch.get("released_us", PWM_MIN))
    for btn in catalog_for_channel(catalog, rc_ch):
        if _button_pressed(joys, int(btn["device"]), int(btn["button"])):
            return pressed_us
    return released_us


def read_channel(joys: list, ch: dict, catalog: list[dict]) -> int:
    kind = ch.get("type", "axis")
    if kind == "axis":
        return _read_axis(joys, ch)
    if kind == "button":
        return _read_button(joys, ch)
    if kind == "hat":
        return _read_hat(joys, ch)
    if kind == "mode3":
        return _read_mode3(joys, ch)
    if kind == "axis3":
        return _read_axis3(joys, ch)
    if kind == "button_group":
        return _read_button_group(joys, ch)
    if kind == "catalog":
        return _read_catalog(joys, ch, catalog)
    return PWM_CENTER


def read_channels(joys: list, cfg: dict, armed: bool, catalog: list[dict] | None = None) -> list[int]:
    if catalog is None:
        catalog = load_button_catalog()
    failsafe = cfg.get("failsafe_us", [PWM_CENTER] * NUM_CHANNELS)
    channels = cfg.get("channels", [])
    if not armed:
        out = list(failsafe[:NUM_CHANNELS])
        while len(out) < NUM_CHANNELS:
            out.append(PWM_CENTER)
        return out[:NUM_CHANNELS]

    out: list[int] = []
    for i, ch in enumerate(channels[:NUM_CHANNELS]):
        ch_num = i + 1
        merged = dict(ch)
        if merged.get("type") == "catalog" and "rc_channel" not in merged:
            merged["rc_channel"] = ch_num
        out.append(read_channel(joys, merged, catalog))
    while len(out) < NUM_CHANNELS:
        out.append(PWM_CENTER)
    return out[:NUM_CHANNELS]


def channel_label(ch: dict) -> str:
    apm = ch.get("apm", "")
    name = ch.get("name", "ch")
    if apm:
        return f"{name} {apm}"
    return name


def pressed_button_labels(joys: list, catalog: list[dict] | None = None) -> list[str]:
    """Return labels of all currently pressed catalog buttons."""
    if catalog is None:
        catalog = load_button_catalog()
    active: list[str] = []
    for btn in catalog:
        if _button_pressed(joys, int(btn["device"]), int(btn["button"])):
            active.append(str(btn.get("label", "?")))
    return active
