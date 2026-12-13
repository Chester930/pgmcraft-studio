"""laplacian_segments_vote：多分群數投票切段落（2026-12-13）。"""
import numpy as np
import pytest

pytest.importorskip("sklearn")
pytest.importorskip("librosa")

from pgm_craft import structure as st

SR = 22050
BAR = 2.0


def _abab(n_bars_each=8, parts="ABAB"):
    tones = {"A": [220.0, 277.2, 329.6], "B": [196.0, 246.9, 293.7, 392.0]}
    t = np.arange(int(n_bars_each * BAR * SR)) / SR
    chunks = []
    for p in parts:
        sig = sum(np.sin(2 * np.pi * f * t) for f in tones[p])
        if p == "B":
            sig = sig + 0.5 * np.sign(np.sin(2 * np.pi * 2.0 * t))   # B 段加上節奏性方波，音色不同
        chunks.append(sig / 4)
    y = np.concatenate(chunks).astype(float)
    edges = np.arange(0, len(parts) * n_bars_each + 1) * BAR
    return y, edges


def test_vote_finds_section_boundaries():
    y, edges = _abab()
    segs = st.laplacian_segments_vote(y, SR, edges, min_bars=4)
    starts = [s["bar_start"] for s in segs]
    for b in (8, 16, 24):
        assert any(abs(b - s) <= 1 for s in starts), starts
    assert len(starts) <= 6
    assert segs[0]["start_time"] == 0.0 and segs[-1]["end_time"] == edges[-1]


def test_vote_short_input_single_segment():
    segs = st.laplacian_segments_vote(np.zeros(SR * 4), SR, [0.0, 2.0, 4.0])
    assert len(segs) == 1


def test_single_k_api_unchanged():
    y, edges = _abab()
    segs = st.laplacian_segments(y, SR, edges, k=2, min_bars=4)
    assert {"bar_start", "bar_end", "start_time", "end_time", "cluster"} <= set(segs[0])
