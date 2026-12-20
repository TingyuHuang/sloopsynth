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


def read_wav(path: str | Path):
    """a 16-, 24- or 32-bit PCM WAV → (float32 array (frames, channels), rate)"""
    with wave.open(str(path), "rb") as w:
        ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if width == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    elif width == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3)
        v = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        x = v.astype(np.float32) / 8388608.0
    elif width == 4:
        x = np.frombuffer(raw, "<i4").astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"{path}: {8 * width}-bit WAV is not supported")
    return x.reshape(-1, ch), rate


# ---------------------------------------------------------------- loudness (ITU-R BS.1770-4 / EBU R128)

def _k_weight(x: np.ndarray, rate: float) -> np.ndarray:
    """the K-weighting filter (a high shelf, then a high pass), at any sample rate (BS.1770-4 Annex 1)"""
    from scipy.signal import lfilter
    import math
    f0, G, Q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    K = math.tan(math.pi * f0 / rate)
    Vh = 10 ** (G / 20.0)
    Vb = Vh ** 0.4996667741545416
    a0 = 1.0 + K / Q + K * K
    b1 = [(Vh + Vb * K / Q + K * K) / a0, 2.0 * (K * K - Vh) / a0, (Vh - Vb * K / Q + K * K) / a0]
    a1 = [1.0, 2.0 * (K * K - 1.0) / a0, (1.0 - K / Q + K * K) / a0]
    f0, Q = 38.13547087602444, 0.5003270373238773
    K = math.tan(math.pi * f0 / rate)
    a0 = 1.0 + K / Q + K * K
    b2 = [1.0, -2.0, 1.0]
    a2 = [1.0, 2.0 * (K * K - 1.0) / a0, (1.0 - K / Q + K * K) / a0]
    return lfilter(b2, a2, lfilter(b1, a1, x, axis=0), axis=0)


def _block_power(y: np.ndarray, rate: float, win: float, hop: float) -> np.ndarray:
    n, h = int(round(win * rate)), int(round(hop * rate))
    if len(y) < n:
        return np.array([])
    p = (y.astype(np.float64) ** 2).sum(axis=1)          # channel weights 1.0 (L, R)
    c = np.concatenate([[0.0], np.cumsum(p)])
    starts = np.arange(0, len(y) - n + 1, h)
    return (c[starts + n] - c[starts]) / n


def _lufs(power):
    return -0.691 + 10.0 * np.log10(np.maximum(power, 1e-20))


def loudness(x: np.ndarray, rate: float) -> float:
    """integrated loudness in LUFS (gated); -inf for silence"""
    x = x if x.ndim == 2 else x[:, None]
    z = _block_power(_k_weight(x, rate), rate, 0.4, 0.1)
    if not z.size:
        return float("-inf")
    z = z[_lufs(z) > -70.0]
    if not z.size:
        return float("-inf")
    rel = _lufs(z.mean()) - 10.0
    z = z[_lufs(z) > rel]
    return float(_lufs(z.mean())) if z.size else float("-inf")


def short_term(x: np.ndarray, rate: float, hop: float = 1.0) -> list:
    """short-term loudness (3 s windows), one value per `hop` seconds, in LUFS (None where silent)"""
    x = x if x.ndim == 2 else x[:, None]
    y = _k_weight(x, rate)
    pad = np.zeros((int(1.5 * rate), y.shape[1]))
    z = _block_power(np.concatenate([pad, y, pad]), rate, 3.0, hop)
    return [None if v < -70 else round(float(v), 1) for v in _lufs(z)]


def true_peak_db(x: np.ndarray, rate: float) -> float:
    """the peak with 4x oversampling (inter-sample peaks), dBTP"""
    if not x.size:
        return float("-inf")
    y = resample_poly(x, 4, 1, axis=0) if rate < 96000 else x
    p = float(np.max(np.abs(y)))
    return 20 * np.log10(p) if p > 0 else float("-inf")


def limit(x: np.ndarray, rate: float, ceiling_db: float = -1.0, look_ms: float = 3.0, release_ms: float = 60.0):
    """a look-ahead true-peak limiter: the gain falls ahead of each peak (found with 4x oversampling, so the peaks
    between samples count too) and recovers over release_ms"""
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    c = 10 ** ((ceiling_db - 0.1) / 20.0)
    x2 = x if x.ndim == 2 else x[:, None]
    up = np.abs(resample_poly(x2, 4, 1, axis=0))[: 4 * len(x2)]
    a = np.max(up.reshape(len(x2), 4, -1), axis=(1, 2))
    g = np.minimum(1.0, c / np.maximum(a, 1e-12))
    if g.min() >= 1.0:
        return x
    la = max(1, int(look_ms * 1e-3 * rate))
    rel = max(la, int(release_ms * 1e-3 * rate))
    # each sample's gain: the lowest needed within rel ahead or behind, then smoothed over la (never above the need)
    gm = minimum_filter1d(g, size=2 * rel + 1, mode="nearest")
    gs = uniform_filter1d(gm, size=la, mode="nearest")
    gs = np.minimum(gs, minimum_filter1d(g, size=2 * la + 1, mode="nearest"))
    return (x * (gs[:, None] if x.ndim == 2 else gs)).astype(np.float32)


def normalize(x: np.ndarray, rate: float, lufs: float = -16.0, ceiling_db: float = -1.0):
    """gain to `lufs` integrated loudness, then the limiter keeps true peaks under `ceiling_db`.
    → (audio, gain in dB); a silent input comes back as it was"""
    now = loudness(x, rate)
    if not np.isfinite(now):
        return x, 0.0
    gain = lufs - now
    y = limit(x * 10 ** (gain / 20.0), rate, ceiling_db)
    for _ in range(3):              # the limiter lowers the loudness a little: push again
        extra = lufs - loudness(y, rate)
        if abs(extra) <= 0.1:
            break
        gain += extra
        y = limit(x * 10 ** (gain / 20.0), rate, ceiling_db)
    over = true_peak_db(y, rate) - ceiling_db       # (the smoothing can leave a hair over)
    if over > 0:
        y = y * np.float32(10 ** (-over / 20.0))
    return y.astype(np.float32), gain


def fade_out(x: np.ndarray, rate: float, seconds: float) -> np.ndarray:
    n = min(len(x), int(seconds * rate))
    if n <= 0:
        return x
    y = x.copy()
    ramp = np.cos(np.linspace(0, np.pi / 2, n)) ** 2
    y[-n:] *= ramp[:, None] if y.ndim == 2 else ramp
    return y
