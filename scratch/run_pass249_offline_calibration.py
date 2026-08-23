"""Read-only Pass249 sweep against captured real onset/golden files."""

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pgm_craft.workflow.madmom_hybrid import _estimate_local_tempo_beats


REMOTE = ROOT / ".claude" / "worktrees" / "pass171-multi-variant-harness"
onsets = json.loads((REMOTE / "scratch" / "pass245_full_song_onsets.json").read_text(encoding="utf-8"))
madmom = json.loads((REMOTE / "scratch" / "pass236_offline_calibration.json").read_text(encoding="utf-8"))["madmom_downbeats"]
golden = json.loads((REMOTE / "outputs" / "pass237_madmom_hybrid_production_verify" / "【Hatsune_Miku】_World_is_Mine_ryo（supercell）【初音ミク】" / "reports" / "measure_map.json").read_text(encoding="utf-8"))["measure_map"]

golden_rows = np.asarray(
    [[beat["time"], beat["beat"]] for bar in golden for beat in bar.get("beats", [])],
    dtype=float,
)
grid = np.asarray(
    [[start + (position - 1) * (end - start) / 4.0, position]
     for start, end in zip(madmom[:-1], madmom[1:])
     for position in range(1, 5)],
    dtype=float,
)


def region_error(rows, start, end):
    values = []
    for time, position in rows:
        if position == 1 or not start <= time <= end:
            continue
        reference = golden_rows[(golden_rows[:, 1] == position)]
        if len(reference):
            values.append(min(abs(reference[:, 0] - time)))
    return float(np.mean(values) * 1000.0) if values else None


results = []
for tolerance in (0.15, 0.20, 0.25, 0.30):
    for ramp in (0.10, 0.15, 0.20):
        refined, report = _estimate_local_tempo_beats(
            grid, onsets.get("kick", []), onsets.get("snare", []), onsets.get("bass", []),
            cluster_tolerance_ratio=tolerance,
            max_ramp_ratio=ramp,
            return_report=True,
        )
        results.append({
            "cluster_tolerance_ratio": tolerance,
            "max_ramp_ratio": ramp,
            "intro_target_mean_abs_ms": region_error(refined, 5.5, 20.0),
            "chorus1_target_mean_abs_ms": region_error(refined, 100.5, 106.0),
            "signal_cluster_count": report["signal_cluster_count"],
            "tempo_ramp_count": report["tempo_ramp_count"],
            "captured_anchor_channels": sorted(key for key in ("kick", "snare", "bass") if onsets.get(key)),
        })

print(json.dumps({"baseline": region_error(grid, 5.5, 20.0), "results": results}, indent=2))
