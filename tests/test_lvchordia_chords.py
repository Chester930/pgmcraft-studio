"""lv-chordia 和弦接入與格點對齊依時間加權（2026-12-12）。"""
import os
import tempfile

import numpy as np

from pgm_craft.chord_lvchordia import harte_to_name, segments_to_progression
from pgm_craft.workflow.music_analysis_bt import GridConstrainedChordNode
from pgm_craft.workflow.nodes import Blackboard, NodeStatus


def test_harte_to_name():
    cases = {"F:maj": "F", "Bb:min": "Bbm", "G:7": "G7", "C:maj7": "Cmaj7", "D:min7": "Dm7",
             "A:sus4": "Asus4", "E:min/b3": "Em", "N": "N/A", "X": "N/A", "F#:dim": "F#dim",
             "C:maj6": "C6", "A:min9": "Am", "G:9": "G7", "Eb:hdim7": "Ebm7b5"}
    for k, v in cases.items():
        assert harte_to_name(k) == v, k


def test_segments_to_progression_format():
    segs = [{"start_time": 0.0, "end_time": 1.1, "chord": "N"},
            {"start_time": 1.1, "end_time": 5.4, "chord": "F:maj"}]
    prog = segments_to_progression(segs)
    assert prog[1] == {"start_time": 1.1, "end_time": 5.4, "chord": "F", "source": "lv-chordia",
                       "harte": "F:maj", "measure": 2}


def test_grid_smoothing_weights_by_duration_not_segment_count():
    """半小節 0–2 s：F 佔 1.8 s、兩段短 C 各 0.1 s。以段數投票會選 C，依時間應選 F。"""
    chords = [{"start_time": 0.0, "end_time": 0.1, "chord": "C"},
              {"start_time": 0.1, "end_time": 1.9, "chord": "F"},
              {"start_time": 1.9, "end_time": 2.0, "chord": "C"},
              {"start_time": 2.0, "end_time": 4.0, "chord": "F"}]
    bb = Blackboard()
    bb.set_val("chord_progression", chords)
    bb.set_val("measure_map", [{"measure": 1, "start_time": 0.0, "end_time": 4.0}])
    assert GridConstrainedChordNode().run(bb) == NodeStatus.SUCCESS
    out = bb["chord_progression"]
    assert len(out) == 1 and out[0]["chord"] == "F"


def test_node_degrades_when_heavy_models_disabled():
    from pgm_craft.workflow.music_analysis_bt import LvChordiaChordNode
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.wav")
        import soundfile as sf
        sf.write(p, np.zeros(22050, dtype=np.float32), 22050)
        bb = Blackboard()
        bb.set_val("audio_path", p)
        orig = [{"measure": 1, "start_time": 0.0, "end_time": 1.0, "chord": "C"}]
        bb.set_val("chord_progression", orig)
        assert LvChordiaChordNode().run(bb) == NodeStatus.SUCCESS
        assert bb["chord_progression"] == orig
        assert any(x.get("node") == "LvChordiaChordNode" for x in bb.get_val("node_degradations", []))


def _wav(path, segments, sr=8000):
    import soundfile as sf
    y = np.concatenate([amp * np.sin(2 * np.pi * 220 * np.arange(int(dur * sr)) / sr) for dur, amp in segments])
    sf.write(path, y.astype(np.float32), sr)
    return path


def test_silence_gate_uses_instrumental_not_bass_only_harmonic_track():
    """和聲軌（快速模式下約等於貝斯）前段靜音，但伴奏有在彈：和弦不可被清成 N/A。"""
    from pgm_craft.workflow.music_analysis_bt import HarmonicSilenceGateNode
    with tempfile.TemporaryDirectory() as d:
        harm = _wav(os.path.join(d, "harm.wav"), [(2.0, 0.0), (2.0, 0.2)])
        inst = _wav(os.path.join(d, "inst.wav"), [(2.0, 0.03), (2.0, 0.2)])   # 前段小聲但有聲音（約 -33 dB）
        bb = Blackboard()
        bb.set_val("harmonic_track_path", harm)
        bb.set_val("instrumental_path", inst)
        bb.set_val("chord_progression", [{"start_time": 0.0, "end_time": 2.0, "chord": "F"},
                                         {"start_time": 2.0, "end_time": 4.0, "chord": "Bb"}])
        assert HarmonicSilenceGateNode().run(bb) == NodeStatus.SUCCESS
        assert [c["chord"] for c in bb["chord_progression"]] == ["F", "Bb"]


def test_silence_gate_still_clears_true_silence():
    from pgm_craft.workflow.music_analysis_bt import HarmonicSilenceGateNode
    with tempfile.TemporaryDirectory() as d:
        inst = _wav(os.path.join(d, "inst.wav"), [(2.0, 0.0), (2.0, 0.2)])
        bb = Blackboard()
        bb.set_val("instrumental_path", inst)
        bb.set_val("harmonic_track_path", inst)
        bb.set_val("chord_progression", [{"start_time": 0.0, "end_time": 2.0, "chord": "F"},
                                         {"start_time": 2.0, "end_time": 4.0, "chord": "Bb"}])
        HarmonicSilenceGateNode().run(bb)
        assert [c["chord"] for c in bb["chord_progression"]] == ["N/A", "Bb"]
