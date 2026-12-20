# SPDX-License-Identifier: GPL-3.0-only
"""M3: loudness, stems, markers, video length, fit, audition, analyze, the MCP server."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from sloopsynth.analyze import analyze
from sloopsynth.audio import loudness, normalize, read_wav, true_peak_db, write_wav
from sloopsynth.export import export
from sloopsynth.score import plan
from sloopsynth.tools import audition_score, fit

EX = Path(__file__).parent.parent / "examples"
SONG = json.loads((EX / "sections.json").read_text())
SHORT = {"tempo": 120, "key": "G", "tracks": {"keys": {"sound": "RHODES"}, "bass": {"sound": "BASS GTR"},
                                             "drums": {"kit": "ACOUSTIC"}},
         "sections": [{"chords": "G C D7 G", "repeat": 2,
                       "parts": {"keys": {"style": "block", "rhythm": "x-x-x-x-"}, "bass": {"style": "root5", "rhythm": "x.x.x.x."},
                                 "drums": {"pattern": "kick: x...x... snare: ..x...x. hat: xxxxxxxx"}}}]}
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")


def test_loudness_reference():
    # BS.1770: a 997 Hz sine at 0 dBFS in one channel reads -3.01 LUFS
    for rate in (44100, 48000):
        t = np.arange(rate * 4) / rate
        s = np.sin(2 * np.pi * 997 * t)
        assert loudness(np.stack([s, 0 * s], 1), rate) == pytest.approx(-3.01, abs=0.05)


def test_normalize_hits_target_under_ceiling():
    rate = 48000
    rng = np.random.default_rng(1)
    x = (rng.standard_normal((rate * 5, 2)) * 0.05).astype(np.float32)
    x[rate:rate + 50] = 0.9                                   # a spike the limiter must catch
    y, gain = normalize(x, rate, -14.0, -1.0)
    assert loudness(y, rate) == pytest.approx(-14.0, abs=0.3)
    assert true_peak_db(y, rate) <= -0.9


def test_wav_round_trip(tmp_path):
    x = (np.sin(np.linspace(0, 100, 4800))[:, None] * [0.5, -0.25]).astype(np.float32)
    for bits in (16, 24):
        write_wav(tmp_path / "a.wav", x, 48000, bits)
        y, rate = read_wav(tmp_path / "a.wav")
        assert rate == 48000 and np.abs(y - x).max() < 2 ** -(bits - 2)


def test_export_mix_and_stems(tmp_path):
    info = export(SHORT, tmp_path / "song.wav", stems=True, midi=tmp_path / "song.mid")
    assert info["lufs"] == pytest.approx(-16.0, abs=0.5) and info["true_peak_dbtp"] <= -0.9
    mix, rate = read_wav(tmp_path / "song.wav")
    assert rate == 48000 and len(mix) == pytest.approx(info["seconds"] * 48000, abs=2)
    total = 0
    for name, s in info["stems"].items():
        y, _ = read_wav(s["wav"])
        assert len(y) == len(mix)
        total = total + y
    # the stems add up to the mix, except where the limiter worked
    assert np.sqrt(np.mean((total - mix) ** 2)) < 0.1 * np.sqrt(np.mean(mix ** 2))
    assert (tmp_path / "song.mid").exists()
    rec = json.loads((tmp_path / "song.render.json").read_text())
    assert rec["score"] == SHORT and rec["sloopsynth"]


def test_markers_and_fade(tmp_path):
    s = dict(SHORT, length="15s", markers=[{"at": "5.1s", "name": "logo", "accent": True},
                                          {"at": "9.9s", "name": "cut", "snap": "bar"}])
    p = plan(s)
    assert p.markers[0]["at"] == pytest.approx(5.0) and p.markers[1]["at"] == pytest.approx(10.0)
    assert p.markers[1]["bar"] == 6 and p.markers[1]["beat"] == 1
    hits = [n for n in p.notes if n.track == "drums" and n.at == pytest.approx(5.0) and n.key == 11]   # crash
    assert hits and p.fade == pytest.approx(1.5)
    info = export(s, tmp_path / "m.wav")
    x, rate = read_wav(tmp_path / "m.wav")
    assert info["seconds"] == pytest.approx(15.0, abs=0.01)
    assert np.abs(x[-100:]).max() < 0.01                     # faded to silence


def test_marker_accent_needs_a_kit():
    s = {"tempo": 100, "tracks": {"a": {"sound": "RHODES", "notes": [["1.1", "C4"]]}},
         "markers": [{"at": "1s", "accent": True}]}
    assert "kit" in plan(s).warnings[0]


@needs_ffmpeg
def test_video_length_and_mux(tmp_path):
    v = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x64:d=6.5", "-r", "10",
                    str(v)], check=True)
    from sloopsynth.video import duration
    d = duration(v)
    assert d == pytest.approx(6.5, abs=0.3)
    info = export(dict(SHORT, length={"video": str(v)}), tmp_path / "v.wav", mux=v)
    assert info["seconds"] == pytest.approx(d, abs=0.01)
    assert duration(info["video"]) == pytest.approx(d, abs=0.1)


def test_fit():
    r = fit(SHORT, 15.0)                       # 8 bars of 2 s = 16 s at 120
    assert r["bars"] == 8 and r["tempo_to_fit"] == pytest.approx(128.0)
    r = fit(SHORT, 60.0)
    assert r["bars_at_this_tempo"] == pytest.approx(30.0)


def test_audition(tmp_path):
    for sound, notes in (("RHODES", None), ("ACOUSTIC", None), ("WARM PAD", "Am7 Fmaj7"), ("SUB BASS", "C2 G2")):
        info = export(audition_score(sound, notes, {"amp.release": 300} if sound == "RHODES" else None),
                      tmp_path / "a.wav", lufs=-18)
        assert 2 < info["seconds"] < 20 and info["lufs"] == pytest.approx(-18, abs=0.6)


def test_analyze_hears_tempo_and_key(tmp_path):
    export(dict(SHORT, sections=[dict(SHORT["sections"][0], repeat=4)]), tmp_path / "a.wav")
    a = analyze(tmp_path / "a.wav")
    assert a["tempo_bpm"] == pytest.approx(120, abs=1.5)
    assert a["key"] == "G"
    assert a["lufs"] == pytest.approx(-16, abs=0.5) and a["clipped_samples"] == 0
    assert len(a["loudness_per_second"]) == pytest.approx(a["seconds"], abs=2)


def test_mcp_server_over_stdio(tmp_path):
    """a real MCP client starts `sloopsynth mcp`, lists the tools and renders a score"""
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "sloopsynth.cli", "mcp", "--out-dir",
                                                                     str(tmp_path)])
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                names = {t.name for t in (await s.list_tools()).tools}
                assert {"list_sounds", "describe", "validate_score", "render", "audition", "analyze",
                        "fit_to_video", "export_midi", "import_midi", "score_format"} <= names
                bad = await s.call_tool("validate_score", {"score": {"tracks": {"a": {"sound": "NOPE"}}}})
                assert "unknown sound" in bad.content[0].text
                res = await s.call_tool("render", {"score": SHORT, "out": "song", "stems": True})
                return json.loads(res.content[0].text)

    info = anyio.run(go)
    assert Path(info["wav"]).parent == tmp_path and info["lufs"] == pytest.approx(-16, abs=0.5)
    assert set(info["stems"]) == {"keys", "bass", "drums"}
