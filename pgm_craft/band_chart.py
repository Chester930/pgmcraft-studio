"""
樂團譜（band chart）輔助演算法。

來源：2026-12 樂團譜草稿自動化任務（15 首實歌驗證），紀錄見
`docs/BAND-CHART-DRAFT-LESSONS-20261211.md`。本模組只放純函式（numpy），
不依賴任何深度學習套件；模型推論（PANNs、ADTOF、lv-chordia）由呼叫端或
optional adapter 產生分數 / 音符後再交給這裡。

主要內容：
- `mean_interval_bpm`：以平均拍間隔估 BPM，避免幀量化造成的中位數偏差。
- 分軌樂器進出：`bar_levels_db` → `stem_activity` → `debounce` → `activity_events`。
- `section_instrument_summary`：每段落有哪些樂器、段內何時進出。
- `assign_stem_sublabels`：用逐小節分類分數把 other / piano 軌細分（Str / Org / EP …）。
- `detect_drum_fills`：由鼓譜音符（kick / snare / tom / hh / cymbal）偵測過門。
- `arbitrate_chords`：雙和弦模型逐小節仲裁。
- `track_key_changes`：以順階和弦樣板 + Viterbi 找候選轉調點。
- `apply_band_overrides`：人工覆寫段落與轉調點。
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Iterable, Optional, Sequence

import numpy as np

# ---------------------------------------------------------------------------
# Tempo
# ---------------------------------------------------------------------------


def mean_interval_bpm(beat_times: Sequence[float], ndigits: int = 0) -> float:
    """以平均拍間隔計算 BPM。

    beat tracker 多以 10 ms / 20 ms 幀輸出，拍間隔中位數會落在幀格上而被量化
    （例：165 BPM 的歌以中位數會得到 162 或 167）。平均間隔不受此影響。
    """
    t = np.asarray(beat_times, dtype=float)
    if t.size < 2:
        return 0.0
    span = float(t[-1] - t[0])
    if span <= 0:
        return 0.0
    bpm = 60.0 * (t.size - 1) / span
    return round(bpm, ndigits) if ndigits else float(round(bpm))


def tempo_octave_candidates(bpm_a: float, bpm_b: float, tol: float = 0.08) -> Optional[dict]:
    """兩個 tracker 速度比例接近 2（或 1/2）時回報倍速爭議，交給人工或參考 BPM 決定。"""
    if bpm_a <= 0 or bpm_b <= 0:
        return None
    ratio = max(bpm_a, bpm_b) / min(bpm_a, bpm_b)
    if abs(ratio - 2.0) / 2.0 <= tol:
        return {"low": min(bpm_a, bpm_b), "high": max(bpm_a, bpm_b), "ratio": round(ratio, 3)}
    return None


# ---------------------------------------------------------------------------
# Instrument activity from stems
# ---------------------------------------------------------------------------


def bar_edges_from_measure_map(measure_map: Sequence[dict]) -> list[float]:
    """measure_map（start_time / end_time）→ 小節邊界 n+1 個。"""
    if not measure_map:
        return []
    edges = [float(m.get("start_time", 0.0)) for m in measure_map]
    last = measure_map[-1]
    end = last.get("end_time")
    if end is None:
        end = edges[-1] + (edges[-1] - edges[-2] if len(edges) > 1 else 2.0)
    edges.append(float(end))
    return edges


def bar_levels_db(y: np.ndarray, sr: int, edges: Sequence[float]) -> list[float]:
    """每小節 RMS（dBFS）。"""
    out = []
    for t0, t1 in zip(edges[:-1], edges[1:]):
        seg = y[int(t0 * sr):int(t1 * sr)]
        rms = float(np.sqrt(np.mean(seg ** 2))) if len(seg) else 0.0
        out.append(20.0 * np.log10(rms + 1e-9))
    return out


def stem_activity(levels_db: Sequence[float], rel_db: float = -18.0, abs_db: float = -45.0,
                  ref_percentile: float = 90.0) -> list[bool]:
    """小節有聲判定：在該軌 `ref_percentile` 百分位以下 |rel_db| dB 內，且高於絕對下限。

    用「相對於這一軌自己的大聲程度」比固定門檻穩定：不同歌、不同混音的分軌音量差很多。
    """
    lv = np.asarray(levels_db, dtype=float)
    if lv.size == 0:
        return []
    loud = float(np.percentile(lv, ref_percentile))
    return ((lv > loud + rel_db) & (lv > abs_db)).tolist()


def debounce(active: Sequence[bool], hold: int = 2) -> list[bool]:
    """狀態改變必須維持 `hold` 小節才算數（人聲建議 4，避免把句間換氣當成退出）。"""
    if not active:
        return []
    state = bool(active[0])
    out = []
    for i, a in enumerate(active):
        a = bool(a)
        if a != state and all(bool(x) == a for x in active[i:i + hold]):
            state = a
        out.append(state)
    return out


def activity_events(activity: dict[str, Sequence[bool]], labels: Optional[dict[str, str]] = None) -> list[dict]:
    """逐小節比較前後狀態，輸出 `{"bar": i, "labels": ["Dr in", "Pn out"]}`（bar 為 0-based 索引）。"""
    labels = labels or {}
    n = max((len(v) for v in activity.values()), default=0)
    events = []
    for i in range(n):
        labs = []
        for key, act in activity.items():
            now = bool(act[i]) if i < len(act) else False
            before = bool(act[i - 1]) if 0 < i <= len(act) else False
            name = labels.get(key, key)
            if now and not before:
                labs.append(f"{name} in")
            elif before and not now:
                labs.append(f"{name} out")
        if labs:
            events.append({"bar": i, "labels": labs})
    return events


def section_instrument_summary(sections: Sequence[dict], measure_map: Sequence[dict],
                               activity: dict[str, Sequence[bool]],
                               labels: Optional[dict[str, str]] = None) -> list[dict]:
    """每個段落：小節範圍、過半小節有出現的樂器、段內的進出事件。"""
    labels = labels or {}
    starts = [float(m.get("start_time", 0.0)) for m in measure_map]
    if not starts:
        return []
    events = activity_events(activity, labels)

    def bar_at(t: float) -> int:
        return int(np.argmin([abs(s - t) for s in starts]))

    out = []
    secs = sorted(sections, key=lambda s: float(s.get("start_time", 0.0)))
    for k, sec in enumerate(secs):
        b0 = bar_at(float(sec.get("start_time", 0.0)))
        b1 = bar_at(float(secs[k + 1]["start_time"])) - 1 if k + 1 < len(secs) else len(starts) - 1
        b1 = max(b0, b1)
        bars = range(b0, b1 + 1)
        present = [labels.get(key, key) for key, act in activity.items()
                   if sum(bool(act[b]) for b in bars if b < len(act)) * 2 > len(bars)]
        out.append({
            "label": sec.get("label", sec.get("name", "")),
            "bar_start": b0,
            "bar_end": b1,
            "start_time": starts[b0],
            "instruments": present,
            "events": [e for e in events if b0 <= e["bar"] <= b1],
        })
    return out


def assign_stem_sublabels(scores: dict[str, Sequence[float]], active: Sequence[bool], default: str,
                          min_score: float = 0.08, smooth: int = 5, hold: int = 4) -> dict[str, list[bool]]:
    """把一條分軌（例如 other）依逐小節分類分數細分成多個子樂器。

    `scores`：{子樂器: 每小節分數}（例如 PANNs 的 String section / Organ 取組內最大值）。
    每小節取最高分子樂器；最高分低於 `min_score` 歸 `default`（other 軌建議 "Kb"＝合成器 / Pad）。
    再以 `smooth` 小節眾數平滑、`hold` 小節防抖。回傳 {子樂器: 每小節是否在場}。
    """
    n = len(active)
    labs = []
    for i in range(n):
        best, bv = default, min_score
        for g, sc in scores.items():
            v = float(sc[i]) if i < len(sc) else 0.0
            if v > bv:
                best, bv = g, v
        labs.append(best)
    half = smooth // 2
    sm = []
    for i in range(n):
        win = [labs[j] for j in range(max(0, i - half), min(n, i + half + 1)) if active[j]] or [labs[i]]
        sm.append(Counter(win).most_common(1)[0][0])
    out = {}
    for g in list(scores) + [default]:
        out[g] = debounce([bool(active[i] and sm[i] == g) for i in range(n)], hold)
    return out


def strings_activity(active: Sequence[bool], scores: Sequence[float], threshold: float = 0.02,
                     smooth: int = 5, hold: int = 4) -> list[bool]:
    """弦樂在場：other 分軌（6 軌分離，已去吉他、鋼琴）有聲，且 `smooth` 小節中位數弦樂分數 ≥ `threshold`。

    疊加判斷，不從鍵盤（Kb）搶小節：弦樂常與鍵盤同時出現。門檻 0.02 為事先固定值；
    手寫譜 5 首 19 筆弦樂標記離線答對 14 筆（2026-12-13，docs/OPTIMIZATION-PROPOSALS-20261211.md §8.7）。
    """
    n = len(active)
    sc = np.asarray([float(scores[i]) if i < len(scores) else 0.0 for i in range(n)])
    half = smooth // 2
    med = [float(np.median(sc[max(0, i - half):i + half + 1])) if n else 0.0 for i in range(n)]
    return debounce([bool(active[i] and med[i] >= threshold) for i in range(n)], hold)


# ---------------------------------------------------------------------------
# Drums
# ---------------------------------------------------------------------------

KICK, SNARE, TOM, HIHAT, CYMBAL = 35, 38, 47, 42, 49


def detect_drum_fills(notes: Iterable[Sequence[float]], downbeats: Sequence[float], beats_per_bar: int = 4,
                      crash_tol: float = 0.06) -> list[int]:
    """由鼓譜音符找過門小節（回傳 0-based 小節索引）。

    `notes`：[(time, pitch)]，pitch 採 ADTOF 的 5 類 GM 代表音（35 kick / 38 snare / 47 tom / 42 hh / 49 cymbal）。
    規則（15 首實歌：段落前一小節命中 34%，其他小節 6%）：
    小節後半（第 3–4 拍）tom ≥ 2，或（snare ≥ 3 且 hh ≤ 1）；且下一個下拍 `crash_tol` 秒內有 cymbal。
    """
    notes = [(float(t), int(p)) for t, p in notes]
    db = list(downbeats)
    fills = []
    for k in range(len(db) - 1):
        t0, t1 = db[k], db[k + 1]
        half = t0 + (t1 - t0) * (beats_per_bar // 2) / beats_per_bar
        tail = [p for t, p in notes if half <= t < t1 - 0.02]
        tom = tail.count(TOM)
        sn = tail.count(SNARE)
        hh = tail.count(HIHAT)
        crash = any(p == CYMBAL and abs(t - t1) <= crash_tol for t, p in notes)
        if crash and (tom >= 2 or (sn >= 3 and hh <= 1)):
            fills.append(k)
    return fills


# ---------------------------------------------------------------------------
# Chords
# ---------------------------------------------------------------------------

_NOTE = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7,
         "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11, "Cb": 11, "E#": 5, "Fb": 4, "B#": 0}
KEY_NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
_CHORD_RE = re.compile(r"^([A-G][#b]?)(.*)$")


def parse_chord(label: Optional[str]) -> Optional[tuple[int, bool]]:
    """和弦標記 → (根音 pitch class, 是否小三和弦)。支援 `C:maj` / `C:min7`（Harte）與 `Cm7` / `Bbmaj7`。

    無和弦（N、X、N.C.、空字串）回傳 None。
    """
    if not label:
        return None
    s = str(label).strip()
    if s.upper() in ("N", "X", "N.C.", "NC", "N/A"):
        return None
    s = s.split("/")[0]
    if ":" in s:
        root, _, qual = s.partition(":")
        minor = qual.startswith("min") or qual.startswith("dim") or qual.startswith("hdim")
    else:
        m = _CHORD_RE.match(s)
        if not m:
            return None
        root, qual = m.group(1), m.group(2)
        minor = (qual.startswith("m") and not qual.startswith("maj")) or qual.startswith("dim")
    if root not in _NOTE:
        return None
    return _NOTE[root], minor


def arbitrate_chords(primary: Sequence[Optional[str]], secondary: Sequence[Optional[str]],
                     reference: Optional[Sequence[Optional[str]]] = None) -> list[dict]:
    """雙和弦模型逐小節仲裁（15 首實歌：單模型 89.8% → 合併 91.8%）。

    - 同根音：大小調採第二模型（lv-chordia 類模型在大小三度上較準）。
    - 不同根音：只有參考來源（網路譜、第三模型）也同意第二模型時才換根音；
      否則保留主模型，並把第二模型的看法放在 `alt` 讓人工判斷。
    回傳每小節 `{"root", "minor", "source", "alt"}`；root 為 None 表示無和弦。
    """
    out = []
    for i, p in enumerate(primary):
        a = parse_chord(p)
        b = parse_chord(secondary[i]) if i < len(secondary) else None
        r = parse_chord(reference[i]) if reference is not None and i < len(reference) else None
        row = {"root": a[0] if a else None, "minor": a[1] if a else None, "source": "primary", "alt": None}
        if a and b:
            if a[0] == b[0]:
                if a[1] != b[1]:
                    row.update(minor=b[1], source="secondary_quality")
            elif r and r[0] == b[0]:
                row.update(root=b[0], minor=b[1], source="secondary_voted")
            else:
                row["alt"] = {"root": b[0], "minor": b[1]}
        elif b and not a:
            row["alt"] = {"root": b[0], "minor": b[1]}
        out.append(row)
    return out


# 順階和弦樣板：(與主音的音程, 是否小和弦) → 權重；I / IV / V / vi / ii / iii，外加常見借用（III、bVII、II）
_DIATONIC = {(0, False): 1.0, (5, False): 0.9, (7, False): 0.9, (9, True): 0.8, (2, True): 0.7,
             (4, True): 0.5, (4, False): 0.3, (10, False): 0.2, (2, False): 0.2}
_OFF_KEY = -0.3


def track_key_changes(bar_chords: Sequence, window: int = 8, switch_cost: float = 3.0,
                      section_starts: Optional[Sequence[int]] = None, snap_tol: int = 4) -> list[dict]:
    """逐小節追蹤調號（以大調主音表示，關係小調視為同調號），回傳候選轉調點。

    `bar_chords`：每小節一個和弦字串，或該小節內的和弦字串清單（例如半小節換和弦時兩個）。

    方法：每小節的和弦依「是否為該調順階和弦」對 12 個大調打分，取前後 `window` 小節加總，
    再用 Viterbi（換調扣 `switch_cost`）求最平滑路徑。換調點若在 `snap_tol` 小節內有段落起點，
    就對齊到段落起點（實歌中偵測點常落後 2–4 小節）。

    15 首實歌：你的微笑 Gb→Eb→Gb→Eb 三次轉調全部抓到，11 首單一調性歌曲無誤報。
    結果僅為候選，應交人工確認。

    回傳 `[{"bar": 0, "key": "Gb"}, {"bar": 36, "key": "Eb"}, ...]`（bar 為 0-based）。
    """
    n = len(bar_chords)
    if n == 0:
        return []
    raw = np.zeros((n, 12))
    has = np.zeros(n)
    for i, item in enumerate(bar_chords):
        labs = [item] if item is None or isinstance(item, str) else list(item)
        parsed = [c for c in (parse_chord(x) for x in labs) if c]
        if not parsed:
            continue
        has[i] = 1.0
        for c in parsed:
            for key in range(12):
                raw[i, key] += _DIATONIC.get(((c[0] - key) % 12, c[1]), _OFF_KEY) / len(parsed)
    score = np.zeros((n, 12))
    half = window // 2
    for i in range(n):
        lo, hi = max(0, i - half), min(n, i + half)
        d = has[lo:hi].sum()
        if d > 0:
            score[i] = raw[lo:hi].sum(0) / d
    trans = np.full((12, 12), -switch_cost)
    np.fill_diagonal(trans, 0.0)
    dp = score[0].copy()
    back = np.zeros((n, 12), dtype=int)
    for i in range(1, n):
        cand = dp[:, None] + trans
        back[i] = cand.argmax(0)
        dp = cand.max(0) + score[i]
    path = [int(dp.argmax())]
    for i in range(n - 1, 0, -1):
        path.append(int(back[i][path[-1]]))
    path = path[::-1]

    changes = [{"bar": 0, "key": KEY_NAMES[path[0]]}]
    for i in range(1, n):
        if path[i] != path[i - 1]:
            bar = i
            if section_starts:
                near = [s for s in section_starts if abs(s - i) <= snap_tol and s > changes[-1]["bar"]]
                if near:
                    bar = min(near, key=lambda s: abs(s - i))
            changes.append({"bar": bar, "key": KEY_NAMES[path[i]]})
    return changes


def degree_of(chord: Optional[str], key: str) -> Optional[str]:
    """和弦在某大調中的級數（簡譜寫法），例：degree_of("Ebm", "Gb") == "6m"。"""
    c = parse_chord(chord)
    if not c or key not in _NOTE:
        return None
    names = ["1", "1#", "2", "3b", "3", "4", "4#", "5", "6b", "6", "7b", "7"]
    return names[(c[0] - _NOTE[key]) % 12] + ("m" if c[1] else "")


# ---------------------------------------------------------------------------
# Manual overrides
# ---------------------------------------------------------------------------


def apply_band_overrides(sections: Sequence[dict], measure_map: Sequence[dict],
                         overrides: Optional[dict]) -> tuple[list[dict], list[dict]]:
    """套用人工覆寫，回傳 (sections, key_changes)。

    `overrides` 格式（與樂團譜任務的 songs.json 相同）：
    - `sections`: {"小節索引": "標籤"}——同類標籤（去掉結尾數字後相同，例 A1/A2→A）的自動段落會被整組取代。
    - `keys`: [[小節索引, "Eb"], ...]——轉調點。
    小節索引為 0-based，對應 measure_map。
    """
    overrides = overrides or {}
    secs = [dict(s) for s in sections]
    manual = overrides.get("sections") or {}
    if manual and measure_map:
        kinds = {re.sub(r"\d+$", "", v) for v in manual.values()}
        secs = [s for s in secs if re.sub(r"\d+$", "", str(s.get("label", s.get("name", "")))) not in kinds]
        for k, v in manual.items():
            m = measure_map[int(k)]
            secs.append({"label": v, "start_time": float(m.get("start_time", 0.0)), "measure": int(k) + 1,
                         "source": "manual"})
        secs.sort(key=lambda s: float(s.get("start_time", 0.0)))
    keys = [{"bar": int(b), "key": k, "source": "manual"} for b, k in sorted(overrides.get("keys") or [], key=lambda x: int(x[0]))]
    return secs, keys
