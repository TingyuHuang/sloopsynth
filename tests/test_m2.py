# SPDX-License-Identifier: GPL-3.0-only
"""M2: chords, rhythm grids, drum patterns, sections, named parameters, automation, MIDI."""
import json
from pathlib import Path

import numpy as np
import pytest

from sloopsynth.chords import chord_timeline, parse_chord, voice
from sloopsynth.engine import engine_index, find_preset, presets
from sloopsynth.midi import _gm_sound, read_midi, write_midi
from sloopsynth.params import find_param, params_for
from sloopsynth.render import render
from sloopsynth.score import grid_hits, level_of, parse_pattern, plan

EX = Path(__file__).parent.parent / "examples"


def test_chords():
    assert parse_chord("Am7").pitch_classes() == [9, 0, 4, 7]
    assert parse_chord("F/A").bass == 9
    assert parse_chord("Bbmaj7").pitch_classes() == [10, 2, 5, 9]
    assert parse_chord("57", "C").pitch_classes() == [7, 11, 2, 5]          # the 5 chord with a 7th: G7
    assert parse_chord("5⁷", "C").name == "5⁷"
    assert parse_chord("6m", "C").pitch_classes() == [9, 0, 4]
    assert parse_chord("b7", "C").root == 10
    assert parse_chord("4", "Am").root == 2                                 # minor key: the 4 of A minor is D
    with pytest.raises(ValueError, match="needs a"):
        parse_chord("6m")
    with pytest.raises(ValueError, match="unknown kind"):
        parse_chord("Cblah")


def test_voicing_stays_close():
    prev = None
    for name in "C G7 Am F C Am F G7".split():
        v = voice(parse_chord(name), 67, prev=prev)
        assert 55 <= min(v) and max(v) <= 79
        if prev:
            assert abs(sum(v) / len(v) - sum(prev) / len(prev)) <= 5
        prev = v


def test_chord_timeline():
    tl = chord_timeline("C G7 | Am [F G]", "C", 4, 8)
    assert [(a, ln, c.name) for a, ln, c in tl[:5]] == [(0, 4, "C"), (4, 4, "G7"), (8, 4, "Am"), (12, 2, "F"),
                                                         (14, 2, "G")]
    assert tl[5][0] == 16 and tl[5][2].name == "C"                         # the line repeats
    tl = chord_timeline("C . F %", None, 4, 4)
    assert [(a, ln, c.name) for a, ln, c in tl] == [(0, 8, "C"), (8, 4, "F"), (12, 4, "F")]


def test_grids():
    assert grid_hits("x..x-.X.", 1, 4) == [(0, 0.5, 0.8), (1.5, 1.0, 0.8), (3.0, 0.5, 1.0)]
    assert grid_hits("1 . 3 .", 2, 4) == [(0, 1, 0.8), (2, 1, 0.8), (4, 1, 0.8), (6, 1, 0.8)]
    assert [h[0] for h in grid_hits("x...|..x.", 3, 4)] == [0, 6, 8]
    assert grid_hits("xx", 1, 4, swing=0.2)[1][0] == pytest.approx(2.4)
    assert parse_pattern("kick: x... snare: ..x. open hat: x...") == [("kick", "x..."), ("snare", "..x."),
                                                                         ("open hat", "x...")]


def test_levels():
    assert level_of(0.7) == 0.7
    assert level_of("-6dB") == pytest.approx(0.501, abs=1e-3)
    assert level_of(-6) == pytest.approx(0.501, abs=1e-3)
    with pytest.raises(ValueError):
        level_of(5)


SONG = {
    "tempo": 120, "key": "C",
    "tracks": {"keys": {"sound": "RHODES"}, "bass": {"sound": "BASS GTR"}, "drums": {"kit": "ACOUSTIC"}},
    "sections": [
        {"name": "A", "chords": "1 5 6m 4", "repeat": 2,
         "parts": {"keys": {"style": "block"}, "bass": {"style": "root", "rhythm": "x.x.x.x."},
                   "drums": {"pattern": {"kick": "x...x...", "snare": "..x...x."}}}},
        {"name": "B", "bars": 2, "chords": "F G",
         "parts": {"keys": {"style": "arp", "rhythm": "xxxxxxxx"},
                   "drums": {"pattern": "kick: x..............."}}},
        {"use": "A"},
    ],
}


def test_sections():
    p = plan(SONG)
    assert [(n, b) for n, _, b in p.sections] == [("A", 1), ("A", 5), ("B", 9), ("A", 11)]
    assert p.sections[2][1] == pytest.approx(8 * 2.0)                     # 8 bars of 2 s
    keys = [n for n in p.notes if n.track == "keys"]
    assert len(keys) == 3 * 4 * 3 + 16                                       # 12 block chords, 16 arp steps
    bass = [n for n in p.notes if n.track == "bass"]
    assert len(bass) == 4 * 4 * 3 and bass[0].key == 36 and bass[4].key == 43     # C2, then G2
    kick = [n for n in p.notes if n.track == "drums" and n.key == 0]
    assert len(kick) == 2 * 4 * 3 + 2
    assert p.length == pytest.approx(14 * 2.0 + 2.0)


