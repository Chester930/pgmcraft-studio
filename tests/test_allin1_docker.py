"""All-In-One Docker 路徑（2026-12-13）：須明確開啟、快取、失敗退回 None。"""
import json
import subprocess

import pytest

from pgm_craft import structure as st

SEGS = [{"start": 0.0, "end": 1.0, "label": "start"}, {"start": 1.0, "end": 20.0, "label": "intro"},
        {"start": 20.0, "end": 60.0, "label": "verse"}]


@pytest.fixture
def wav(tmp_path):
    p = tmp_path / "歌.wav"
    p.write_bytes(b"RIFFfake")
    return p


@pytest.fixture(autouse=True)
def _no_local_allin1(monkeypatch):
    import builtins
    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "allin1":
            raise ImportError
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", fake)


def test_disabled_without_env(monkeypatch, wav):
    monkeypatch.delenv("PGM_ALLIN1_DOCKER", raising=False)
    called = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: called.append(a))
    assert st.allin1_sections(str(wav)) is None
    assert not called


def test_docker_run_and_cache(monkeypatch, wav, tmp_path):
    monkeypatch.setenv("PGM_ALLIN1_DOCKER", "chartdraft")
    monkeypatch.setenv("PGM_ALLIN1_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(st.shutil if hasattr(st, "shutil") else __import__("shutil"), "which", lambda n: "docker")
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        out = [c.split(":/o")[0] for c in cmd if c.endswith(":/o")][0]
        inp = [c.split(":/a")[0] for c in cmd if c.endswith(":/a:ro")][0]
        import os
        assert os.path.exists(os.path.join(inp, "audio.wav"))   # ASCII 檔名複本
        with open(os.path.join(out, "segments.json"), "w") as f:
            json.dump({"segments": SEGS}, f)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert st.allin1_sections(str(wav)) == SEGS
    assert calls[0][1:3] == ["run", "--rm"] and "chartdraft" in calls[0]
    # 第二次直接讀快取，不再呼叫 Docker
    assert st.allin1_sections(str(wav)) == SEGS
    assert len(calls) == 1


def test_docker_failure_returns_none(monkeypatch, wav, tmp_path):
    monkeypatch.setenv("PGM_ALLIN1_DOCKER", "chartdraft")
    monkeypatch.setenv("PGM_ALLIN1_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(__import__("shutil"), "which", lambda n: "docker")
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "boom"))
    assert st.allin1_sections(str(wav)) is None
    assert not (tmp_path / "cache").exists()


def test_no_docker_binary(monkeypatch, wav, tmp_path):
    monkeypatch.setenv("PGM_ALLIN1_DOCKER", "chartdraft")
    monkeypatch.setenv("PGM_ALLIN1_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(__import__("shutil"), "which", lambda n: None)
    assert st.allin1_sections(str(wav)) is None


def test_section_node_feeds_original_mix_and_snaps(monkeypatch, tmp_path):
    from pgm_craft.workflow.nodes import Blackboard
    from pgm_craft.workflow.audio_nodes import SectionStructureNode
    orig, stem = tmp_path / "orig.wav", tmp_path / "struct.wav"
    orig.write_bytes(b"x")
    stem.write_bytes(b"y")
    seen = []

    def fake(path):
        seen.append(path)
        return [{"start": 0.0, "end": 0.5, "label": "start"}, {"start": 0.5, "end": 16.3, "label": "intro"},
                {"start": 16.3, "end": 40.0, "label": "verse"}, {"start": 40.0, "end": 64.0, "label": "chorus"}]
    monkeypatch.setattr(st, "allin1_sections", fake)
    mm = [{"measure": i + 1, "start_time": 0.5 + 2.0 * i, "end_time": 2.5 + 2.0 * i} for i in range(32)]
    bb = Blackboard()
    bb.set_val("measure_map", mm)
    bb.set_val("original_wav_path", str(orig))
    bb.set_val("structure_track_path", str(stem))
    secs = SectionStructureNode()._audio_sections(bb, mm)
    assert seen == [str(orig)]
    assert [s["measure"] for s in secs] == [1, 9, 21]          # 16.3 s 對齊到第 9 小節（16.5 s）
    assert [s["name"] for s in secs] == ["Intro", "Verse 1", "Chorus 1"]
    assert all(s["source"] == "allin1" for s in secs)
