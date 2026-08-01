#!/usr/bin/env python3
"""Record from laptop mic and check if TX tone frames are feeding back."""

import sys
import wave

import numpy as np
import sounddevice as sd

from protocol import SAMPLE_RATE, SYNC_HZ, decode_stream, find_and_decode, goertzel_power


def main() -> int:
    print("Input devices:")
    default_in = sd.default.device[0]
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            mark = " <-- default" if i == default_in else ""
            print(f"  [{i}] {d['name']}{mark}")

    seconds = 3
    print(f"\nRecording {seconds}s from default mic while TX may be playing...")
    rec = sd.rec(int(seconds * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1, dtype="float32")
    sd.wait()
    samples = rec[:, 0]

    rms = float(np.sqrt(np.mean(samples**2)))
    peak = float(np.max(np.abs(samples)))
    print(f"Level: RMS={rms:.4f}  peak={peak:.4f}")

    win = int(SAMPLE_RATE * 0.06)
    sync_powers = [
        goertzel_power(samples[i : i + win], SYNC_HZ, SAMPLE_RATE)
        for i in range(0, len(samples) - win, win)
    ]
    noise = float(np.mean(samples**2)) + 1e-9
    sync_hits = sum(1 for p in sync_powers if p > noise * 40)
    print(f"2400 Hz sync hits: {sync_hits}/{len(sync_powers)} windows")

    frames = decode_stream(samples)
    if frames:
        print(f"DECODED {len(frames)} RC frame(s) from mic -> speakers are leaking into mic (acoustic feedback risk)")
        print("Last channels:", frames[-1].channels_us)
        verdict = "FEEDBACK"
    else:
        res, _ = find_and_decode(samples)
        if res and res.sync_ok:
            print("Found RC-like frame in mic - possible weak acoustic pickup")
            print("Channels:", res.channels_us, "conf=", round(res.confidence, 1))
            verdict = "POSSIBLE"
        else:
            print("No RC protocol frames in mic capture - no software feedback loop detected")
            verdict = "OK"

    out = "mic_capture.wav"
    pcm = np.clip(samples, -1, 1)
    with wave.open(out, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes((pcm * 32767).astype(np.int16).tobytes())
    print(f"Saved {out}")
    print(f"VERDICT: {verdict}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
