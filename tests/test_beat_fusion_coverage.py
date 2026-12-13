"""雙軌節拍融合：A 軌（鼓＋貝斯）沒有拍子的前奏／尾奏／長空白，要由 B 軌補上（2026-12-12）。

實例：05_haikuo 前 105 秒無鼓，A 軌節拍從 105.6 s 才開始；原融合只走訪 A 軌的拍子，
B 軌前奏 130 多拍全被丟棄，小節表只剩 61 小節。
"""
import numpy as np

from pgm_craft.workflow.beat_tracking_bt import BeatFusionArbitratorNode
from pgm_craft.workflow.nodes import Blackboard, NodeStatus

SR = 1000
IOI = 0.5


def _grid(t0, t1, first_label=1):
    t = np.arange(t0, t1 + 1e-9, IOI)
    return np.column_stack([t, [((first_label - 1 + i) % 4) + 1 for i in range(len(t))]])


def _run(beats_a, beats_b, dur=30.0):
    bb = Blackboard()
    bb.set_val("beats_rhythm", beats_a)
    bb.set_val("beats_inst", beats_b)
    bb.set_val("y_rhythm", np.ones(int(dur * SR)) * 0.5)  # A 軌能量處處足夠
    bb.set_val("sr_rhythm", SR)
    assert BeatFusionArbitratorNode().run(bb) == NodeStatus.SUCCESS
    return np.asarray(bb["beats"]), bb["beat_fusion_report"]


def test_leading_intro_filled_from_track_b_with_consistent_labels():
    a = _grid(10.0, 25.0, first_label=1)   # A 軌 10 s 才開始，10 s 是小節第 1 拍
    b = _grid(0.25, 25.0, first_label=3)   # B 軌從頭就有（標籤相位不同）
    out, rep = _run(a, b)
    assert out[0, 0] < 1.0
    lead = out[out[:, 0] < 10.0 - 1e-6]
    assert len(lead) >= 18
    # 往回數：A 第一拍標 1，前一拍應標 4、再前一拍標 3……
    assert [int(x) for x in lead[-4:, 1]] == [1, 2, 3, 4]
    assert np.all(np.diff(out[:, 0]) > 0)
    assert rep["filled_outside_track_a"]["leading"] == len(lead)


def test_trailing_and_internal_gap_filled():
    a = np.vstack([_grid(0.0, 8.0), _grid(14.0, 20.0, first_label=1)])  # 8–14 s 空白
    b = _grid(0.0, 26.0)
    out, rep = _run(a, b)
    t = out[:, 0]
    assert t[-1] > 25.0
    assert np.max(np.diff(t)) < 2 * IOI
    assert rep["filled_outside_track_a"]["gaps"] > 0 and rep["filled_outside_track_a"]["trailing"] > 0


def test_full_coverage_track_a_unchanged():
    a = _grid(0.0, 20.0)
    b = _grid(0.1, 20.1)
    out, rep = _run(a, b)
    assert len(out) == len(a) and np.allclose(out[:, 0], a[:, 0])
    assert rep["filled_outside_track_a"] == {"leading": 0, "trailing": 0, "gaps": 0}


def test_low_energy_track_a_does_not_drift_beyond_audio():
    """13_weixiao 實例：A 軌整首能量都低於門檻、拍距偏密；原本用「上一拍＋拍距」慣性推算，
    誤差累積後拍子排到 322 s（音檔只有 264 s），中間一大段反而沒有拍子。"""
    dur = 30.0
    a = np.column_stack([np.arange(0.0, dur, 0.37), np.ones(len(np.arange(0.0, dur, 0.37)))])
    b = _grid(0.0, dur - 0.5)
    bb = Blackboard()
    bb.set_val("beats_rhythm", a)
    bb.set_val("beats_inst", b)
    bb.set_val("y_rhythm", np.zeros(int(dur * SR)))         # A 軌整首靜音
    bb.set_val("sr_rhythm", SR)
    assert BeatFusionArbitratorNode().run(bb) == NodeStatus.SUCCESS
    out = np.asarray(bb["beats"])
    assert out[-1, 0] <= dur
    assert np.allclose(out[:, 0], b[:, 0])                  # 整段改用 B 軌的實際拍子
