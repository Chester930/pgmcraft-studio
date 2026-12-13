"""以外部小節第一拍（Beat This）重新標拍號：保留拍子時間，只改哪一拍是第 1 拍（2026-12-12）。"""
import os
import tempfile

import numpy as np
import pytest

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


def test_extend_with_reference_beats_fills_head_and_tail_only():
    """13_weixiao 實例：librosa 兩軌都從 8.2 s 才有拍子、到 247.7 s 結束；Beat This 為 0.4–263.1 s。"""
    from pgm_craft.downbeat_phase import extend_with_reference_beats
    ioi = 0.5
    ours = np.column_stack([np.arange(8.0, 20.0, ioi), np.ones(24)])
    ref = np.arange(0.4, 30.0, ioi)
    out, rep = extend_with_reference_beats(ours, ref)
    t = out[:, 0]
    assert t[0] == pytest.approx(0.4)
    assert t[-1] == pytest.approx(ref[-1])
    assert np.all(np.diff(t) > 0.25)                         # 接縫處不產生過近的重複拍
    assert np.all(np.isin(ours[:, 0], t))                    # 原有拍子一個都不動
    assert rep["added_head"] == int(np.sum(ref < 8.0 - 0.5 * ioi))
    assert rep["added_tail"] == int(np.sum(ref > 19.5 + 0.5 * ioi))


def test_extend_with_reference_beats_noop_when_covered():
    from pgm_craft.downbeat_phase import extend_with_reference_beats
    ours = np.column_stack([np.arange(0.0, 10.0, 0.5), np.ones(20)])
    out, rep = extend_with_reference_beats(ours, np.arange(0.1, 9.6, 0.5))
    assert len(out) == len(ours)
    assert rep["added_head"] == rep["added_tail"] == 0


def test_node_extends_head_with_beat_this_beats(monkeypatch):
    """節點層：曲首缺拍以 Beat This 拍子補上，補上的拍子也參與小節第一拍校正。"""
    import pgm_craft.downbeat_phase as dp
    from pgm_craft.workflow.music_analysis_bt import BeatThisDownbeatNode
    ref = np.arange(0.0, 12.0, 0.5)                       # 24 拍，每 4 拍一小節
    monkeypatch.setattr(dp, "detect_beats_and_downbeats", lambda p: (ref, ref[::4]))
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.wav")
        open(p, "wb").close()
        bb = Blackboard()
        bb.set_val("audio_path", p)
        ours = np.column_stack([ref[8:], np.ones(16)])     # 從 4.0 s 才有拍子
        bb.set_val("beats", ours)
        assert BeatThisDownbeatNode().run(bb) == NodeStatus.SUCCESS
        out = np.asarray(bb["beats"])
        assert out[0, 0] == pytest.approx(0.0) and len(out) == 24
        assert list(out[:8, 1].astype(int)) == [1, 2, 3, 4, 1, 2, 3, 4]
        assert bb["downbeat_phase_report"]["beats"]["added_head"] == 8


def test_node_replaces_grid_when_half_tempo_and_offbeat(monkeypatch):
    """04_butterfly 實例：我方拍子是半速（85 vs 165 BPM）且落在反拍，Beat This 小節第一拍只對上 5/165，
    原本會推出拍號 10。對上不到一半時改用 Beat This 的整組拍子。"""
    import pgm_craft.downbeat_phase as dp
    from pgm_craft.workflow.music_analysis_bt import BeatThisDownbeatNode
    ref = np.arange(0.0, 40.0, 0.36)
    monkeypatch.setattr(dp, "detect_beats_and_downbeats", lambda p: (ref, ref[::4]))
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.wav")
        open(p, "wb").close()
        bb = Blackboard()
        bb.set_val("audio_path", p)
        half_off = np.arange(0.36, 40.0, 0.72)                 # 半速、落在第 2、4 拍
        bb.set_val("beats", np.column_stack([half_off, np.tile([1, 2, 3, 4], 60)[:len(half_off)]]))
        assert BeatThisDownbeatNode().run(bb) == NodeStatus.SUCCESS
        out = np.asarray(bb["beats"])
        assert len(out) == len(ref)
        assert set(out[:, 1].astype(int)) == {1, 2, 3, 4}
        rep = bb["downbeat_phase_report"]["beats"]
        assert rep["replaced_with_beat_this"] is True
        assert rep["meter"] == 4


def test_node_keeps_grid_when_downbeats_mostly_match(monkeypatch):
    import pgm_craft.downbeat_phase as dp
    from pgm_craft.workflow.music_analysis_bt import BeatThisDownbeatNode
    ref = np.arange(0.0, 20.0, 0.5)
    monkeypatch.setattr(dp, "detect_beats_and_downbeats", lambda p: (ref + 0.02, ref[::4]))
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.wav")
        open(p, "wb").close()
        bb = Blackboard()
        bb.set_val("audio_path", p)
        ours = np.column_stack([ref, np.ones(len(ref))])
        bb.set_val("beats", ours)
        assert BeatThisDownbeatNode().run(bb) == NodeStatus.SUCCESS
        assert np.allclose(np.asarray(bb["beats"])[:, 0], ref)   # 時間沒被換掉
        assert bb["downbeat_phase_report"]["beats"]["replaced_with_beat_this"] is False