def test_errors_name_the_place():
    bad = json.loads(json.dumps(SONG))
    bad["sections"][0]["parts"]["keys"]["style"] = "blocks"
    with pytest.raises(ValueError, match="section 'A', part 'keys': unknown style"):
        plan(bad)
    bad = json.loads(json.dumps(SONG))
    bad["sections"][0]["parts"]["piano"] = {"style": "block"}
    with pytest.raises(ValueError, match="no track 'piano'"):
        plan(bad)
    bad = json.loads(json.dumps(SONG))
    bad["tracks"]["keys"]["amp.release"] = 99999
    with pytest.raises(ValueError, match=r"out of range \(1 .. 10000 ms\)"):
        plan(bad)


def test_params_every_engine():
    for e in {engine_index(p.engine) for p in presets()}:
        ps = params_for(e)
        assert "amp.attack" in ps and "lfo.rate" in ps
        for q in ps.values():
            for v in (q.lo, q.default, q.hi):
                if q.kind == "time" and v == 0 and q.name == "voice.glide":
                    continue
                assert q.raw(q.value(v)) == v, (q.name, v)


def test_param_units():
    ps = params_for(engine_index("ANALOG"))
    assert ps["filter.cutoff"].raw(800) == ps["filter.cutoff"].raw("0.8kHz")
    assert ps["amp.attack"].raw("1.2s") == ps["amp.attack"].raw(1200)
    assert ps["voice.mode"].raw("Mono") == 1
    with pytest.raises(ValueError, match="not a choice"):
        ps["voice.mode"].raw("duo")


def _centroid(x, rate):
    X = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    f = np.fft.rfftfreq(len(x), 1 / rate)
    return float((X * f).sum() / X.sum())


def test_cutoff_changes_the_sound():
    def bright(cut):
        r = render({"tempo": 120, "tracks": {"a": {"sound": "SAW BASS", "filter.cutoff": cut,
                                                   "notes": [["1.1", "C3", "2b"]]}}})
        return _centroid(r.audio[2000:40000, 0], r.rate)
    assert bright(200) < 0.6 * bright(5000)


def test_automation():
    s = {"tempo": 120, "tracks": {"pad": {"sound": "WARM PAD", "notes": [["1.1", ["C4", "E4", "G4"], "4bar"]]}},
         "automation": [{"path": "track.pad.filter.cutoff", "from": "1.1", "to": "4.1", "values": [200, 6000]}]}
    p = plan(s)
    ch = [c for c in p.changes if c.name == "filter.cutoff"]
    assert len(ch) > 50 and ch[0].value < ch[-1].value
    r = render(p)
    a, R = r.audio[:, 0], r.rate
    assert _centroid(a[int(0.5 * R):int(1.0 * R)], R) < _centroid(a[int(5.0 * R):int(5.5 * R)], R)


def test_overlapping_notes_keep_sounding():
    r = render({"tempo": 120, "tracks": {"a": {"sound": "SINE PAD", "notes": [["0s", "C4", "2s"], ["0.5s", "C4", "0.5s"]]}}})
    a, R = r.audio[:, 0], r.rate
    assert np.abs(a[int(1.4 * R):int(1.6 * R)]).max() > 0.01


def test_midi_round_trip(tmp_path):
    p = plan(SONG)
    write_midi(p, tmp_path / "a.mid")
    back = read_midi(tmp_path / "a.mid")
    assert {n: t["sound"] for n, t in back["tracks"].items()} == {"keys": "RHODES", "bass": "BASS GTR",
                                                                   "drums": "ACOUSTIC"}
    q = plan(back)
    a = sorted((n.track, n.key, round(n.at, 2), round(n.length, 2)) for n in p.notes)
    b = sorted((n.track, n.key, round(n.at, 2), round(n.length, 2)) for n in q.notes)
    assert a == b


def test_midi_mapping(tmp_path):
    write_midi(plan(SONG), tmp_path / "a.mid")
    back = read_midi(tmp_path / "a.mid", "t1=piano:GRAND PNO,t2=skip")
    assert set(back["tracks"]) == {"piano", "drums"} and back["tracks"]["piano"]["sound"] == "GRAND PNO"
    with pytest.raises(ValueError, match="unknown sound"):
        read_midi(tmp_path / "a.mid", "t1=piano:GRAND PIANO")


def test_gm_programs_have_sounds():
    for prog in range(128):
        find_preset(_gm_sound(prog))


@pytest.mark.parametrize("name", ["hello.json", "sections.json"])
def test_examples_render(name):
    r = render(json.loads((EX / name).read_text()))
    peak = 20 * np.log10(np.abs(r.audio).max())
    assert -20 < peak < -1
