"""SDD Pass 197：全域相位仲裁的階段 A 測試。

階段 A 只處理相鄰、間距小於 4 拍的 downbeat 衝突；空隙插值留在後續階段。
"""

import numpy as np

from pgm_craft.workflow.audio_nodes import MeasureMapNode


def _beat_grid(count=28, beat_sec=0.36):
    times = [round(index * beat_sec, 6) for index in range(count)]
    labels = [(index % 4) + 1 for index in range(count)]
    return times, labels


def test_global_phase_arbitration_keeps_consistent_protected_downbeat():
    """兩個受保護候選衝突時，保留符合前後多小節相位的候選。"""
    node = MeasureMapNode()
    times, labels = _beat_grid()
    labels[12] = 1
    labels[14] = 1
    beats = np.asarray([[time, label] for time, label in zip(times, labels)], dtype=float)
    protected_ranges = [(times[12], times[12]), (times[14], times[14])]

    measure_map, _, _ = node.build_measure_map(
        beats,
        {"status": "PASS", "warnings": []},
        {},
        protected_ranges=protected_ranges,
    )

    starts = [measure["start_time"] for measure in measure_map]
    assert times[12] in starts
    assert times[14] not in starts
    winning_measure = next(measure for measure in measure_map if measure["start_time"] == times[12])
    assert [beat["beat"] for beat in winning_measure["beats"]] == [1, 2, 3, 4]

    report = node.last_phase_arbitration_report
    assert report["status"] == "APPLIED"
    assert report["conflict_count"] == 1
    decision = report["decisions"][0]
    assert decision["winner_time"] == times[12]
    assert decision["loser_time"] == times[14]
    assert decision["winner_protected"] is True
    assert decision["loser_protected"] is True


def test_global_phase_arbitration_prefers_the_only_protected_candidate():
    """只有一個候選有保護證據時，不讓未保護候選製造第二個小節起點。"""
    node = MeasureMapNode()
    times, labels = _beat_grid()
    labels[12] = 1
    labels[14] = 1
    beats = np.asarray([[time, label] for time, label in zip(times, labels)], dtype=float)

    measure_map, _, _ = node.build_measure_map(
        beats,
        {"status": "PASS", "warnings": []},
        {},
        protected_ranges=[(times[12], times[12])],
    )

    starts = [measure["start_time"] for measure in measure_map]
    assert times[12] in starts
    assert times[14] not in starts
    decision = node.last_phase_arbitration_report["decisions"][0]
    assert decision["winner_time"] == times[12]
    assert decision["loser_time"] == times[14]
    assert decision["winner_protected"] is True
    assert decision["loser_protected"] is False


def test_global_phase_arbitration_does_not_touch_clean_grid():
    """沒有小於 4 拍衝突時，Pass197 不改動乾淨的 4/4 網格。"""
    node = MeasureMapNode()
    times, labels = _beat_grid()
    beats = np.asarray([[time, label] for time, label in zip(times, labels)], dtype=float)

    measure_map, _, _ = node.build_measure_map(
        beats,
        {"status": "PASS", "warnings": []},
        {},
        protected_ranges=[(times[4], times[7])],
    )

    np.testing.assert_array_equal(
        np.asarray([[beat["time"], beat["beat"]] for measure in measure_map for beat in measure["beats"]]),
        beats,
    )
    assert node.last_phase_arbitration_report["status"] == "NOOP"
    assert node.last_phase_arbitration_report["conflict_count"] == 0
