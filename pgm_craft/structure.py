"""
樂曲段落結構分析（不需深度學習模型的版本）。

方法：Laplacian 頻譜分群結構分割（McFee & Ellis, "Analyzing Song Structure with Spectral
Clustering", ISMIR 2014；librosa 官方範例）。以小節格線（每小節細分 4 格）同步 CQT 與 MFCC，
建立重複性矩陣（recurrence）與時間連續性（path）合成的圖，取 Laplacian 特徵向量做 k-means，
分群標籤改變處即為段落邊界，最後對齊到小節起點、合併過短段落。

段落標籤只能表示「哪些段落相像」（A / B / C…），無法判斷 verse / chorus；
需要功能標籤時應優先使用 All-In-One（`allin1`）等模型。
"""

from __future__ import annotations

from typing import Optional, Sequence

import numpy as np


def _grid_from_edges(edges: Sequence[float], sub: int = 4) -> np.ndarray:
    pts = []
    for a, b in zip(edges[:-1], edges[1:]):
        pts.extend(a + (b - a) * np.arange(sub) / sub)
    pts.append(edges[-1])
    return np.asarray(pts)


def _laplacian_embedding(y: np.ndarray, sr: int, bar_edges: Sequence[float], sub: int = 4,
                         hop_length: int = 512) -> np.ndarray:
    """McFee & Ellis (2014) 的 Laplacian 結構嵌入：回傳 [子拍數, 特徵向量數] 的 eigenvectors（已沿時間中值濾波）。"""
    import librosa
    import scipy.ndimage
    import scipy.sparse.csgraph

    grid = _grid_from_edges(bar_edges, sub)
    frames = librosa.time_to_frames(grid, sr=sr, hop_length=hop_length)

    cqt = librosa.amplitude_to_db(np.abs(librosa.cqt(y=y, sr=sr, hop_length=hop_length,
                                                     bins_per_octave=36, n_bins=7 * 36)), ref=np.max)
    n_frames = cqt.shape[1]
    frames = np.clip(frames, 0, n_frames - 1)
    csync = librosa.util.sync(cqt, frames, aggregate=np.median)
    mfcc = librosa.feature.mfcc(y=y, sr=sr, hop_length=hop_length)
    msync = librosa.util.sync(mfcc, np.clip(frames, 0, mfcc.shape[1] - 1))
    n = min(csync.shape[1], msync.shape[1])
    csync, msync = csync[:, :n], msync[:, :n]

    R = librosa.segment.recurrence_matrix(csync, width=3, mode="affinity", sym=True)
    Rf = librosa.segment.timelag_filter(scipy.ndimage.median_filter)(R, size=(1, 7))
    path_d = np.sum(np.diff(msync, axis=1) ** 2, axis=0)
    sigma = np.median(path_d) or 1.0
    path_sim = np.exp(-path_d / sigma)
    R_path = np.diag(path_sim, k=1) + np.diag(path_sim, k=-1)
    deg_path = np.sum(R_path, axis=1)
    deg_rec = np.sum(Rf, axis=1)
    mu = deg_path.dot(deg_path + deg_rec) / (np.sum((deg_path + deg_rec) ** 2) or 1.0)
    A = mu * Rf + (1 - mu) * R_path

    L = scipy.sparse.csgraph.laplacian(A, normed=True)
    _, evecs = np.linalg.eigh(L)
    return scipy.ndimage.median_filter(evecs, size=(9, 1))


def _bar_labels(evecs: np.ndarray, n_bars: int, k: int, sub: int = 4) -> list[int]:
    """以前 k 個特徵向量做 KMeans，每小節取眾數群號。"""
    from sklearn.cluster import KMeans

    n = evecs.shape[0]
    k = max(2, min(k, n - 1))
    cnorm = np.cumsum(evecs[:, :k] ** 2, axis=1) ** 0.5
    X = evecs[:, :k] / (cnorm[:, k - 1:k] + 1e-9)
    labels = KMeans(n_clusters=k, n_init=10, random_state=0).fit_predict(X)
    bar_lab: list[int] = []
    for b in range(n_bars):
        seg = labels[b * sub:(b + 1) * sub]
        bar_lab.append(int(np.bincount(seg).argmax()) if len(seg) else (bar_lab[-1] if bar_lab else 0))
    return bar_lab


