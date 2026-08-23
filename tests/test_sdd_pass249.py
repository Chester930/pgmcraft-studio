"""Pass 249: local-tempo intra-bar refinement tests."""

import numpy as np

from pgm_craft.workflow.madmom_hybrid import (
    DEFAULT_CLUSTER_TOLERANCE_RATIO,
    DEFAULT_MAX_RAMP_RATIO,
    _estimate_local_tempo_beats,
)


def _grid(*bar_starts, q=0.5):
    rows = []
    for start in bar_starts:
        for position in range(1, 5):
            rows.append([start + (position - 1) * q, position])
    return np.asarray(rows, dtype=float)


def test_signal_cluster_uses_median_across_kick_snare_bass():
    grid = _grid(0.0, 2.0, 4.0, q=0.5)
    refined, report = _estimate_local_tempo_beats(
        grid,
        kick_anchors=[0.48],
        snare_anchors=[0.51],
        bass_anchors=[1.00],
        cluster_tolerance_ratio=0.10,
        return_report=True,
    )

    # Beat 2 of bar 0 sees 0.98 and 1.01; the unrelated bass onset is for
    # beat 3.  The median must be robust to the later, unrelated hit.
    assert refined[1, 0] == np.median([0.48, 0.51])
    assert report["signal_cluster_count"] >= 2
    beat2 = next(item for item in report["beats"] if item["bar_index"] == 0 and item["beat_position"] == 2)
    assert beat2["candidate_sources"] == ["kick", "snare"]


def test_no_signal_uses_bounded_ramp_and_preserves_bar_endpoints():
    grid = _grid(0.0, 2.0, 4.4, 7.2)
    refined, report = _estimate_local_tempo_beats(
        grid, [], [], [], cluster_tolerance_ratio=0.20, max_ramp_ratio=0.10, return_report=True
    )

    # Bar 1 is between a 2.0-second and a 2.8-second bar: it should carry a
    # small acceleration trend, but its first/last downbeats remain exact.
    assert report["tempo_ramp_count"] == 3
    assert refined[4, 0] < 2.5 < refined[5, 0]
    assert refined[8, 0] == 4.4
    assert np.all(np.diff(refined[4:8, 0]) > 0)


def test_constant_neighbor_tempo_degrades_to_equal_spacing():
    grid = _grid(0.0, 2.0, 4.0, 6.0)
    refined, report = _estimate_local_tempo_beats(grid, [], [], [], return_report=True)
    np.testing.assert_allclose(refined, grid)
    assert report["tempo_ramp_count"] == 3
    assert all(abs(item["slope_ratio"]) < 1e-12 for item in report["beats"])


def test_first_and_last_complete_bars_without_two_neighbors_stay_even():
    grid = _grid(0.0, 2.0)
    refined, report = _estimate_local_tempo_beats(grid, [], [], [], return_report=True)
    np.testing.assert_allclose(refined, grid)
    assert report["even_fallback_count"] == 3


def test_downbeats_are_structurally_unchanged():
    grid = _grid(0.0, 2.0, 4.0, 6.0)
    refined = _estimate_local_tempo_beats(
        grid,
        kick_anchors=[-0.01, 0.99, 1.51, 2.01, 3.0, 4.01, 5.5],
        snare_anchors=[0.03, 1.02, 2.02, 3.02, 4.02],
        bass_anchors=[0.98, 1.49, 2.98, 4.98],
    )
    downbeats = np.isclose(grid[:, 1], 1.0)
    np.testing.assert_array_equal(refined[downbeats], grid[downbeats])


def test_calibrated_defaults_are_explicit_and_safe():
    assert DEFAULT_CLUSTER_TOLERANCE_RATIO == 0.20
    assert DEFAULT_MAX_RAMP_RATIO == 0.15
    assert 0.0 < DEFAULT_CLUSTER_TOLERANCE_RATIO < 0.5
    assert 0.0 < DEFAULT_MAX_RAMP_RATIO < 0.5
