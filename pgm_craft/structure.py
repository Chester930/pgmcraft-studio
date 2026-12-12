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


def laplacian_segments(y: np.ndarray, sr: int, bar_edges: Sequence[float], k: int = 5,
                       sub: int = 4, min_bars: int = 2, hop_length: int = 512) -> list[dict]:
    """回傳段落 `[{"bar_start", "bar_end", "start_time", "end_time", "cluster"}]`（bar 為 0-based）。

    `bar_edges`：n+1 個小節邊界（秒）。`k`：分群數（相像段落的種類數）。
    """
    import librosa
    import scipy.ndimage
    import scipy.sparse.csgraph
    from sklearn.cluster import KMeans

    n_bars = len(bar_edges) - 1
    if n_bars < 4:
        return [{"bar_start": 0, "bar_end": max(0, n_bars - 1), "start_time": float(bar_edges[0]),
                 "end_time": float(bar_edges[-1]), "cluster": 0}]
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
    evecs = scipy.ndimage.median_filter(evecs, size=(9, 1))
    cnorm = np.cumsum(evecs ** 2, axis=1) ** 0.5
    k = max(2, min(k, n - 1))
    X = evecs[:, :k] / (cnorm[:, k - 1:k] + 1e-9)
    labels = KMeans(n_clusters=k, n_init=10, random_state=0).fit_predict(X)

    # 每小節取眾數標籤，標籤改變處為邊界
    bar_lab = []
    for b in range(n_bars):
        seg = labels[b * sub:(b + 1) * sub]
        bar_lab.append(int(np.bincount(seg).argmax()) if len(seg) else (bar_lab[-1] if bar_lab else 0))
    starts = [0] + [b for b in range(1, n_bars) if bar_lab[b] != bar_lab[b - 1]]
    # 合併過短段落到前一段
    merged = []
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else n_bars
        if merged and e - s < min_bars:
            continue
        merged.append(s)
    out = []
    for i, s in enumerate(merged):
        e = merged[i + 1] if i + 1 < len(merged) else n_bars
        cl = _mode(bar_lab[s:e])
        out.append({"bar_start": s, "bar_end": e - 1, "start_time": float(bar_edges[s]),
                    "end_time": float(bar_edges[e]), "cluster": cl})
    return out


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
    """若安裝了 All-In-One（Kim & Nam, WASPAA 2023），回傳 `[{"start", "end", "label"}]`；否則 None。"""
    try:
        import allin1  # pyright: ignore[reportMissingImports]
    except Exception:
        return None
    res = allin1.analyze(audio_path)
    return [{"start": float(s.start), "end": float(s.end), "label": str(s.label)} for s in res.segments]
