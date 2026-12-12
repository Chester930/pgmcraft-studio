"""
Unit tests for pgm_craft.band_chart_eval（mir_eval 包裝與樂團譜真值評估）。
"""

import importlib.util
import json
import os
import tempfile

import pytest

from pgm_craft import band_chart_eval as ev

# mir_eval 是選用套件（requirements-optional.txt），CI 未安裝時跳過依賴它的測試
needs_mir_eval = pytest.mark.skipif(
    importlib.util.find_spec("mir_eval") is None, reason="mir_eval 未安裝（選用套件）"
)


def test_to_harte():
    assert ev.to_harte("C") == "C:maj"
    assert ev.to_harte("Cm7") == "C:min7"
    assert ev.to_harte("Bbmaj7") == "Bb:maj7"
    assert ev.to_harte("F#m") == "F#:min"
    assert ev.to_harte("G7/B") == "G:7"
    assert ev.to_harte("D:min") == "D:min"
    assert ev.to_harte("N.C.") == "N"
    assert ev.to_harte(None) == "N"


@needs_mir_eval
def test_eval_sections_perfect_and_off():
    ref = [0.0, 10.0, 20.0, 30.0]
    assert ev.eval_sections(ref, ref, 40.0)["f@0.5s"] == 1.0
    off = ev.eval_sections(ref, [0.0, 12.0, 22.0, 32.0], 40.0)
    assert off["f@0.5s"] == 0.0 and off["f@3s"] == 1.0


@needs_mir_eval
def test_eval_chords_root_vs_majmin():
    ref = [{"start": 0, "end": 2, "chord": "C"}, {"start": 2, "end": 4, "chord": "Am"}]
    est = [{"start": 0, "end": 2, "chord": "C:maj"}, {"start": 2, "end": 4, "chord": "A"}]
    res = ev.eval_chords(ref, est)
    assert res["root"] == 1.0
    assert res["majmin"] == 0.5


def test_eval_key_changes():
    ref = [{"bar": 0, "key": "Gb"}, {"bar": 36, "key": "Eb"}, {"bar": 52, "key": "Gb"}]
    est = [{"bar": 0, "key": "Gb"}, {"bar": 37, "key": "Eb"}, {"bar": 80, "key": "D"}]
    res = ev.eval_key_changes(ref, est)
    assert res["start_key_correct"] and res["hits"] == 1 and res["recall"] == 0.5 and res["false_changes"] == 1


def test_eval_instrument_events():
    ref = [{"bar": 4, "labels": ["Vo in"]}, {"bar": 10, "labels": ["Dr out"]}]
    est = [{"bar": 5, "labels": ["Vo in"]}, {"bar": 20, "labels": ["Pn in"]}]
    res = ev.eval_instrument_events(ref, est)
    assert res == {"precision": 0.5, "recall": 0.5, "f": 0.5}


@needs_mir_eval
def test_evaluate_against_golden():
    gold = {"end_time": 20.0, "sections": [{"start": 0.0, "label": "In"}, {"start": 8.0, "label": "A1"}],
            "chords": [{"start": 0.0, "end": 20.0, "chord": "C"}],
            "key_changes": [{"bar": 0, "key": "C"}]}
    est = {"sections": [{"start": 0.0}, {"start": 8.2}], "chords": [{"start": 0.0, "end": 20.0, "chord": "C"}],
           "key_changes": [{"bar": 0, "key": "C"}]}
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "gold.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(gold, f)
        res = ev.evaluate_against_golden(p, est)
    assert res["sections"]["f@0.5s"] == 1.0
    assert res["chords"]["majmin"] == 1.0
    assert res["key_changes"]["start_key_correct"]


def test_key_change_node_detects_modulation():
    from pgm_craft.workflow.music_analysis_bt import KeyChangeNode
    from pgm_craft.workflow.nodes import Blackboard, NodeStatus
    gb = ["Abm", "Db", "Gb", "Ebm"] * 6
    eb = ["Ab", "Bb", "Gm", "Cm"] * 6
    bars = gb + eb
    mm = [{"measure": i + 1, "start_time": 2.0 * i, "end_time": 2.0 * (i + 1)} for i in range(len(bars))]
    chords = [{"start_time": 2.0 * i, "end_time": 2.0 * (i + 1), "chord": c} for i, c in enumerate(bars)]
    bb = Blackboard()
    bb.set_val("measure_map", mm)
    bb.set_val("chord_progression", chords)
    bb.set_val("sections", [{"measure": 1, "name": "A1"}, {"measure": 25, "name": "B1"}])
    assert KeyChangeNode().run(bb) == NodeStatus.SUCCESS
    ch = bb["key_changes"]
    assert [(c["key"], c["measure"]) for c in ch] == [("Gb", 1), ("Eb", 25)]


