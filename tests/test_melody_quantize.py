"""
Tests for pgm_craft.melody_quantize, HybridPitchNode 真實量化，以及 CLAP 探測的方法標示。
"""

import json
import os
import tempfile

import mido
import numpy as np

from pgm_craft.melody_quantize import beat_times_from, quantize_contour, write_quantized_midi
from pgm_craft.workflow.audio_nodes import HybridPitchNode
from pgm_craft.workflow.nodes import Blackboard, NodeStatus


def _contour(segments, step=0.01, conf=0.9):
    """segments: [(t0, t1, hz or 0)]"""
    out = []
    for t0, t1, hz in segments:
        for t in np.arange(t0, t1, step):
            out.append({"time": round(float(t), 3), "freq_hz": hz, "confidence": conf if hz else 0.1})
    return out


def test_beat_times_from_shapes():
    assert beat_times_from(np.array([[0.0, 1], [0.5, 2]])) == [0.0, 0.5]
    assert beat_times_from([0.0, 0.5]) == [0.0, 0.5]
    assert beat_times_from(None) == []


def test_quantize_contour_two_notes_and_rest():
    beats = [0.0, 0.5, 1.0, 1.5]                     # 3 拍、每拍 4 格 = 12 格，每格 0.125 s
    contour = _contour([(0.0, 0.5, 440.0), (0.5, 0.75, 0.0), (0.75, 1.5, 523.25)])
    notes = quantize_contour(contour, beats)
    assert [n["midi"] for n in notes] == [69, 72]
    assert notes[0]["cell_start"] == 0 and notes[0]["cell_end"] == 4
    assert notes[1]["cell_start"] == 6 and notes[1]["cell_end"] == 12


def test_quantize_contour_low_confidence_is_silence():
    beats = [0.0, 0.5, 1.0]
    contour = [{"time": t, "freq_hz": 440.0, "confidence": 0.2} for t in np.arange(0, 1, 0.01)]
    assert quantize_contour(contour, beats) == []


def test_write_quantized_midi_grid_aligned():
    notes = [{"cell_start": 0, "cell_end": 4, "midi": 69}, {"cell_start": 6, "cell_end": 12, "midi": 72}]
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.mid")
        write_quantized_midi(notes, p, bpm=120.0)
        mid = mido.MidiFile(p)
        msgs = [m for m in mid.tracks[0] if m.type in ("note_on", "note_off")]
        assert [(m.type, m.note, m.time) for m in msgs] == [
            ("note_on", 69, 0), ("note_off", 69, 480), ("note_on", 72, 240), ("note_off", 72, 720)]


def test_hybrid_pitch_node_uses_contour_not_fixed_note():
    with tempfile.TemporaryDirectory() as d:
        cpath = os.path.join(d, "pitch_contour.json")
        with open(cpath, "w", encoding="utf-8") as f:
            json.dump({"pitch_contour": _contour([(0.0, 1.0, 261.63)])}, f)
        bb = Blackboard()
        bb.set_val("audio_path", os.path.join(d, "x.wav"))
        bb.set_val("output_dir", d)
        bb.set_val("beats", np.array([[0.0, 1], [0.5, 2], [1.0, 3]]))
        bb.set_val("pitch_contour_json", cpath)
        assert HybridPitchNode().run(bb) == NodeStatus.SUCCESS
        assert bb["vocal_lead_quantized_status"] == "OK"
        assert [n["midi"] for n in bb["vocal_lead_notes"]] == [60]
        notes = [m.note for m in mido.MidiFile(bb["vocal_lead_quantized_midi"]).tracks[0] if m.type == "note_on"]
        assert notes == [60]


def test_hybrid_pitch_node_without_contour_writes_no_fake_notes():
    with tempfile.TemporaryDirectory() as d:
        bb = Blackboard()
        bb.set_val("audio_path", os.path.join(d, "x.wav"))
        bb.set_val("output_dir", d)
        bb.set_val("beats", np.array([0.0, 0.5, 1.0]))
        assert HybridPitchNode().run(bb) == NodeStatus.SUCCESS
        assert bb["vocal_lead_quantized_status"] == "NO_PITCH_CONTOUR"
        assert not [m for m in mido.MidiFile(bb["vocal_lead_quantized_midi"]).tracks[0] if m.type == "note_on"]


def test_clap_probe_reports_heuristic_method_without_laion_clap(monkeypatch):
    from pgm_craft.separator import PeelCoreTrioStemSeparator
    eng = PeelCoreTrioStemSeparator.__new__(PeelCoreTrioStemSeparator)
    monkeypatch.setattr(PeelCoreTrioStemSeparator, "_laion_clap_similarity", lambda self, a, p: None)
    monkeypatch.setattr(PeelCoreTrioStemSeparator, "spectral_presence_heuristic", lambda self, a: 0.4)
    assert eng.probe_clap_semantic_similarity("x.wav") == 0.4
    assert eng.last_probe_method == "spectral_heuristic"


def test_record_degradation_dedupes_and_hybrid_reports():
    bb = Blackboard()
    bb.record_degradation("N", "r1", "f")
    bb.record_degradation("N", "r2", "f")
    bb.record_degradation("N", "r3", "g")
    assert [(d["reason"], d["fallback"]) for d in bb["node_degradations"]] == [("r1", "f"), ("r3", "g")]
    with tempfile.TemporaryDirectory() as d:
        bb2 = Blackboard()
        bb2.set_val("audio_path", os.path.join(d, "x.wav"))
        bb2.set_val("output_dir", d)
        bb2.set_val("beats", np.array([0.0, 0.5, 1.0]))
        HybridPitchNode().run(bb2)
        assert bb2["node_degradations"] == [
            {"node": "HybridPitchNode", "reason": "NO_PITCH_CONTOUR", "fallback": "empty_midi"}]


def test_cli_prints_degradations(capsys):
    from pgm_craft.cli import print_cli_diagnostics
    print_cli_diagnostics({"workflow_trace": [], "node_degradations": [
        {"node": "CREPEPitchNode", "reason": "CREPE unavailable", "fallback": "librosa_pyin"}]})
    out = capsys.readouterr().out
    assert "CREPEPitchNode" in out and "librosa_pyin" in out