def _starts_from_labels(bar_lab: Sequence[int], n_bars: int, min_bars: int) -> list[int]:
    """群號改變處為段落起點；短於 min_bars 的段落併入前一段。"""
    starts = [0] + [b for b in range(1, n_bars) if bar_lab[b] != bar_lab[b - 1]]
    merged: list[int] = []
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else n_bars
        if merged and e - s < min_bars:
            continue
        merged.append(s)
    return merged


def _segments_out(starts: Sequence[int], bar_lab: Sequence[int], bar_edges: Sequence[float], n_bars: int) -> list[dict]:
    out = []
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else n_bars
        out.append({"bar_start": int(s), "bar_end": int(e - 1), "start_time": float(bar_edges[s]),
                    "end_time": float(bar_edges[e]), "cluster": _mode(bar_lab[s:e])})
    return out


def _single_segment(bar_edges: Sequence[float], n_bars: int) -> list[dict]:
    return [{"bar_start": 0, "bar_end": max(0, n_bars - 1), "start_time": float(bar_edges[0]),
             "end_time": float(bar_edges[-1]), "cluster": 0}]


def laplacian_segments(y: np.ndarray, sr: int, bar_edges: Sequence[float], k: int = 5,
                       sub: int = 4, min_bars: int = 2, hop_length: int = 512) -> list[dict]:
    """回傳段落 `[{"bar_start", "bar_end", "start_time", "end_time", "cluster"}]`（bar 為 0-based）。

    `bar_edges`：n+1 個小節邊界（秒）。`k`：分群數（相像段落的種類數）。
    """
    n_bars = len(bar_edges) - 1
    if n_bars < 4:
        return _single_segment(bar_edges, n_bars)
    evecs = _laplacian_embedding(y, sr, bar_edges, sub, hop_length)
    bar_lab = _bar_labels(evecs, n_bars, k, sub)
    return _segments_out(_starts_from_labels(bar_lab, n_bars, min_bars), bar_lab, bar_edges, n_bars)


def laplacian_segments_vote(y: np.ndarray, sr: int, bar_edges: Sequence[float],
                            ks: Sequence[int] = (4, 5, 6, 7, 8, 10), need: float = 0.4,
                            min_bars: int = 4, name_k: int = 6, sub: int = 4,
                            hop_length: int = 512) -> list[dict]:
    """多個分群數各切一次，取多數同意的邊界（2026-12-13）。

    固定 k 時，段落種類少的歌會被切太碎、種類多的歌切太少；改為 `ks` 各切一次，每個邊界給該小節 1 票、
    相鄰小節 1/2 票，平均票數 ≥ `need` 的小節依票數高低選為起點（彼此至少 `min_bars` 小節）。
    群號（段落命名用）取 `name_k` 的分群結果。

    六首實歌（以樂團譜草稿段落為參照）：±1 小節 F 0.626→0.663、±0 小節 F 0.358→0.410。
    """
    n_bars = len(bar_edges) - 1
    if n_bars < 4:
        return _single_segment(bar_edges, n_bars)
    evecs = _laplacian_embedding(y, sr, bar_edges, sub, hop_length)
    votes = np.zeros(n_bars)
    labels_by_k = {}
    for k in ks:
        bar_lab = _bar_labels(evecs, n_bars, k, sub)
        labels_by_k[k] = bar_lab
        for b in _starts_from_labels(bar_lab, n_bars, min_bars):
            votes[b] += 1.0
            if b - 1 >= 0:
                votes[b - 1] += 0.5
            if b + 1 < n_bars:
                votes[b + 1] += 0.5
    votes /= max(1, len(ks))
    chosen = [0]
    for b in np.argsort(-votes, kind="stable"):
        b = int(b)
        if b == 0 or votes[b] < need:
            continue
        if all(abs(b - c) >= min_bars for c in chosen):
            chosen.append(b)
    chosen.sort()
    bar_lab = labels_by_k.get(name_k) or _bar_labels(evecs, n_bars, name_k, sub)
    return _segments_out(chosen, bar_lab, bar_edges, n_bars)


def _mode(values: Sequence[int]) -> int:
    return int(np.bincount(np.asarray(values, dtype=int)).argmax()) if len(values) else 0


def name_segments(segments: Sequence[dict]) -> list[dict]:
    """依分群給樂團譜式名稱：第一次出現的群為 A，依序 B、C…；同群重複出現加編號（A1、A2）。"""
    letters, count, out = {}, {}, []
    for seg in segments:
        cl = seg["cluster"]
        if cl not in letters:
            letters[cl] = chr(ord("A") + len(letters))
        count[cl] = count.get(cl, 0) + 1
        out.append(dict(seg, label=f"{letters[cl]}{count[cl]}"))
    return out


