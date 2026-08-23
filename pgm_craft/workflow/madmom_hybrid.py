"""Optional madmom-hybrid intra-bar beat refinement (Pass 249).

The refinement is deliberately downstream and opt-in.  It never changes a
downbeat: the first row of every bar is copied from the input grid and only
the three interior positions are candidates for replacement.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Sequence

import numpy as np

from .nodes import BaseNode, Blackboard, NodeStatus


# The Pass249 scan did not find a winning parameter pair.  These are neutral
# test/API defaults only, not an adopted production calibration.  The hybrid
# path remains opt-in and the report exposes this status explicitly.
DEFAULT_CLUSTER_TOLERANCE_RATIO = 0.20
DEFAULT_MAX_RAMP_RATIO = 0.15
CALIBRATION_STATUS = "NO_IMPROVEMENT_FOUND"


def _as_grid(values: Any) -> np.ndarray:
    """Normalize beat rows to an N x 2 ``[time, beat_position]`` matrix."""
    if values is None:
        return np.empty((0, 2), dtype=float)
    if isinstance(values, dict):
        values = values.get("beats", values.get("grid", values.get("refined_beats", [])))
    try:
        array = np.asarray(values, dtype=float)
    except (TypeError, ValueError):
        return np.empty((0, 2), dtype=float)
    if array.size == 0:
        return np.empty((0, 2), dtype=float)
    if array.ndim == 1:
        if array.size % 2:
            return np.empty((0, 2), dtype=float)
        array = array.reshape((-1, 2))
    if array.ndim != 2 or array.shape[1] < 2:
        return np.empty((0, 2), dtype=float)
    array = array[:, :2].copy()
    return array[np.all(np.isfinite(array), axis=1)]


def _anchor_events(values: Any, source: str) -> list[tuple[float, str]]:
    """Read scalar times or common onset-row/dict representations."""
    if values is None:
        return []
    if isinstance(values, dict):
        values = values.get("onsets", values.get("anchors", values.get("times", [])))
    try:
        raw: Iterable[Any] = np.asarray(values, dtype=object).reshape(-1).tolist()
    except (TypeError, ValueError):
        return []
    events: list[tuple[float, str]] = []
    for item in raw:
        if isinstance(item, dict):
            item = item.get("time", item.get("timestamp", item.get("onset")))
        elif isinstance(item, (list, tuple, np.ndarray)):
            item = item[0] if len(item) else None
        try:
            value = float(item)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            events.append((value, source))
    return events


def _bar_downbeat_indices(grid: np.ndarray) -> list[int]:
    return [index for index, row in enumerate(grid) if np.isclose(row[1], 1.0)]


def _ramp_intervals(q: float, q_prev: float, q_next: float, max_ramp_ratio: float) -> tuple[np.ndarray, float, bool]:
    """Return four positive intervals whose sum is exactly ``4*q``.

    The difference between neighboring-bar beat lengths is converted to a
    linear per-beat slope.  The slope is bounded relative to the current
    nominal beat length, and the symmetric offsets sum to zero, preserving
    both downbeat endpoints exactly.
    """
    raw_step = (float(q_next) - float(q_prev)) / 3.0
    cap = max(0.0, float(max_ramp_ratio)) * float(q)
    step = float(np.clip(raw_step, -cap, cap))
    # A positive step means the next bar is slower: intervals lengthen inside
    # this bar.  The mean remains q, so the final interval lands on the next
    # already-verified downbeat.
    intervals = float(q) + step * np.asarray([-1.5, -0.5, 0.5, 1.5], dtype=float)
    if np.any(intervals <= 0.0):
        intervals = np.full(4, float(q), dtype=float)
        step = 0.0
    return intervals, step / float(q) if q > 0 else 0.0, abs(step) >= cap - 1e-12 and cap > 0


def _estimate_local_tempo_beats(
    grid: Any,
    kick_anchors: Sequence[Any] | None,
    snare_anchors: Sequence[Any] | None,
    bass_anchors: Sequence[Any] | None,
    cluster_tolerance_ratio: float = DEFAULT_CLUSTER_TOLERANCE_RATIO,
    max_ramp_ratio: float = DEFAULT_MAX_RAMP_RATIO,
    *,
    return_report: bool = False,
) -> np.ndarray | tuple[np.ndarray, dict[str, Any]]:
    """Refine only beats 2/3/4 using clustered onsets or a local ramp.

    The input and default return value are complete beat grids.  Downbeat
    rows are copied byte-for-byte in value; callers that need diagnostics can
    request ``return_report=True``.  No audio is loaded and no new onset
    detection is performed.
    """
    original = _as_grid(grid)
    refined = original.copy()
    report: dict[str, Any] = {
        "status": "NOOP",
        "cluster_tolerance_ratio": float(cluster_tolerance_ratio),
        "max_ramp_ratio": float(max_ramp_ratio),
        "calibration_status": CALIBRATION_STATUS,
        "bar_count": 0,
        "signal_cluster_count": 0,
        "tempo_ramp_count": 0,
        "even_fallback_count": 0,
        "downbeats_changed": 0,
        "beats": [],
    }
    if len(original) == 0:
        return (refined, report) if return_report else refined

    downbeat_indices = _bar_downbeat_indices(original)
    report["bar_count"] = max(0, len(downbeat_indices) - 1)
    if len(downbeat_indices) < 2:
        report["status"] = "NO_COMPLETE_BAR"
        return (refined, report) if return_report else refined

    events = (
        _anchor_events(kick_anchors, "kick")
        + _anchor_events(snare_anchors, "snare")
        + _anchor_events(bass_anchors, "bass")
    )
    events.sort(key=lambda item: item[0])
    tolerance_ratio = max(0.0, float(cluster_tolerance_ratio))
    ramp_cap = max(0.0, float(max_ramp_ratio))

    for bar_number, (start_index, end_index) in enumerate(zip(downbeat_indices, downbeat_indices[1:])):
        start = float(original[start_index, 0])
        end = float(original[end_index, 0])
        q = (end - start) / 4.0
        if not math.isfinite(q) or q <= 0.0:
            continue

        previous_q = None
        next_q = None
        if bar_number > 0:
            previous_start = float(original[downbeat_indices[bar_number - 1], 0])
            previous_q = (start - previous_start) / 4.0
        if bar_number + 2 < len(downbeat_indices):
            next_start = float(original[downbeat_indices[bar_number + 2], 0])
            next_q = (next_start - end) / 4.0

        ramp_times: list[float] | None = None
        ramp_ratio = 0.0
        ramp_capped = False
        if previous_q is not None and next_q is not None and previous_q > 0 and next_q > 0:
            intervals, ramp_ratio, ramp_capped = _ramp_intervals(q, previous_q, next_q, ramp_cap)
            ramp_times = [start + float(np.sum(intervals[:offset])) for offset in (1, 2, 3)]

        for internal_position in (2, 3, 4):
            row_index = start_index + internal_position - 1
            if row_index >= end_index:
                continue
            nominal = start + (internal_position - 1) * q
            candidates = [
                (time, source)
                for time, source in events
                if abs(time - nominal) <= tolerance_ratio * q
            ]
            if candidates:
                refined[row_index, 0] = float(np.median([item[0] for item in candidates]))
                route = "signal_cluster"
                report["signal_cluster_count"] += 1
                candidate_sources = sorted({item[1] for item in candidates})
                candidate_count = len(candidates)
                slope_ratio = 0.0
                capped = False
            elif ramp_times is not None:
                refined[row_index, 0] = float(ramp_times[internal_position - 2])
                route = "tempo_ramp"
                report["tempo_ramp_count"] += 1
                candidate_sources = []
                candidate_count = 0
                slope_ratio = float(ramp_ratio)
                capped = bool(ramp_capped)
            else:
                refined[row_index, 0] = nominal
                route = "even_fallback"
                report["even_fallback_count"] += 1
                candidate_sources = []
                candidate_count = 0
                slope_ratio = 0.0
                capped = False
            report["beats"].append({
                "bar_index": bar_number,
                "beat_position": internal_position,
                "route": route,
                "nominal_time": nominal,
                "refined_time": float(refined[row_index, 0]),
                "candidate_count": candidate_count,
                "candidate_sources": candidate_sources,
                "slope_ratio": slope_ratio,
                "ramp_cap_hit": capped,
            })

    # Structural safety assertion: only internal rows may differ.
    for index in downbeat_indices:
        if refined[index, 0] != original[index, 0] or refined[index, 1] != original[index, 1]:
            refined[index] = original[index]
    report["downbeats_changed"] = int(sum(
        refined[index, 0] != original[index, 0] for index in downbeat_indices
    ))
    report["status"] = "APPLIED" if report["beats"] else "NOOP"
    return (refined, report) if return_report else refined


class MadmomPrimarySegmentSpliceNode(BaseNode):
    """Opt-in adapter for the local-tempo refinement.

    The current mainline does not enable madmom hybrid by default.  When the
    explicit approval flag and refinement flag are absent/false this node is
    a transparent no-op.
    """

    optional_keys = [
        "beats", "refined_beats", "kick_anchors", "snare_anchors", "bass_anchors",
        "madmom_hybrid_approved", "madmom_hybrid_micro_timing_snap_enabled",
        "madmom_hybrid_cluster_tolerance_ratio", "madmom_hybrid_max_ramp_ratio",
    ]
    output_keys = ["madmom_hybrid_report", "beats", "refined_beats"]

    def __init__(self) -> None:
        super().__init__("MadmomPrimarySegmentSpliceNode")

    def execute(self, blackboard: Blackboard) -> NodeStatus:
        approved = bool(blackboard.get_val("madmom_hybrid_approved", False))
        enabled = bool(blackboard.get_val("madmom_hybrid_micro_timing_snap_enabled", False))
        if not approved or not enabled:
            blackboard.set_val("madmom_hybrid_report", {
                "status": "DISABLED_OPT_IN_REQUIRED" if not approved else "DISABLED_FLAG",
                "approved": approved,
                "enabled": enabled,
                "intra_bar_refine_report": {},
                "calibration_status": CALIBRATION_STATUS,
            })
            return NodeStatus.SUCCESS

        source = blackboard.get_val("beats")
        if source is None:
            source = blackboard.get_val("refined_beats")
        refined, refine_report = _estimate_local_tempo_beats(
            source,
            blackboard.get_val("kick_anchors", []),
            blackboard.get_val("snare_anchors", []),
            blackboard.get_val("bass_anchors", []),
            cluster_tolerance_ratio=float(blackboard.get_val(
                "madmom_hybrid_cluster_tolerance_ratio", DEFAULT_CLUSTER_TOLERANCE_RATIO)),
            max_ramp_ratio=float(blackboard.get_val(
                "madmom_hybrid_max_ramp_ratio", DEFAULT_MAX_RAMP_RATIO)),
            return_report=True,
        )
        blackboard.set_val("beats", refined)
        blackboard.set_val("refined_beats", refined)
        blackboard.set_val("madmom_hybrid_report", {
            "status": "APPLIED",
            "approved": True,
            "enabled": True,
            "intra_bar_refine_report": refine_report,
            "calibration_status": CALIBRATION_STATUS,
        })
        return NodeStatus.SUCCESS