def test_key_change_node_empty_inputs():
    from pgm_craft.workflow.music_analysis_bt import KeyChangeNode
    from pgm_craft.workflow.nodes import Blackboard, NodeStatus
    bb = Blackboard()
    bb.set_val("measure_map", [])
    bb.set_val("chord_progression", [])
    assert KeyChangeNode().run(bb) == NodeStatus.SUCCESS
    assert bb["key_changes"] == []


def test_section_structure_handles_stereo_blackboard_audio():
    """實際流程的黑板 y 可能是 (2, N) 立體聲；音訊分群不得因此失敗退回固定比例。"""
    import numpy as np
    from pgm_craft.workflow.audio_nodes import SectionStructureNode
    from pgm_craft.workflow.nodes import Blackboard, NodeStatus
    sr, bar = 22050, 2.0
    rng = np.random.default_rng(0)
    parts = []
    for k in range(24):                        # A×8、B×8、A×8：兩種音色交替
        t = np.arange(int(sr * bar)) / sr
        f = 220.0 if (k // 8) % 2 == 0 else 660.0
        parts.append(0.3 * np.sin(2 * np.pi * f * t) + 0.01 * rng.standard_normal(len(t)))
    mono = np.concatenate(parts)
    bb = Blackboard()
    bb.set_val("y", np.stack([mono, mono]))
    bb.set_val("sr", sr)
    bb.set_val("measure_map", [{"measure": i + 1, "start_time": i * bar, "end_time": (i + 1) * bar} for i in range(24)])
    assert SectionStructureNode().run(bb) == NodeStatus.SUCCESS
    assert bb["sections"][0].get("source") == "laplacian"
    assert not bb.get("node_degradations")


def _write_csv(path, rows):
    import csv
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["小節", "時間", "段落", "級數", "調性", "樂器進出"])
        w.writeheader()
        w.writerows(rows)


def test_degree_to_chord():
    from pgm_craft.band_chart_eval import degree_to_chord
    assert degree_to_chord("1", 5) == "F"
    assert degree_to_chord("6m", 5) == "Dm"
    assert degree_to_chord("7b", 5) == "Eb"
    assert degree_to_chord("4#", 0) == "Gb"
    assert degree_to_chord("N", 0) == "N"
    assert degree_to_chord("6m?", 5) == "Dm"   # 結尾 ? 表示不確定，忽略


def test_golden_from_csv_transposes_back_to_recording_pitch():
    """樂團調 Eb、shift=-2（原曲 F）：級數 1 → 原曲 F；一小節兩和弦各佔半小節；轉調與事件為 0 起算小節。"""
    from pgm_craft.band_chart_eval import golden_from_csv
    rows = [
        {"小節": 1, "時間": 0.0, "段落": "In", "級數": "1", "調性": "Eb", "樂器進出": "Pn in"},
        {"小節": 2, "時間": 2.0, "段落": "", "級數": "1 4", "調性": "", "樂器進出": ""},
        {"小節": 3, "時間": 4.0, "段落": "A1", "級數": "6m", "調性": "", "樂器進出": "Vo in; Dr in"},
        {"小節": 4, "時間": 6.0, "段落": "", "級數": "1", "調性": "C", "樂器進出": ""},
    ]
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "g.csv")
        _write_csv(p, rows)
        g = golden_from_csv(p, shift=-2, end_time=8.0)
    assert [(c["start"], c["end"], c["chord"]) for c in g["chords"]] == [
        (0.0, 3.0, "F"), (3.0, 4.0, "Bb"), (4.0, 6.0, "Dm"), (6.0, 8.0, "D")]
    assert g["sections"] == [{"start": 0.0, "label": "In"}, {"start": 4.0, "label": "A1"}]
    assert g["key_changes"] == [{"bar": 0, "key": "F"}, {"bar": 3, "key": "D"}]
    assert g["instrument_events"] == [{"bar": 0, "labels": ["Pn in"]}, {"bar": 2, "labels": ["Vo in", "Dr in"]}]


def test_golden_from_csv_requires_first_key():
    import pytest
    from pgm_craft.band_chart_eval import golden_from_csv
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "g.csv")
        _write_csv(p, [{"小節": 1, "時間": 0.0, "段落": "", "級數": "1", "調性": "", "樂器進出": ""}])
        with pytest.raises(ValueError):
            golden_from_csv(p)


def test_eval_sections_bars_counts_one_bar_offset_as_hit():
    from pgm_craft.band_chart_eval import eval_sections_bars
    db = [3.12 * i for i in range(40)]
    ref = [0.0, db[7], db[15], db[23]]
    est = [0.0, db[7], db[16], db[30]]           # 一個完全相同、一個差 1 小節、一個錯
    out = eval_sections_bars(ref, est, db)
    assert out["ref_boundaries"] == 3 and out["est_boundaries"] == 3
    assert out["r@0bar"] == round(1 / 3, 4)
    assert out["r@1bar"] == round(2 / 3, 4)
