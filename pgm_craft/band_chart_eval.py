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


def _to_bar(times: Sequence[float], downbeats: Sequence[float]) -> list:
    """時間 → 最近的小節第一拍索引（0 起算）。"""
    db = np.asarray(sorted(float(x) for x in downbeats))
    out = []
    for t in times:
        out.append(int(np.argmin(np.abs(db - float(t)))))
    return out


def eval_sections_bars(ref_starts: Sequence[float], est_starts: Sequence[float],
                       downbeats: Sequence[float]) -> dict:
    """段落邊界以「小節」為單位評估（2026-12-12）。

    秒數容許窗對慢歌不公平（05_haikuo 一小節 3.12 s，差一小節就超過 ±3 s）。這裡把兩邊的段落起點換成
    第幾小節（依同一組小節第一拍），一對一配對，回報差 0 小節與 ±1 小節的 P/R/F。
    第 0 小節（歌曲開頭）不計：每份結果都一定有。
    """
    if len(downbeats) == 0:
        return {}
    ref = sorted(set(b for b in _to_bar(ref_starts, downbeats) if b > 0))
    est = sorted(set(b for b in _to_bar(est_starts, downbeats) if b > 0))
    out = {"ref_boundaries": len(ref), "est_boundaries": len(est)}
    for tol in (0, 1):
        used, hits = set(), 0
        for r in ref:
            cand = [e for e in est if abs(e - r) <= tol and e not in used]
            if cand:
                used.add(min(cand, key=lambda e: abs(e - r)))
                hits += 1
        p = hits / len(est) if est else 0.0
        rc = hits / len(ref) if ref else 0.0
        f = 2 * p * rc / (p + rc) if p + rc else 0.0
        out[f"f@{tol}bar"] = round(f, 4)
        out[f"p@{tol}bar"] = round(p, 4)
        out[f"r@{tol}bar"] = round(rc, 4)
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


# ── 從使用者修改過的樂團譜 CSV 建立真值 ──────────────────────────────────────
# CSV 一列一小節（樂團譜草稿 tool/golden/{id}.csv），欄位：小節、時間、段落、級數、調性、樂器進出。
# 級數與調性以「樂團調」記（與樂團譜一致）；shift＝樂團調 − 原曲調（半音）。真值一律換回原曲音高，
# 才能與分析原曲音檔的結果比對。

_DEGREE_PC = {"1": 0, "2b": 1, "b2": 1, "2": 2, "3b": 3, "b3": 3, "3": 4, "4": 5, "4#": 6, "#4": 6,
              "5b": 6, "b5": 6, "5": 7, "5#": 8, "#5": 8, "6b": 8, "b6": 8, "6": 9, "7b": 10, "b7": 10, "7": 11}
_PC_NAME = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]


def degree_to_chord(token: str, tonic_pc: int) -> str:
    """樂團譜級數（`1`、`6m`、`4#`、`7b`、`N`）＋主音音高 → 和弦名（`F`、`Dm`、`N`）。

    結尾的 `?` 表示使用者不確定，計算時忽略（仍以該和弦為答案）。
    """
    t = token.strip().rstrip("?？").strip()
    if not t or t.upper() in ("N", "X", "N.C."):
        return "N"
    minor = t.endswith("m")
    core = t[:-1] if minor else t
    if core not in _DEGREE_PC:
        raise ValueError(f"無法辨識的級數：{token!r}")
    return _PC_NAME[(tonic_pc + _DEGREE_PC[core]) % 12] + ("m" if minor else "")


def golden_from_csv(csv_path: str, shift: int = 0, end_time: Optional[float] = None) -> dict:
    """讀樂團譜 CSV（UTF-8，可含 BOM）→ 真值 dict（格式見模組說明）。小節索引為 0 起算。"""
    import csv
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError(f"{csv_path} 沒有資料列")
    times = [float(r["時間"]) for r in rows]
    if end_time is None:
        end_time = times[-1] + (times[-1] - times[0]) / max(len(times) - 1, 1)
    edges = times + [float(end_time)]
    sections, chords, key_changes, events = [], [], [], []
    tonic_band = None
    for i, r in enumerate(rows):
        key = (r.get("調性") or "").strip()
        if key:
            pc = parse_chord(key)
            if pc is None:
                raise ValueError(f"第 {i + 1} 小節調性無法辨識：{key!r}")
            tonic_band = pc[0]
            key_changes.append({"bar": i, "key": _PC_NAME[(tonic_band - shift) % 12]})
        if tonic_band is None:
            raise ValueError("第 1 小節必須填調性")
        label = (r.get("段落") or "").strip()
        if label:
            sections.append({"start": edges[i], "label": label})
        toks = (r.get("級數") or "").split()
        if toks:
            step = (edges[i + 1] - edges[i]) / len(toks)
            for j, tok in enumerate(toks):
                chords.append({"start": edges[i] + j * step, "end": edges[i] + (j + 1) * step,
                               "chord": degree_to_chord(tok, (tonic_band - shift) % 12)})
        labs = [x.strip() for x in (r.get("樂器進出") or "").split(";") if x.strip()]
        if labs:
            events.append({"bar": i, "labels": labs})
    # 合併相鄰同和弦，避免把「同一和弦延續」算成多個段
    merged = []
    for c in chords:
        if merged and merged[-1]["chord"] == c["chord"] and abs(merged[-1]["end"] - c["start"]) < 1e-6:
            merged[-1]["end"] = c["end"]
        else:
            merged.append(dict(c))
    return {"end_time": float(end_time), "sections": sections, "chords": merged,
            "key_changes": key_changes, "instrument_events": events}

