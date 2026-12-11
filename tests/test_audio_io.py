"""Tests for pgm_craft.audio_io 共用音訊載入快取。"""

import os
import tempfile

import numpy as np
import soundfile as sf

from pgm_craft import audio_io


def _wav(d, name="a.wav", freq=440.0, sr=22050):
    p = os.path.join(d, name)
    sf.write(p, 0.1 * np.sin(2 * np.pi * freq * np.arange(sr) / sr), sr)
    return p


def test_cache_hit_returns_equal_independent_copy():
    audio_io.clear_audio_cache()
    with tempfile.TemporaryDirectory() as d:
        p = _wav(d)
        y1, sr1 = audio_io.load_audio(p, sr=22050, mono=True)
        y1[:] = 0.0                                   # 呼叫端就地修改不得污染快取
        y2, sr2 = audio_io.load_audio(p, sr=22050, mono=True)
        assert sr1 == sr2 == 22050
        assert np.abs(y2).max() > 0.05
        st = audio_io.audio_cache_stats()
        assert st["hits"] == 1 and st["misses"] == 1


def test_different_params_and_file_change_miss():
    audio_io.clear_audio_cache()
    with tempfile.TemporaryDirectory() as d:
        p = _wav(d)
        audio_io.load_audio(p, sr=22050)
        _, sr = audio_io.load_audio(p, sr=11025)
        assert sr == 11025
        st = os.stat(p)
        _wav(d, freq=880.0)
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
        audio_io.load_audio(p, sr=22050)
        assert audio_io.audio_cache_stats()["misses"] == 3


def test_cache_disabled_by_env(monkeypatch):
    audio_io.clear_audio_cache()
    monkeypatch.setenv("PGM_AUDIO_CACHE_MB", "0")
    with tempfile.TemporaryDirectory() as d:
        p = _wav(d)
        audio_io.load_audio(p)
        audio_io.load_audio(p)
        assert audio_io.audio_cache_stats()["entries"] == 0
