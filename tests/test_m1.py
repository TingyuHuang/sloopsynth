# SPDX-License-Identifier: GPL-3.0-only
"""M1: the engine sounds, at the right pitch and time, every factory sound and kit."""
import numpy as np
import pytest

from sloopsynth import presets, render
from sloopsynth.engine import Engine
from sloopsynth.notes import Clock, drum_pad, note_number


def f0(x, rate):
    x = x[:, 0] - x[:, 0].mean()
    n = 1 << int(np.log2(len(x)))
    s = np.abs(np.fft.rfft(x[:n] * np.hanning(n), 8 * n))
    k = np.argmax(s[40:]) + 40
    a, b, c = np.log(s[k - 1: k + 2])
    return (k + 0.5 * (a - c) / (a - 2 * b + c)) * rate / (8 * n)


def onset(x, rate, thr=0.01):
    a = np.abs(x).max(axis=1)
    return np.argmax(a > thr) / rate


def test_note_names():
    assert note_number("C4") == 60 and note_number("A4") == 69 and note_number("F#2") == 42 and note_number("Bb3") == 58
    assert drum_pad("kick") == 0 and drum_pad(36) == 0 and drum_pad("snare") == 2 and drum_pad(42) == 4


def test_clock():
    c = Clock(120, "4/4")
    assert c.at("1.1") == 0 and c.at("2.1") == 2.0 and c.at("1.3") == 1.0 and c.at("3.2.5") == 4.75
    assert c.length("1b") == 0.5 and c.length("2bar") == 4.0 and c.length("0.3s") == 0.3


@pytest.mark.parametrize("sound,note,hz", [("SUB BASS", "A2", 110.0), ("SUB BASS", "A3", 220.0), ("GRAND PNO", "A4", 440.0)])
def test_pitch(sound, note, hz):
    r = render({"tempo": 120, "length": "2s", "tracks": {"s": {"sound": sound, "notes": [["0s", note, "1.8s"]]}}})
    seg = r.audio[int(0.3 * r.rate): int(1.3 * r.rate)]
    assert abs(1200 * np.log2(f0(seg, r.rate) / hz)) < 5     # cents


@pytest.mark.parametrize("at", [0.25, 1.0, 2.3456])
def test_timing(at):
    r = render({"length": "4s", "tracks": {"d": {"sound": "ACOUSTIC", "notes": [[f"{at}s", "kick", "0.1s", 1.0]]}}})
    assert abs(onset(r.audio, r.rate) - at) < 0.002


def test_every_sound_makes_sound():
    silent = []
    for p in presets():
        what = ["kick"] if p.kind == "KIT" else ["C3"] if p.kind == "BASS" else ["C4", "C2"]   # (GM KIT: drums low)
        r = render({"length": "1.5s", "tracks": {"t": {"sound": p.name, "notes": [["0s", w, "0.8s"] for w in what]}}})
        if np.abs(r.audio).max() < 1e-3:
            silent.append(p.name)
    assert not silent, f"silent: {silent}"


def test_drum_pads_differ():
    outs = []
    for d in ["kick", "snare", "hat", "crash"]:
        r = render({"length": "1s", "tracks": {"d": {"sound": "ACOUSTIC", "notes": [["0s", d, "0.1s", 1.0]]}}})
        outs.append(r.audio[:, 0])
    for i in range(len(outs)):
        for j in range(i + 1, len(outs)):
            assert not np.allclose(outs[i], outs[j], atol=1e-3)


def test_errors_are_explained():
    with pytest.raises(ValueError, match="unknown sound"):
        render({"tracks": {"a": {"sound": "RHODEZ", "notes": []}}})
    with pytest.raises(ValueError, match="note 1"):
        render({"tracks": {"a": {"sound": "RHODES", "notes": [["1.1", "H9", "1b"]]}}})
