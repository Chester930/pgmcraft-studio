"""全曲主調改以逐段調性為準（2026-12-13）。

原 estimated_key 是整首平均 chroma 比對 Krumhansl 範本：12_santian 報 D Major（逐段為 G）、
13_weixiao 報 D# Major（逐段為 Gb）。
"""
from pgm_craft.workflow.music_analysis_bt import global_key_from_changes


def test_opening_key_even_if_later_key_has_more_bars():
    """13_weixiao 型：Gb→Eb→Gb→Eb，Eb 佔較多小節，但原調是開頭的 Gb。"""
    changes = [{"bar": 12, "key": "Eb"}, {"bar": 0, "key": "Gb"}, {"bar": 6, "key": "Eb"}, {"bar": 9, "key": "Gb"}]
    assert global_key_from_changes(changes, [["Ebm"]] * 30) == "Gb Major"


def test_single_key():
    assert global_key_from_changes([{"bar": 0, "key": "G"}]) == "G Major"


def test_empty_changes_returns_none():
    assert global_key_from_changes([], [["C"]]) is None
