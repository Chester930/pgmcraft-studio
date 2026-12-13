"""弦樂進出：band_chart.strings_activity、strings_tag 快取與降級、InstrumentPresenceNode 的 6 軌＋弦樂疊加。"""
import json
import os

import numpy as np
import soundfile as sf

from pgm_craft import band_chart as bc
from pgm_craft import strings_tag
from pgm_craft.workflow import audio_nodes
from pgm_craft.workflow.audio_nodes import InstrumentPresenceNode
from pgm_craft.workflow.nodes import Blackboard


def test_strings_activity_needs_other_active_and_score():
    active = [True] * 12
    scores = [0.0] * 4 + [0.3] * 8
    act = bc.strings_activity(active, scores)
    assert not any(act[:3]) and all(act[6:])
    # other 無聲時不算弦樂
    assert not any(bc.strings_activity([False] * 12, scores))


def test_strings_activity_smooths_isolated_spikes():
    scores = [0.0] * 5 + [0.9] + [0.0] * 6
    assert not any(bc.strings_activity([True] * 12, scores))


def test_bar_windows_fixed_length():
    sr = 1000
    y = np.ones(10 * sr)
    wins = strings_tag.bar_windows(y, sr, [0.0, 1.0, 6.0, 9.5], window_s=3.0)
    assert [len(w) for w in wins] == [3000, 3000, 3000]


def test_panns_scores_none_when_heavy_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("PGM_DISABLE_HEAVY_MODELS", "1")
    monkeypatch.setenv("PGM_STEM_CACHE_DIR", str(tmp_path / "cache"))
    wav = tmp_path / "o.wav"
    sf.write(wav, np.zeros(8000), 8000)
    assert strings_tag.panns_strings_scores(str(wav), [0.0, 0.5, 1.0]) is None


def test_panns_scores_read_from_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("PGM_DISABLE_HEAVY_MODELS", "1")
    monkeypatch.setenv("PGM_STEM_CACHE_DIR", str(tmp_path / "cache"))
    wav = tmp_path / "o.wav"
    sf.write(wav, np.zeros(8000), 8000)
    edges = [0.0, 0.5, 1.0]
    path = strings_tag._cache_path(str(wav), edges)
    os.makedirs(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"strings": [0.1, 0.2]}, f)
    assert strings_tag.panns_strings_scores(str(wav), edges) == [0.1, 0.2]


def _tone(path, n_bars, loud_bars, sr=8000, bar_s=1.0):
    y = np.zeros(int(n_bars * bar_s * sr))
    t = np.arange(int(bar_s * sr)) / sr
    for b in loud_bars:
        y[int(b * bar_s * sr):int((b + 1) * bar_s * sr)] = 0.3 * np.sin(2 * np.pi * 330 * t)
    sf.write(path, y, sr)
    return str(path)


def _run_node(tmp_path, monkeypatch, scores):
    n = 16
    mm = [{"measure": i + 1, "start_time": float(i), "end_time": float(i + 1)} for i in range(n)]
    stems = {k: _tone(tmp_path / f"{k}.wav", n, range(n)) for k in ("vocals", "drums", "bass", "other")}
    six = {"guitar": _tone(tmp_path / "g6.wav", n, range(8)),
           "piano": _tone(tmp_path / "p6.wav", n, range(n)),
           "other": _tone(tmp_path / "o6.wav", n, range(n))}
    monkeypatch.setattr(InstrumentPresenceNode, "_six_stem_paths", lambda self, bb: dict(six))
    monkeypatch.setattr(audio_nodes, "_load_audio", lambda p, sr=11025, mono=True: sf.read(p))
    monkeypatch.setattr(strings_tag, "panns_strings_scores", lambda wav, edges: scores)
    bb = Blackboard()
    bb.set_val("measure_map", mm)
    bb.set_val("stems", stems)
    bb.set_val("output_dir", str(tmp_path / "out"))
    InstrumentPresenceNode().run(bb)
    with open(bb.get_val("instrument_presence_json"), encoding="utf-8") as f:
        return json.load(f)


def test_node_adds_strings_on_top_of_keys(tmp_path, monkeypatch):
    data = _run_node(tmp_path, monkeypatch, [0.0] * 8 + [0.4] * 8)
    rows = data["instrument_presence"]
    assert "Str" in data["labels"].values() and "Kb" in data["labels"].values()
    assert "Str" not in rows[1]["instruments"] and "Str" in rows[12]["instruments"]
    assert "Kb" in rows[12]["instruments"]  # 疊加：鍵盤不被弦樂搶走
    assert "Gtr" in rows[2]["instruments"] and "Gtr" not in rows[12]["instruments"]  # 吉他取自 6 軌
    assert data["six_stem_parts"] == ["guitar", "other", "piano"]
    assert data["strings_score"][12] == 0.4


def test_node_without_panns_has_no_strings(tmp_path, monkeypatch):
    data = _run_node(tmp_path, monkeypatch, None)
    assert "Str" not in data["labels"].values()
    assert data["strings_score"] is None


def test_six_stem_disabled_by_env(monkeypatch, tmp_path):
    monkeypatch.setenv("PGM_INST_6STEM", "0")
    bb = Blackboard()
    bb.set_val("audio_path", _tone(tmp_path / "a.wav", 2, [0]))
    assert InstrumentPresenceNode()._six_stem_paths(bb) == {}


def test_six_stem_failure_degrades(monkeypatch, tmp_path):
    monkeypatch.setenv("PGM_DISABLE_HEAVY_MODELS", "1")
    monkeypatch.setenv("PGM_STEM_CACHE", "0")
    bb = Blackboard()
    bb.set_val("audio_path", _tone(tmp_path / "a.wav", 2, [0]))
    bb.set_val("output_dir", str(tmp_path / "out"))
    assert InstrumentPresenceNode()._six_stem_paths(bb) == {}


def test_six_stem_creates_output_dir(monkeypatch, tmp_path):
    def fake_sep(self, audio_path, output_dir, model_name, targets):
        assert model_name == "htdemucs_6s"
        out = {}
        for k in ("vocals", "drums", "bass", "guitar", "piano", "other"):
            out[k] = os.path.join(output_dir, f"{k}.wav")
            sf.write(out[k], np.zeros(800), 8000)  # 資料夾不存在會在這裡失敗
        return {k: v for k, v in out.items() if k in targets}

    monkeypatch.setattr(audio_nodes.CascadedStemSeparator, "_demucs_separate", fake_sep)
    bb = Blackboard()
    bb.set_val("audio_path", _tone(tmp_path / "a.wav", 2, [0]))
    bb.set_val("output_dir", str(tmp_path / "out"))
    got = InstrumentPresenceNode()._six_stem_paths(bb)
    assert sorted(got) == ["guitar", "other", "piano"]
