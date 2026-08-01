#!/usr/bin/env python3
"""Press X-56 buttons to discover indices; shows labels from x56_buttons.json when known."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pygame

BUTTONS_PATH = Path(__file__).with_name("x56_buttons.json")


def load_labels() -> dict[tuple[int, int], str]:
    if not BUTTONS_PATH.exists():
        return {}
    data = json.loads(BUTTONS_PATH.read_text(encoding="utf-8"))
    out: dict[tuple[int, int], str] = {}
    for b in data.get("buttons", []):
        out[(int(b["device"]), int(b["button"]))] = str(b.get("label", "?"))
    return out


def main() -> int:
    pygame.init()
    pygame.joystick.init()
    n = pygame.joystick.get_count()
    if n == 0:
        print("No joysticks found.")
        return 1

    labels = load_labels()
    joys = []
    for i in range(n):
        j = pygame.joystick.Joystick(i)
        j.init()
        joys.append(j)
        print(f"[{i}] {j.get_name()}")
        print(f"    axes={j.get_numaxes()} buttons={j.get_numbuttons()} hats={j.get_numhats()}")

    print(f"\nCatalog: {len(labels)} labeled buttons in x56_buttons.json")
    print("Press controls. Ctrl+C to quit.\n")
    seen: set[str] = set()

    try:
        while True:
            pygame.event.pump()
            for di, j in enumerate(joys):
                for b in range(j.get_numbuttons()):
                    if j.get_button(b):
                        key = f"d{di}b{b}"
                        if key not in seen:
                            seen.add(key)
                            lbl = labels.get((di, b), "unlabeled")
                            rc = next(
                                (
                                    x.get("rc_channel")
                                    for x in json.loads(BUTTONS_PATH.read_text()).get("buttons", [])
                                    if x["device"] == di and x["button"] == b
                                ),
                                None,
                            )
                            extra = f" -> ch{rc}" if rc else ""
                            print(f"  device {di} button {b:2d}  {lbl}{extra}")
                for h in range(j.get_numhats()):
                    hv = j.get_hat(h)
                    if hv != (0, 0):
                        key = f"d{di}h{h}{hv}"
                        if key not in seen:
                            seen.add(key)
                            print(f"  device {di} hat {h} -> {hv}")
            pygame.time.wait(20)
    except KeyboardInterrupt:
        print("\nDone.")
    finally:
        pygame.quit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
