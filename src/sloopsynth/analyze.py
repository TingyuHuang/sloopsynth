# SPDX-License-Identifier: GPL-3.0-only
"""Listening to a WAV, for an AI that cannot hear: loudness over time, peaks and clipping, tempo, key, where the
energy sits (lows, mids, highs), silence at the ends, stereo balance."""
from __future__ import annotations

import numpy as np

from .audio import loudness, read_wav, short_term, true_peak_db

_KEYS = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
# Krumhansl-Kessler key profiles
_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def _stft_mag(m: np.ndarray, rate: float, n: int = 4096, hop: int = 1024):
    if len(m) < n:
        m = np.pad(m, (0, n - len(m)))
    frames = np.lib.stride_tricks.sliding_window_view(m, n)[::hop]
    return np.abs(np.fft.rfft(frames * np.hanning(n), axis=1)), np.fft.rfftfreq(n, 1 / rate), hop


def tempo(m: np.ndarray, rate: float):
    """(bpm, confidence 0..1) from the onsets' periodicity, 60..200 BPM"""
    S, f, hop = _stft_mag(m, rate, 2048, 512)
    flux = np.maximum(0.0, np.diff(np.log1p(100 * S), axis=0)).sum(axis=1)
    flux = flux - flux.mean()
    if not np.any(flux):
        return None, 0.0
    ac = np.correlate(flux, flux, "full")[len(flux) - 1:]
    fps = rate / hop
    bpms = np.arange(60.0, 200.0, 0.5)
    lags = fps * 60.0 / bpms
    score = np.interp(lags, np.arange(len(ac)), ac)
    # a beat also shows at twice its lag: count both; lean gently toward 120
    score = score + 0.5 * np.interp(2 * lags, np.arange(len(ac)), ac)
    score = score * np.exp(-0.5 * (np.log2(bpms / 120.0) / 1.0) ** 2)
    i = int(np.argmax(score))
    conf = float(max(0.0, min(1.0, score[i] / (ac[0] + 1e-12))))
    return float(bpms[i]), round(conf, 2)


def key(m: np.ndarray, rate: float):
    """(key name like 'C' or 'Am', confidence) from the chroma against the key profiles"""
    S, f, _ = _stft_mag(m, rate, 16384, 4096)       # fine enough to tell semitones apart from 100 Hz up
    ok = (f > 100) & (f < 4200)
    pc = (np.round(12 * np.log2(f[ok] / 440.0)) + 9) % 12
    # each frame's chroma (magnitudes, so a loud bass does not outvote the rest), normalised, then summed
    C = np.stack([S[:, ok][:, pc == k].sum(axis=1) for k in range(12)], axis=1)
    C = C / (C.sum(axis=1, keepdims=True) + 1e-12)
    chroma = C[C.sum(axis=1) > 0].sum(axis=0)
    if chroma.sum() <= 0:
        return None, 0.0
    best = []
    for k in range(12):
        for prof, suf in ((_MAJ, ""), (_MIN, "m")):
            best.append((float(np.corrcoef(np.roll(prof, k), chroma)[0, 1]), _KEYS[k] + suf))
    best.sort(reverse=True)
    return best[0][1], round(best[0][0], 2)


def bands(m: np.ndarray, rate: float):
    """share of the energy in lows (< 250 Hz), mids (250 Hz – 4 kHz), highs (> 4 kHz)"""
    S, f, _ = _stft_mag(m, rate)
    e = (S ** 2).sum(axis=0)
    tot = e.sum() or 1.0
    return {"low": round(float(e[f < 250].sum() / tot), 3), "mid": round(float(e[(f >= 250) & (f < 4000)].sum() / tot), 3),
            "high": round(float(e[f >= 4000].sum() / tot), 3)}


def analyze(path) -> dict:
    x, rate = read_wav(path)
    st = x if x.shape[1] == 2 else np.repeat(x, 2, axis=1)
    m = st.mean(axis=1)
    a = np.abs(m) > 10 ** (-60 / 20)
    first = int(np.argmax(a)) if a.any() else len(m)
    last = len(m) - int(np.argmax(a[::-1])) if a.any() else 0
    bpm, bconf = tempo(m, rate)
    k, kconf = key(m, rate)
    rms = np.sqrt((st.astype(np.float64) ** 2).mean(axis=0))
    bal = float(20 * np.log10((rms[1] + 1e-12) / (rms[0] + 1e-12)))
    return {
        "wav": str(path), "seconds": round(len(x) / rate, 3), "rate": rate, "channels": x.shape[1],
        "lufs": round(float(loudness(st, rate)), 1), "true_peak_dbtp": round(float(true_peak_db(st, rate)), 2),
        "clipped_samples": int((np.abs(x) >= 0.999).sum()),
        "loudness_per_second": short_term(st, rate),
        "silence_start_seconds": round(first / rate, 3), "silence_end_seconds": round((len(m) - last) / rate, 3),
        "tempo_bpm": bpm, "tempo_confidence": bconf, "key": k, "key_confidence": kconf,
        "bands": bands(m, rate), "right_minus_left_db": round(bal, 1),
    }
