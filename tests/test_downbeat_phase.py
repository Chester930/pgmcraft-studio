"""以外部小節第一拍（Beat This）重新標拍號：保留拍子時間，只改哪一拍是第 1 拍（2026-12-12）。"""
import os
import tempfile

import numpy as np

from pgm_craft.downbeat_phase import relabel_beats
from pgm_craft.workflow.nodes import Blackboard, NodeStatus


def _beats(n, ioi=0.5, t0=0.0):
    return t0 + ioi * np.arange(n)


def test_relabel_shifts_phase_to_external_downbeats():
    t = _beats(16)
    wrong = np.array([((i + 1) % 4) + 1 for i in range(16)])      # 相位錯一拍
    downbeats = t[1::4] + 0.02                                      # 真正第 1 拍在 index 1, 5, 9, 13
    labels, rep = relabel_beats(t, wrong, downbeats)
    assert [int(x) for x in labels[:6]] == [4, 1, 2, 3, 4, 1]
    assert rep["matched_downbeats"] == 4 and rep["meter"] == 4
    assert rep["changed_labels"] > 0


def test_relabel_handles_phase_jump_between_sections():
    t = _beats(24)
    db = np.concatenate([t[0:12:4], t[14:24:4]])                   # 第 8 拍起是一個 6 拍小節（相位跳動）
    labels, _ = relabel_beats(t, np.ones(24, dtype=int), db)
    assert [int(x) for x in labels[8:15]] == [1, 2, 3, 4, 5, 6, 1]
    assert int(labels[14]) == 1 and int(labels[18]) == 1 and int(labels[0]) == 1


def test_relabel_counts_backwards_before_first_downbeat():
    t = _beats(10)
    labels, _ = relabel_beats(t, np.ones(10, dtype=int), t[3::4])
    assert [int(x) for x in labels[:4]] == [2, 3, 4, 1]


def test_no_external_downbeats_keeps_labels():
    t = _beats(8)
    orig = np.array([1, 2, 3, 4, 1, 2, 3, 4])
    labels, rep = relabel_beats(t, orig, np.array([]))
    assert np.array_equal(labels, orig) and rep["status"] == "NOOP"


def test_node_degrades_when_heavy_models_disabled():
    from pgm_craft.workflow.music_analysis_bt import BeatThisDownbeatNode
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.wav")
        import soundfile as sf
        sf.write(p, np.zeros(22050, dtype=np.float32), 22050)
        bb = Blackboard()
        bb.set_val("audio_path", p)
        beats = np.column_stack([_beats(8), [1, 2, 3, 4, 1, 2, 3, 4]])
        bb.set_val("beats", beats)
        assert BeatThisDownbeatNode().run(bb) == NodeStatus.SUCCESS
        assert np.array_equal(bb["beats"], beats)
        assert any(x.get("node") == "BeatThisDownbeatNode" for x in bb.get_val("node_degradations", []))
