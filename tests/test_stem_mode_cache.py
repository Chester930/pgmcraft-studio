"""分軌模式（fast／quality）與跨節點、磁碟分軌快取。測試中 PGM_DISABLE_HEAVY_MODELS=1，未命中快取就會拋錯。"""

import os
import tempfile

import numpy as np
import soundfile as sf

from pgm_craft import separator as sep_mod
from pgm_craft.separator import CascadedStemSeparator


def _wav(path, seed=0, sr=22050):
    sf.write(path, 0.1 * np.random.default_rng(seed).standard_normal(sr).astype(np.float32), sr)
    return path


def test_stem_mode_and_model(monkeypatch):
    monkeypatch.delenv("PGM_STEM_MODE", raising=False)
    assert sep_mod.stem_mode() == "fast" and sep_mod.four_stem_model() == "htdemucs"
    monkeypatch.setenv("PGM_STEM_MODE", "quality")
    assert sep_mod.stem_mode() == "quality" and sep_mod.four_stem_model() == "htdemucs_ft"


def test_resolve_source_follows_residual_chain_only_in_fast_mode(monkeypatch):
    monkeypatch.setattr(sep_mod, "_DERIVED_FROM", {})
    sep_mod._register_derived("/x/inst.wav", "/x/mix.wav")
    sep_mod._register_derived("/x/no_drums.wav", "/x/mix.wav")
    monkeypatch.setenv("PGM_STEM_MODE", "fast")
    assert sep_mod._resolve_source("/x/no_drums.wav") == os.path.abspath("/x/mix.wav")
    monkeypatch.setenv("PGM_STEM_MODE", "quality")
    assert sep_mod._resolve_source("/x/no_drums.wav") == "/x/no_drums.wav"


def test_shared_cache_copies_stems_into_each_output_dir(monkeypatch):
    monkeypatch.setattr(sep_mod, "_SHARED_DEMUCS_CACHE", {})
    with tempfile.TemporaryDirectory() as d:
        mix = _wav(os.path.join(d, "mix.wav"))
        first = os.path.join(d, "vocals_dir")
        os.makedirs(first)
        stems = {k: _wav(os.path.join(first, f"{k}.wav"), i + 1) for i, k in enumerate(["vocals", "drums", "bass", "other"])}
        key = (os.path.abspath(mix), os.path.getsize(mix), "htdemucs")
        sep_mod._SHARED_DEMUCS_CACHE[key] = stems
        out = os.path.join(d, "drums_dir")
        got = CascadedStemSeparator()._demucs_separate(mix, out, "htdemucs", {"drums", "bass"})
        assert set(got) == {"drums", "bass"}
        assert all(os.path.dirname(p) == out and os.path.exists(p) for p in got.values())


def test_disk_cache_hit_skips_model(monkeypatch):
    monkeypatch.setattr(sep_mod, "_SHARED_DEMUCS_CACHE", {})
    with tempfile.TemporaryDirectory() as d:
        monkeypatch.setenv("PGM_STEM_CACHE_DIR", os.path.join(d, "cache"))
        mix = _wav(os.path.join(d, "mix.wav"))
        cdir = sep_mod._stem_cache_dir(mix, "htdemucs")
        os.makedirs(cdir)
        for i, k in enumerate(["vocals", "drums", "bass", "other"]):
            _wav(os.path.join(cdir, f"{k}.wav"), i + 1)
        got = CascadedStemSeparator()._demucs_separate(mix, os.path.join(d, "out"), "htdemucs", {"vocals"})
        assert os.path.exists(got["vocals"])


def test_fast_mode_drums_step_reuses_vocal_step_stems(monkeypatch):
    """fast：人聲步驟分一次後，鼓步驟收到 instrumental 也命中同一份分軌，不再推論。"""
    monkeypatch.setenv("PGM_STEM_MODE", "fast")
    monkeypatch.setattr(sep_mod, "_SHARED_DEMUCS_CACHE", {})
    monkeypatch.setattr(sep_mod, "_DERIVED_FROM", {})
    with tempfile.TemporaryDirectory() as d:
        monkeypatch.setenv("PGM_STEM_CACHE_DIR", os.path.join(d, "cache"))
        mix = _wav(os.path.join(d, "mix.wav"))
        cdir = sep_mod._stem_cache_dir(mix, "htdemucs")
        os.makedirs(cdir)
        for i, k in enumerate(["vocals", "drums", "bass", "other"]):
            _wav(os.path.join(cdir, f"{k}.wav"), i + 1)
        s = CascadedStemSeparator()
        _, inst = s.separate_vocals(mix, os.path.join(d, "vocals"))
        drums, no_drums = CascadedStemSeparator().separate_drums(inst, os.path.join(d, "drums"))
        bass, _ = CascadedStemSeparator().separate_bass(no_drums, os.path.join(d, "bass"))
        ref = sf.read(os.path.join(cdir, "drums.wav"))[0]
        assert np.allclose(sf.read(drums)[0], ref)
        assert np.allclose(sf.read(bass)[0], sf.read(os.path.join(cdir, "bass.wav"))[0])


def test_fast_mode_nodes_reuse_stems_after_vocals_node_moves_instrumental(monkeypatch):
    """實際節點：SeparateVocalsNode 會把 instrumental 搬到 stems/ 根目錄；鼓、貝斯節點仍須命中同一份分軌。"""
    from pgm_craft.workflow.nodes import Blackboard, NodeStatus
    from pgm_craft.workflow.stem_separation_bt import SeparateBassNode, SeparateDrumsNode, SeparateVocalsNode
    monkeypatch.setenv("PGM_STEM_MODE", "fast")
    monkeypatch.setattr(sep_mod, "_SHARED_DEMUCS_CACHE", {})
    monkeypatch.setattr(sep_mod, "_DERIVED_FROM", {})
    with tempfile.TemporaryDirectory() as d:
        monkeypatch.setenv("PGM_STEM_CACHE_DIR", os.path.join(d, "cache"))
        mix = _wav(os.path.join(d, "mix.wav"))
        cdir = sep_mod._stem_cache_dir(mix, "htdemucs")
        os.makedirs(cdir)
        for i, k in enumerate(["vocals", "drums", "bass", "other"]):
            _wav(os.path.join(cdir, f"{k}.wav"), i + 1)
        bb = Blackboard()
        bb.set_val("audio_path", mix)
        bb.set_val("stems_dir", os.path.join(d, "stems"))
        for node in (SeparateVocalsNode(), SeparateDrumsNode(), SeparateBassNode()):
            assert node.run(bb) == NodeStatus.SUCCESS
        assert np.allclose(sf.read(bb["stems"]["drums"])[0], sf.read(os.path.join(cdir, "drums.wav"))[0])
        assert np.allclose(sf.read(bb["stems"]["bass"])[0], sf.read(os.path.join(cdir, "bass.wav"))[0])
