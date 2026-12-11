"""
Unit tests for pgm_craft.band_chart（樂團譜任務驗證過的演算法移植）。
"""

import json
import os
import tempfile

import numpy as np
import soundfile as sf

from pgm_craft import band_chart as bc
from pgm_craft.workflow.audio_nodes import InstrumentPresenceNode
from pgm_craft.workflow.nodes import Blackboard, NodeStatus


# --- tempo -----------------------------------------------------------------

def test_mean_interval_bpm_avoids_frame_quantization():
    # 165 BPM，拍點量化到 10 ms 幀：中位數會落在 0.36 或 0.37 秒（166.7 / 162.2 BPM）
    true = np.arange(0, 200) * (60.0 / 165.0)
    quantized = np.round(true, 2)
    median_bpm = 60.0 / float(np.median(np.diff(quantized)))
    assert abs(median_bpm - 165.0) > 1.0
    assert bc.mean_interval_bpm(quantized) == 165.0


def test_mean_interval_bpm_degenerate():
    assert bc.mean_interval_bpm([]) == 0.0
    assert bc.mean_interval_bpm([1.0]) == 0.0


def test_tempo_octave_candidates():
    assert bc.tempo_octave_candidates(98.5, 197.0) == {"low": 98.5, "high": 197.0, "ratio": 2.0}
    assert bc.tempo_octave_candidates(120.0, 126.0) is None


# --- activity ----------------------------------------------------------------

def test_stem_activity_relative_threshold():
    levels = [-60, -20, -21, -22, -70, -19, -20]
    act = bc.stem_activity(levels, rel_db=-18.0, abs_db=-45.0)
    assert act == [False, True, True, True, False, True, True]


def test_debounce_ignores_short_flips():
    act = [True, True, False, True, True, False, False, False]
    assert bc.debounce(act, hold=2) == [True, True, True, True, True, False, False, False]


def test_activity_events_and_section_summary():
    activity = {"drums": [False, True, True, True], "vocals": [False, False, True, True]}
    labels = {"drums": "Dr", "vocals": "Vo"}
    events = bc.activity_events(activity, labels)
    assert events == [{"bar": 1, "labels": ["Dr in"]}, {"bar": 2, "labels": ["Vo in"]}]
    mm = [{"measure": i + 1, "start_time": 2.0 * i, "end_time": 2.0 * (i + 1)} for i in range(4)]
    secs = [{"label": "In", "start_time": 0.0}, {"label": "A1", "start_time": 4.0}]
    summary = bc.section_instrument_summary(secs, mm, activity, labels)
    assert [s["label"] for s in summary] == ["In", "A1"]
    assert summary[0]["bar_start"] == 0 and summary[0]["bar_end"] == 1
    assert summary[1]["instruments"] == ["Dr", "Vo"]
    assert summary[0]["events"] == [{"bar": 1, "labels": ["Dr in"]}]


def test_assign_stem_sublabels_splits_other_stem():
    active = [True] * 12
    scores = {"Str": [0.5] * 6 + [0.0] * 6, "Org": [0.0] * 12}
    parts = bc.assign_stem_sublabels(scores, active, default="Kb")
    assert parts["Str"][:5] == [True] * 5
    assert parts["Kb"][-4:] == [True] * 4
    assert not any(parts["Org"])


# --- drums -------------------------------------------------------------------

def test_detect_drum_fills_tom_run_into_crash():
    downbeats = [0.0, 2.0, 4.0, 6.0]
    notes = [(t, bc.HIHAT) for t in np.arange(0, 6, 0.25)]
    notes = [(t, p) for t, p in notes if not (3.0 <= t < 4.0)]           # bar 1 後半沒有 hi-hat
    notes += [(3.0, bc.TOM), (3.25, bc.TOM), (3.5, bc.TOM), (3.75, bc.SNARE)]
    notes += [(4.01, bc.CYMBAL), (4.0, bc.KICK)]
    assert bc.detect_drum_fills(notes, downbeats) == [1]


def test_detect_drum_fills_requires_crash():
    downbeats = [0.0, 2.0, 4.0]
    notes = [(1.0, bc.TOM), (1.5, bc.TOM)]
    assert bc.detect_drum_fills(notes, downbeats) == []


# --- chords ------------------------------------------------------------------

def test_parse_chord_formats():
    assert bc.parse_chord("C:maj") == (0, False)
    assert bc.parse_chord("D#:min7") == (3, True)
    assert bc.parse_chord("Bbmaj7") == (10, False)
    assert bc.parse_chord("F#m7") == (6, True)
    assert bc.parse_chord("G/B") == (7, False)
    assert bc.parse_chord("N.C.") is None
    assert bc.parse_chord(None) is None


