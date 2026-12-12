"""lv-chordia 和弦辨識接入（2026-12-12）。

原本的 `MusicAnalyzer.analyze_chords` 是逐小節平均 chroma 再比對固定範本，沒有訓練過的模型；
樂團譜工具以 lv-chordia 對參考譜根音一致約 86–91%。這裡把它的輸出換成 PGMCraft 內部和弦名
（`C`、`Am`、`G7`、`Fmaj7`、`Dm7`、`Csus4`…），交給後面的 GridConstrainedChordNode 對齊小節。

lv-chordia：Jiang et al., "Large-Vocabulary Chord Transcription via Chord Structure Decomposition",
ISMIR 2019；套件 `lv-chordia`（github.com/openmirlab/lv-chordia），chord_dict_name="submission"
（與樂團譜工具相同設定）。
"""

from __future__ import annotations

import json
import os
from typing import List, Optional

_EXACT = {
    "maj": "", "min": "m", "7": "7", "maj7": "maj7", "min7": "m7", "sus4": "sus4", "sus2": "sus2",
    "dim": "dim", "aug": "aug", "hdim7": "m7b5", "dim7": "dim7", "maj6": "6", "min6": "m6",
    "minmaj7": "m", "5": "", "1": "",
}


def harte_to_name(label: Optional[str]) -> str:
    """Harte 和弦標記（`F:maj`、`Bb:min7`、`E:min/b3`、`N`）→ PGMCraft 和弦名（`F`、`Bbm7`、`Em`、`N/A`）。

    轉位（/低音）捨去；PGMCraft 不支援的延伸和弦退回同性質的基本型（9/11/13 → 7、min9 → m）。
    """
    if not label:
        return "N/A"
    s = str(label).strip()
    if s.upper() in ("N", "X", "N.C.", "N/A"):
        return "N/A"
    root, _, qual = s.partition(":")
    qual = qual.split("/")[0].split("(")[0].strip() or "maj"
    if qual in _EXACT:
        return root + _EXACT[qual]
    if qual.startswith("min"):
        return root + "m"
    if qual.startswith("maj"):
        return root + ("maj7" if "7" in qual else "")
    if qual[:1].isdigit():               # 9、11、13：屬七延伸
        return root + "7"
    return root


def segments_to_progression(segments: List[dict]) -> List[dict]:
    """lv-chordia 段落 → PGMCraft chord_progression（原始段落，尚未對齊小節）。"""
    out = []
    for i, seg in enumerate(segments):
        out.append({
            "start_time": round(float(seg["start_time"]), 3),
            "end_time": round(float(seg["end_time"]), 3),
            "chord": harte_to_name(seg.get("chord")),
            "source": "lv-chordia",
            "harte": seg.get("chord"),
            "measure": i + 1,
        })
    return out


def recognize(audio_path: str) -> List[dict]:
    """以 lv-chordia 辨識和弦，回傳原始段落；依檔案 SHA-1 存磁碟快取（與分軌快取同一根目錄）。"""
    from pgm_craft.runtime_flags import ensure_heavy_models_allowed
    ensure_heavy_models_allowed("lv-chordia")

    cache_file: Optional[str] = None
    if os.environ.get("PGM_STEM_CACHE", "1").strip() != "0":
        from pgm_craft.separator import _file_sha1
        root = os.environ.get("PGM_STEM_CACHE_DIR", os.path.join("cache", "stems"))
        cache_file = os.path.join(os.path.dirname(os.path.abspath(root)), "lv_chordia",
                                  f"{_file_sha1(audio_path)}_submission.json")
        if os.path.exists(cache_file):
            with open(cache_file, encoding="utf-8") as f:
                return json.load(f)

    from lv_chordia.chord_recognition import chord_recognition
    segments = chord_recognition(audio_path=audio_path, chord_dict_name="submission")
    segments = [{"start_time": float(s["start_time"]), "end_time": float(s["end_time"]),
                 "chord": str(s["chord"])} for s in segments]
    if cache_file:
        try:
            os.makedirs(os.path.dirname(cache_file), exist_ok=True)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(segments, f)
        except OSError:
            pass
    return segments
