"""以 Beat This 的小節第一拍校正拍號相位（2026-12-12）。

背景：PGMCraft 自己追出的拍子時間準（對 Beat This 小節第一拍 98% 在 ±70 ms 內），但「哪一拍是第 1 拍」
會隨段落跳動 0–3 拍，小節線錯位後逐小節和弦、段落起點都跟著錯。這裡只改拍號，不動拍子時間。

Beat This：Foscarin et al., "Beat this! Accurate beat tracking without DBN postprocessing", ISMIR 2024；
套件 `beat-this`（PyPI），模型 `final0`，CPU、dbn=False（與樂團譜工具相同設定）。
"""

from __future__ import annotations

import json
import os
from typing import Optional, Sequence, Tuple

import numpy as np

DEFAULT_TOLERANCE_S = 0.07


def relabel_beats(
    beat_times: Sequence[float],
    labels: Sequence[int],
    downbeats: Sequence[float],
    tol: float = DEFAULT_TOLERANCE_S,
) -> Tuple[np.ndarray, dict]:
    """依外部小節第一拍重新標拍號。

    與某個外部第一拍相距 ≤ tol 的拍標為 1，其餘從前一個第 1 拍往後數；第一個對上的第 1 拍之前，
    依拍號往回數。拍號取相鄰兩個對上的第 1 拍之間拍數的中位數（2–12，預設 4）。
    """
    t = np.asarray(beat_times, dtype=float)
    orig = np.asarray(labels, dtype=int)
    db = np.sort(np.asarray(downbeats, dtype=float).reshape(-1))
    report = {"status": "NOOP", "matched_downbeats": 0, "external_downbeats": int(len(db)),
              "meter": None, "changed_labels": 0}
    if len(t) == 0 or len(db) == 0:
        return orig.copy(), report

    is_db = np.zeros(len(t), dtype=bool)
    for x in db:
        j = int(np.argmin(np.abs(t - x)))
        if abs(t[j] - x) <= tol:
            is_db[j] = True
    idx = np.flatnonzero(is_db)
    report["matched_downbeats"] = int(len(idx))
    if len(idx) == 0:
        return orig.copy(), report

    spans = np.diff(idx)
    meter = int(np.clip(int(round(float(np.median(spans)))), 2, 12)) if len(spans) else 4
    report["meter"] = meter

    out = np.zeros(len(t), dtype=int)
    first = int(idx[0])
    for k in range(first - 1, -1, -1):                     # 往回數
        out[k] = ((-(first - k)) % meter) + 1
    count = 0
    for i in range(first, len(t)):
        if is_db[i]:
            count = 1
        else:
            count += 1
        out[i] = count
    report["status"] = "APPLIED"
    report["changed_labels"] = int(np.sum(out != orig[: len(out)])) if len(orig) == len(out) else int(len(out))
    return out, report


def detect_downbeats(audio_path: str) -> np.ndarray:
    """以 Beat This 偵測小節第一拍（秒）。依檔案內容 SHA-1 存磁碟快取（與分軌快取同一根目錄）。"""
    from pgm_craft.runtime_flags import ensure_heavy_models_allowed
    ensure_heavy_models_allowed("Beat This")

    cache_file: Optional[str] = None
    if os.environ.get("PGM_STEM_CACHE", "1").strip() != "0":
        from pgm_craft.separator import _file_sha1
        root = os.environ.get("PGM_STEM_CACHE_DIR", os.path.join("cache", "stems"))
        cache_file = os.path.join(os.path.dirname(os.path.abspath(root)) if root else "cache",
                                  "beat_this", f"{_file_sha1(audio_path)}_final0.json")
        if os.path.exists(cache_file):
            with open(cache_file, encoding="utf-8") as f:
                return np.asarray(json.load(f)["downbeats"], dtype=float)

    from beat_this.inference import File2Beats
    f2b = File2Beats(checkpoint_path="final0", device="cpu", dbn=False)
    beats, downbeats = f2b(audio_path)
    downbeats = np.asarray(downbeats, dtype=float)
    if cache_file:
        try:
            os.makedirs(os.path.dirname(cache_file), exist_ok=True)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump({"beats": [float(x) for x in beats], "downbeats": [float(x) for x in downbeats]}, f)
        except OSError:
            pass
    return downbeats