def test_arbitrate_chords_rules():
    primary = ["C", "A", "F", "G"]
    secondary = ["C", "Am", "Dm", "Em"]
    reference = [None, None, "Dm", None]
    out = bc.arbitrate_chords(primary, secondary, reference)
    assert out[0]["source"] == "primary"
    assert out[1] == {"root": 9, "minor": True, "source": "secondary_quality", "alt": None}
    assert out[2]["source"] == "secondary_voted" and out[2]["root"] == 2
    assert out[3]["root"] == 7 and out[3]["alt"] == {"root": 4, "minor": True}


def test_track_key_changes_finds_modulation_and_snaps_to_section():
    gb = ["Abm", "Db", "Gb", "Ebm"] * 6          # Gb 大調（主歌）
    eb = ["Ab", "Bb", "Gm", "Cm"] * 6            # Eb 大調（副歌）
    bars = gb + eb + gb
    ch = bc.track_key_changes(bars, section_starts=[0, 24, 48])
    assert [c["key"] for c in ch] == ["Gb", "Eb", "Gb"]
    assert [c["bar"] for c in ch] == [0, 24, 48]


def test_track_key_changes_single_key_song():
    bars = ["C", "G", "Am", "F"] * 16 + ["Dm", "G7", "C", "C"] * 4
    assert bc.track_key_changes(bars) == [{"bar": 0, "key": "C"}]


def test_degree_of():
    assert bc.degree_of("Ebm", "Gb") == "6m"
    assert bc.degree_of("Ab", "Eb") == "4"


def test_apply_band_overrides():
    mm = [{"measure": i + 1, "start_time": 2.0 * i} for i in range(10)]
    secs = [{"label": "In", "start_time": 0.0}, {"label": "A1", "start_time": 6.0}, {"label": "C1", "start_time": 12.0}]
    new, keys = bc.apply_band_overrides(secs, mm, {"sections": {"0": "In", "2": "A1", "4": "A2"}, "keys": [[5, "Eb"], [0, "Gb"]]})
    assert [(s["label"], s["start_time"]) for s in new] == [("In", 0.0), ("A1", 4.0), ("A2", 8.0), ("C1", 12.0)]
    assert all(s.get("source") == "manual" for s in new[:3])
    assert keys == [{"bar": 0, "key": "Gb", "source": "manual"}, {"bar": 5, "key": "Eb", "source": "manual"}]


# --- InstrumentPresenceNode stem-based path ---------------------------------

def _tone(sr, seconds, on_ranges, freq):
    t = np.arange(int(sr * seconds)) / sr
    y = np.zeros_like(t)
    for a, b in on_ranges:
        m = (t >= a) & (t < b)
        y[m] = 0.3 * np.sin(2 * np.pi * freq * t[m])
    return y


def test_instrument_presence_node_stem_based():
    sr = 11025
    with tempfile.TemporaryDirectory() as d:
        stems = {}
        # 8 小節 × 2 秒：鼓全程、人聲第 3 小節起、鋼琴只有前 4 小節
        for name, ranges, f in [("drums", [(0, 16)], 100), ("vocals", [(4, 16)], 440), ("piano", [(0, 8)], 262)]:
            path = os.path.join(d, f"{name}.wav")
            sf.write(path, _tone(sr, 16, ranges, f), sr)
            stems[name] = path
        bb = Blackboard()
        bb.set_val("output_dir", d)
        bb.set_val("stems", stems)
        bb.set_val("measure_map", [{"measure": i + 1, "start_time": 2.0 * i, "end_time": 2.0 * (i + 1)} for i in range(8)])
        bb.set_val("sections", [{"label": "In", "start_time": 0.0}, {"label": "A1", "start_time": 4.0}])
        status = InstrumentPresenceNode().run(bb)
        assert status == NodeStatus.SUCCESS
        matrix = bb["instrument_matrix"]
        assert all(r["stem_based"] for r in matrix)
        assert matrix[0]["drums_present"] and not matrix[0]["vocal_present"]
        assert matrix[3]["vocal_present"]
        labels = [lab for e in bb["instrument_events"] for lab in e["labels"]]
        assert "Vo in" in labels and "Pn out" in labels
        summary = bb["section_instrument_summary"]
        assert summary[0]["label"] == "In" and "Pn" in summary[0]["instruments"]
        with open(bb["instrument_presence_json"], encoding="utf-8") as f:
            assert json.load(f)["method"] == "stem_based"
