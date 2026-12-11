"""
樂團譜項目（段落 / 和弦 / 轉調 / 樂器進出）的客觀評估。

和弦與段落使用 mir_eval（Raffel et al., ISMIR 2014）的標準指標，數字可與文獻比較：
- 段落邊界：`mir_eval.segment.detection`（±0.5 s 與 ±3 s 命中率）
- 和弦：`mir_eval.chord` 的 root / majmin，以時間加權（WCSR）

真值檔（golden）格式，一首一個 JSON：
{
  "end_time": 240.0,
  "sections": [{"start": 0.0, "label": "In"}, {"start": 12.3, "label": "A1"}, ...],
  "chords": [{"start": 0.0, "end": 2.1, "chord": "C"}, ...],          # 和弦標記可用 C / Cm7 / C:min7
  "key_changes": [{"bar": 0, "key": "Gb"}, {"bar": 36, "key": "Eb"}],
  "instrument_events": [{"bar": 4, "labels": ["Vo in"]}]
}
"""

from __future__ import annotations

import json
from typing import Optional, Sequence

import numpy as np

from pgm_craft.band_chart import KEY_NAMES, parse_chord

_QUAL_MAP = [("maj7", "maj7"), ("m7b5", "hdim7"), ("dim7", "dim7"), ("dim", "dim"), ("aug", "aug"),
             ("sus4", "sus4"), ("sus2", "sus2"), ("m7", "min7"), ("m", "min"), ("7", "7")]


def to_harte(label: Optional[str]) -> str:
    """和弦標記轉 Harte 語法（mir_eval 需要）：`Cm7` → `C:min7`、`Bb` → `Bb:maj`、`N.C.` → `N`。"""
    if label is None:
        return "N"
    s = str(label).strip()
    if ":" in s:
        return s
    if parse_chord(s) is None:
        return "N"
    root = s[:2] if len(s) > 1 and s[1] in "#b" else s[:1]
    rest = s[len(root):].split("/")[0]
    for pre, q in _QUAL_MAP:
        if rest.startswith(pre):
            return f"{root}:{q}"
    return f"{root}:maj"


def _intervals(starts: Sequence[float], end_time: float) -> np.ndarray:
    st = sorted(set(float(x) for x in starts if 0 <= float(x) < end_time) | {0.0})
    return np.array([st, st[1:] + [float(end_time)]]).T


def eval_sections(ref_starts: Sequence[float], est_starts: Sequence[float], end_time: float) -> dict:
    """段落邊界命中率（F-measure），±0.5 s 與 ±3 s 兩種容許窗。"""
    import mir_eval
    ref, est = _intervals(ref_starts, end_time), _intervals(est_starts, end_time)
    out = {}
    for w in (0.5, 3.0):
        p, r, f = mir_eval.segment.detection(ref, est, window=w, trim=True)
        out[f"f@{w:g}s"] = round(float(f), 4)
        out[f"p@{w:g}s"] = round(float(p), 4)
        out[f"r@{w:g}s"] = round(float(r), 4)
    return out


def eval_chords(ref: Sequence[dict], est: Sequence[dict]) -> dict:
    """和弦 WCSR（root、majmin）。`ref` / `est`：[{"start", "end", "chord"}]。"""
    import mir_eval
    ri = np.array([[c["start"], c["end"]] for c in ref], dtype=float)
    rl = [to_harte(c["chord"]) for c in ref]
    ei = np.array([[c["start"], c["end"]] for c in est], dtype=float)
    el = [to_harte(c["chord"]) for c in est]
    ei, el = mir_eval.util.adjust_intervals(ei, el, ri.min(), ri.max(), mir_eval.chord.NO_CHORD, mir_eval.chord.NO_CHORD)
    inter, r_lab, e_lab = mir_eval.util.merge_labeled_intervals(ri, rl, ei, el)
    dur = mir_eval.util.intervals_to_durations(inter)
    out = {}
    for name in ("root", "majmin"):
        comp = getattr(mir_eval.chord, name)(r_lab, e_lab)
        out[name] = round(float(mir_eval.chord.weighted_accuracy(comp, dur)), 4)
    return out


def eval_key_changes(ref: Sequence[dict], est: Sequence[dict], tol_bars: int = 2) -> dict:
    """轉調點：真值的每個轉調（不含第 0 小節的起始調）在 ±tol_bars 內且調名相同即命中。"""
    norm = {n: i for i, n in enumerate(KEY_NAMES)}
    norm.update({"C#": 1, "D#": 3, "F#": 6, "G#": 8, "A#": 10})
    r = [(int(x["bar"]), norm.get(x["key"])) for x in ref if int(x["bar"]) > 0]
    e = [(int(x["bar"]), norm.get(x["key"])) for x in est if int(x["bar"]) > 0]
    hit = sum(any(abs(b - eb) <= tol_bars and k == ek for eb, ek in e) for b, k in r)
    start_ok = bool(ref and est and norm.get(ref[0]["key"]) == norm.get(est[0]["key"]))
    return {"start_key_correct": start_ok, "hits": hit, "ref_changes": len(r), "est_changes": len(e),
            "recall": round(hit / len(r), 4) if r else 1.0,
            "false_changes": max(0, len(e) - hit)}


def eval_instrument_events(ref: Sequence[dict], est: Sequence[dict], tol_bars: int = 1) -> dict:
    """樂器進出事件：同一標籤（例如 "Vo in"）在 ±tol_bars 小節內即命中。"""
    rr = [(int(e["bar"]), lab) for e in ref for lab in e["labels"]]
    ee = [(int(e["bar"]), lab) for e in est for lab in e["labels"]]
    hit_r = sum(any(abs(b - eb) <= tol_bars and lab == el for eb, el in ee) for b, lab in rr)
    hit_e = sum(any(abs(b - rb) <= tol_bars and lab == rl for rb, rl in rr) for b, lab in ee)
    p = hit_e / len(ee) if ee else 0.0
    r = hit_r / len(rr) if rr else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f": round(f, 4)}


def evaluate_against_golden(golden_path: str, estimate: dict) -> dict:
    """以真值檔評估一份估計結果（格式同真值檔），只評兩邊都有的項目。"""
    with open(golden_path, encoding="utf-8") as f:
        gold = json.load(f)
    end = float(gold.get("end_time") or estimate.get("end_time") or 0.0)
    out = {}
    if gold.get("sections") and estimate.get("sections"):
        out["sections"] = eval_sections([s["start"] for s in gold["sections"]],
                                        [s["start"] for s in estimate["sections"]], end)
    if gold.get("chords") and estimate.get("chords"):
        out["chords"] = eval_chords(gold["chords"], estimate["chords"])
    if gold.get("key_changes") and estimate.get("key_changes"):
        out["key_changes"] = eval_key_changes(gold["key_changes"], estimate["key_changes"])
    if gold.get("instrument_events") and estimate.get("instrument_events"):
        out["instrument_events"] = eval_instrument_events(gold["instrument_events"], estimate["instrument_events"])
    return out
