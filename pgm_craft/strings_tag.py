"""逐小節弦樂分數：對 6 軌分離的 other 分軌（已去掉吉他、鋼琴）跑 PANNs（Cnn14，AudioSet 標籤）。

每小節取 3 秒以上的視窗，分數為弦樂相關類別（Bowed string instrument、String section、Violin、Cello、Orchestra）
的最大值。依檔案 SHA-1 與小節邊界存磁碟快取（與分軌快取同一根目錄）。
需要 `panns_inference` 與模型檔（~/panns_data/Cnn14_mAP=0.431.pth）；沒有時回傳 None，呼叫端略過弦樂判斷。
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Optional, Sequence

import numpy as np

STRING_LABELS = ("Bowed string instrument", "String section", "Violin, fiddle", "Cello", "Orchestra")
SR = 32000
WINDOW_S = 3.0
_TAGGER = None


def _cache_path(wav_path: str, edges: Sequence[float]) -> Optional[str]:
    if os.environ.get("PGM_STEM_CACHE", "1").strip() == "0":
        return None
    from pgm_craft.separator import _file_sha1
    root = os.environ.get("PGM_STEM_CACHE_DIR", os.path.join("cache", "stems"))
    key = hashlib.sha1(json.dumps([round(float(e), 3) for e in edges]).encode()).hexdigest()[:12]
    return os.path.join(root, f"{_file_sha1(wav_path)}_panns_strings_{key}.json")


def bar_windows(y: np.ndarray, sr: int, edges: Sequence[float], window_s: float = WINDOW_S) -> list[np.ndarray]:
    """每小節一段音訊；短於 `window_s` 的小節以小節中點為中心取 `window_s` 秒（不足補零），固定長度。"""
    need = int(window_s * sr)
    out = []
    for a_t, b_t in zip(edges[:-1], edges[1:]):
        a, b = int(a_t * sr), int(b_t * sr)
        if b - a < need:
            c = (a + b) // 2
            a = max(0, c - need // 2)
        seg = y[a:a + need]
        out.append(np.pad(seg, (0, need - len(seg))) if len(seg) < need else seg)
    return out


def _tagger():
    global _TAGGER
    if _TAGGER is None:
        from panns_inference import AudioTagging
        _TAGGER = AudioTagging(checkpoint_path=None, device="cpu")
    return _TAGGER


def panns_strings_scores(wav_path: str, edges: Sequence[float]) -> Optional[list[float]]:
    """回傳每小節弦樂分數；PANNs 不可用或重型模型關閉時回傳 None。"""
    if not wav_path or not os.path.exists(wav_path) or len(edges) < 2:
        return None
    cache = _cache_path(wav_path, edges)
    if cache and os.path.exists(cache):
        with open(cache, encoding="utf-8") as f:
            return json.load(f)["strings"]
    from pgm_craft.runtime_flags import ensure_heavy_models_allowed
    try:
        ensure_heavy_models_allowed("PANNs")
        from panns_inference import labels
        at = _tagger()
    except Exception as exc:  # 未安裝、模型檔缺、或測試關閉重型模型
        print(f"[PANNs strings] 略過：{exc}")
        return None
    import librosa
    y, _ = librosa.load(wav_path, sr=SR, mono=True)
    idx = [labels.index(n) for n in STRING_LABELS]
    wins = bar_windows(y, SR, edges)
    scores: list[float] = []
    for s in range(0, len(wins), 8):
        clip, _ = at.inference(np.stack(wins[s:s + 8]))
        scores += [round(float(np.max(row[idx])), 4) for row in clip]
    if cache:
        try:
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            with open(cache, "w", encoding="utf-8") as f:
                json.dump({"strings": scores}, f)
        except OSError as exc:
            print(f"[PANNs strings] 快取寫入失敗（不影響結果）：{exc}")
    return scores
