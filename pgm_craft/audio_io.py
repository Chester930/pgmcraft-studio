"""
共用音訊載入：與 `librosa.load` 相同介面，加上行程內 LRU 快取。

同一首歌在不同節點常以相同參數反覆解碼（例如 22050 Hz 單聲道），這裡只解碼一次。
- 快取鍵：絕對路徑、檔案 mtime 與大小、sr、mono、offset、duration 與其他關鍵字參數；檔案變動即失效。
- 回傳陣列的複本，呼叫端就地修改不會影響快取。
- 上限由環境變數 `PGM_AUDIO_CACHE_MB` 控制（預設 512）；設為 0 即停用快取。
- 非字串路徑（file-like 物件）不快取，直接轉給 librosa。
"""

from __future__ import annotations

import os
import threading
from collections import OrderedDict

_CACHE: "OrderedDict[tuple, tuple]" = OrderedDict()
_CACHE_BYTES = 0
_LOCK = threading.Lock()
_STATS = {"hits": 0, "misses": 0}


def _limit_bytes() -> int:
    try:
        return int(float(os.environ.get("PGM_AUDIO_CACHE_MB", "512")) * 1024 * 1024)
    except ValueError:
        return 512 * 1024 * 1024


def _key(path, sr, mono, offset, duration, kwargs):
    if not isinstance(path, (str, os.PathLike)):
        return None
    p = os.path.abspath(os.fspath(path))
    try:
        st = os.stat(p)
    except OSError:
        return None
    return (p, st.st_mtime_ns, st.st_size, sr, bool(mono), float(offset or 0.0),
            None if duration is None else float(duration), tuple(sorted(kwargs.items())))


def load_audio(path, sr=22050, mono=True, offset=0.0, duration=None, **kwargs):
    """`librosa.load` 的快取版；回傳 `(y, sr)`。"""
    import librosa

    limit = _limit_bytes()
    key = _key(path, sr, mono, offset, duration, kwargs) if limit > 0 else None
    if key is not None:
        with _LOCK:
            hit = _CACHE.get(key)
            if hit is not None:
                _CACHE.move_to_end(key)
                _STATS["hits"] += 1
                return hit[0].copy(), hit[1]
    y, out_sr = librosa.load(path, sr=sr, mono=mono, offset=offset, duration=duration, **kwargs)
    if key is None:
        return y, out_sr
    global _CACHE_BYTES
    with _LOCK:
        _STATS["misses"] += 1
        if y.nbytes <= limit and key not in _CACHE:
            _CACHE[key] = (y.copy(), out_sr)
            _CACHE_BYTES += y.nbytes
            while _CACHE_BYTES > limit and _CACHE:
                _, (old, _) = _CACHE.popitem(last=False)
                _CACHE_BYTES -= old.nbytes
    return y, out_sr


def clear_audio_cache() -> None:
    global _CACHE_BYTES
    with _LOCK:
        _CACHE.clear()
        _CACHE_BYTES = 0
        _STATS["hits"] = _STATS["misses"] = 0


def audio_cache_stats() -> dict:
    with _LOCK:
        return {"entries": len(_CACHE), "bytes": _CACHE_BYTES, **_STATS}