def fixed_ratio_sections(n_bars: int) -> list[int]:
    """舊版 SectionStructureNode 的固定比例切法（僅供比較）：回傳段落起點小節（0-based）。"""
    if n_bars < 4:
        return [0]
    intro_end = max(2, int(n_bars * 0.15))
    verse_end = intro_end + max(2, int(n_bars * 0.35))
    chorus_end = verse_end + max(2, int(n_bars * 0.35))
    return [0] + [x - 1 for x in (intro_end, verse_end, chorus_end) if x < n_bars]


def allin1_sections(audio_path: str) -> Optional[list[dict]]:
    """All-In-One（Kim & Nam, WASPAA 2023）段落：`[{"start", "end", "label"}]`；不可用時回傳 None。

    依序嘗試：
    1. 本機已安裝 `allin1`（Linux）。
    2. 環境變數 `PGM_ALLIN1_DOCKER` 指定的 Docker 映像（Windows 用；須明確開啟，因為會多用 3–4 GB
       記憶體，且與 WSL 內其他服務共用上限）。結果依音檔 SHA-1 快取於 `PGM_ALLIN1_CACHE_DIR`
       （預設 `~/.cache/pgm_craft/allin1`）。

    2026-12-13 以使用者手寫譜 5 首為答案：±1 小節 F 0.85（PGM 投票版 0.75）。
    """
    try:
        import allin1  # pyright: ignore[reportMissingImports]
    except Exception:
        return _allin1_docker_sections(audio_path)
    res = allin1.analyze(audio_path)
    return [{"start": float(s.start), "end": float(s.end), "label": str(s.label)} for s in res.segments]


_ALLIN1_DOCKER_SCRIPT = (
    "import allin1, json, sys\n"
    "r = allin1.analyze('/a/audio.wav', demix_dir='/o/demix', spec_dir='/o/spec')\n"
    "json.dump({'segments': [{'start': float(s.start), 'end': float(s.end), 'label': str(s.label)}"
    " for s in r.segments]}, open('/o/segments.json', 'w'))\n"
)


def _file_sha1(path: str) -> str:
    import hashlib
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _allin1_docker_sections(audio_path: str, timeout: int = 1800) -> Optional[list[dict]]:
    """以 Docker 映像執行 All-In-One；未設定 `PGM_ALLIN1_DOCKER`、找不到 docker 或執行失敗時回傳 None。"""
    import json
    import os
    import shutil
    import subprocess
    import tempfile

    image = os.environ.get("PGM_ALLIN1_DOCKER", "").strip()
    if not image or not os.path.exists(audio_path):
        return None
    cache_dir = os.environ.get("PGM_ALLIN1_CACHE_DIR") or os.path.join(
        os.path.expanduser("~"), ".cache", "pgm_craft", "allin1")
    try:
        key = _file_sha1(audio_path)
    except OSError:
        return None
    cache = os.path.join(cache_dir, f"{key}.json")
    if os.path.exists(cache):
        try:
            with open(cache, encoding="utf-8") as f:
                return json.load(f)["segments"]
        except (OSError, ValueError, KeyError):
            pass
    docker = shutil.which("docker")
    if not docker:
        return None
    with tempfile.TemporaryDirectory(prefix="pgm_allin1_") as work:
        in_dir, out_dir = os.path.join(work, "a"), os.path.join(work, "o")
        os.makedirs(in_dir)
        os.makedirs(out_dir)
        # 容器內一律用 ASCII 檔名，避免中文路徑在掛載後出錯
        shutil.copyfile(audio_path, os.path.join(in_dir, "audio.wav"))
        cmd = [docker, "run", "--rm", "-v", f"{in_dir}:/a:ro", "-v", f"{out_dir}:/o", image,
               "python", "-c", _ALLIN1_DOCKER_SCRIPT]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"[allin1] Docker 執行失敗：{exc}")
            return None
        result = os.path.join(out_dir, "segments.json")
        if proc.returncode != 0 or not os.path.exists(result):
            print(f"[allin1] Docker 回傳 {proc.returncode}：{(proc.stderr or '')[-300:]}")
            return None
        with open(result, encoding="utf-8") as f:
            data = json.load(f)
    os.makedirs(cache_dir, exist_ok=True)
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return data["segments"]
