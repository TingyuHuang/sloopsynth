# SPDX-License-Identifier: GPL-3.0-only
"""Resampling and WAV files."""
from __future__ import annotations

import wave
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly


def resample(x: np.ndarray, src: float, dst: int) -> np.ndarray:
    if abs(src - dst) < 1e-6:
        return x
    r = Fraction(int(dst), int(round(src))).limit_denominator(1000)
    return resample_poly(x, r.numerator, r.denominator, axis=0).astype(np.float32)


def write_wav(path: str | Path, x: np.ndarray, rate: int, bits: int = 24) -> None:
    x = np.clip(np.asarray(x, dtype=np.float64), -1.0, 1.0)
    if bits == 16:
        data = (x * 32767.0).round().astype("<i2").tobytes()
    elif bits == 24:
        v = (x * 8388607.0).round().astype("<i4").reshape(-1)
        b = v.view(np.uint8).reshape(-1, 4)[:, :3]
        data = b.tobytes()
    else:
        raise ValueError("bits: 16 or 24")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(x.shape[1] if x.ndim == 2 else 1)
        w.setsampwidth(bits // 8)
        w.setframerate(int(rate))
        w.writeframes(data)


def peak_db(x: np.ndarray) -> float:
    p = float(np.max(np.abs(x))) if x.size else 0.0
    return 20 * np.log10(p) if p > 0 else float("-inf")
