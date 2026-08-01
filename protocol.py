"""Shared tone-frame protocol for RC-over-voice-radio (Baofeng APRS audio path)."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

# Voice-band friendly rates (Baofeng FM ~300-3000 Hz usable)
SAMPLE_RATE = 8000
SYNC_HZ = 2400.0
SYNC_MS = 60
TONE_MS = 35
GAP_MS = 25
NUM_CHANNELS = 16

# Map PWM 1000-2000 µs → 1100-2100 Hz (1 Hz per µs above 1000)
FREQ_MIN = 1100.0
FREQ_MAX = 2100.0
PWM_MIN = 1000
PWM_MAX = 2000
PWM_CENTER = 1500

FRAME_MS = SYNC_MS + NUM_CHANNELS * TONE_MS + GAP_MS


def pwm_to_freq(us: int) -> float:
    us = max(PWM_MIN, min(PWM_MAX, int(us)))
    return FREQ_MIN + (us - PWM_MIN) * (FREQ_MAX - FREQ_MIN) / (PWM_MAX - PWM_MIN)


def freq_to_pwm(freq: float) -> int:
    freq = max(FREQ_MIN, min(FREQ_MAX, float(freq)))
    us = PWM_MIN + (freq - FREQ_MIN) * (PWM_MAX - PWM_MIN) / (FREQ_MAX - FREQ_MIN)
    return int(round(us))


def _tone(freq: float, ms: float, volume: float, sample_rate: int) -> np.ndarray:
    n = max(1, int(sample_rate * ms / 1000.0))
    t = np.arange(n, dtype=np.float64) / sample_rate
    # Hann fade reduces clicks on FM voice link
    win = np.hanning(n)
    return (volume * win * np.sin(2 * math.pi * freq * t)).astype(np.float32)


def _silence(ms: float, sample_rate: int) -> np.ndarray:
    n = max(1, int(sample_rate * ms / 1000.0))
    return np.zeros(n, dtype=np.float32)


def encode_frame(channels_us: list[int], volume: float = 0.75, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Encode PWM channels as: SYNC tone + N data tones + gap."""
    parts = [_tone(SYNC_HZ, SYNC_MS, volume, sample_rate)]
    for us in channels_us[:NUM_CHANNELS]:
        parts.append(_tone(pwm_to_freq(us), TONE_MS, volume, sample_rate))
    while len(parts) < 1 + NUM_CHANNELS:
        parts.append(_tone(pwm_to_freq(PWM_CENTER), TONE_MS, volume, sample_rate))
    parts.append(_silence(GAP_MS, sample_rate))
    return np.concatenate(parts)


def goertzel_power(samples: np.ndarray, freq: float, sample_rate: int) -> float:
    n = len(samples)
    if n < 8:
        return 0.0
    k = int(0.5 + (n * freq) / sample_rate)
    w = (2.0 * math.pi / n) * k
    cosine = math.cos(w)
    sine = math.sin(w)
    coeff = 2.0 * cosine
    s_prev = 0.0
    s_prev2 = 0.0
    for x in samples:
        s = x + coeff * s_prev - s_prev2
        s_prev2 = s_prev
        s_prev = s
    return s_prev2 * s_prev2 + s_prev * s_prev - coeff * s_prev * s_prev2


def _best_freq(samples: np.ndarray, sample_rate: int) -> tuple[float, float]:
    """Return (freq_hz, confidence) by scanning expected data band."""
    best_f = PWM_CENTER
    best_p = 0.0
    for f in range(int(FREQ_MIN), int(FREQ_MAX) + 1, 25):
        p = goertzel_power(samples, float(f), sample_rate)
        if p > best_p:
            best_p = p
            best_f = float(f)
    return best_f, best_p


@dataclass
class DecodeResult:
    channels_us: list[int]
    sync_ok: bool
    confidence: float


def decode_frame(samples: np.ndarray, sample_rate: int = SAMPLE_RATE) -> DecodeResult | None:
    """Decode one frame from a buffer aligned near frame start."""
    sync_n = int(sample_rate * SYNC_MS / 1000.0)
    tone_n = int(sample_rate * TONE_MS / 1000.0)
    need = sync_n + NUM_CHANNELS * tone_n
    if len(samples) < need:
        return None

    sync_pwr = goertzel_power(samples[:sync_n], SYNC_HZ, sample_rate)
    # Noise floor estimate from gap region if present
    noise = float(np.mean(samples**2)) + 1e-9
    sync_ok = sync_pwr > noise * 40.0

    channels: list[int] = []
    confidences: list[float] = []
    off = sync_n
    for _ in range(NUM_CHANNELS):
        chunk = samples[off : off + tone_n]
        freq, pwr = _best_freq(chunk, sample_rate)
        channels.append(freq_to_pwm(freq))
        confidences.append(pwr)
        off += tone_n

    conf = float(np.mean(confidences)) / (noise + 1e-9)
    if not sync_ok and conf < 20:
        return None
    return DecodeResult(channels_us=channels, sync_ok=sync_ok, confidence=conf)


def find_and_decode(buffer: np.ndarray, sample_rate: int = SAMPLE_RATE) -> tuple[DecodeResult | None, int]:
    """Search buffer for sync and decode; returns (result, end_sample_index)."""
    frame_n = int(sample_rate * FRAME_MS / 1000.0)
    sync_n = int(sample_rate * SYNC_MS / 1000.0)
    step = max(1, sync_n // 4)
    best: DecodeResult | None = None
    best_idx = 0
    best_score = 0.0

    for i in range(0, max(1, len(buffer) - frame_n), step):
        chunk = buffer[i : i + frame_n]
        res = decode_frame(chunk, sample_rate)
        if res and res.confidence > best_score:
            best = res
            best_idx = i + frame_n
            best_score = res.confidence
    return best, best_idx


def decode_stream(samples: np.ndarray, sample_rate: int = SAMPLE_RATE) -> list[DecodeResult]:
    """Decode consecutive aligned frames (fast path for clean WAV / loopback tests)."""
    frame_n = int(sample_rate * FRAME_MS / 1000.0)
    results: list[DecodeResult] = []
    off = 0
    slip = max(1, int(sample_rate * SYNC_MS / 1000.0) // 4)
    while off + frame_n <= len(samples):
        res = decode_frame(samples[off : off + frame_n], sample_rate)
        if res:
            results.append(res)
            off += frame_n
        else:
            off += slip
    return results
