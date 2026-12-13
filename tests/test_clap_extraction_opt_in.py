"""ExtractClapSnapEventsNode 預設略過（2026-12-13）：輸出沒有後續節點使用，HPSS 每首約 23–75 s。"""
import os
import tempfile

from pgm_craft.workflow.nodes import Blackboard, NodeStatus
from pgm_craft.workflow.stem_separation_bt import ExtractClapSnapEventsNode


class _FakeSeparator:
    def __init__(self):
        self.calls = 0

    def extract_claps_snaps(self, audio_path, output_dir):
        self.calls += 1
        return os.path.join(output_dir, "claps_snaps.wav")


def _bb(d):
    inst = os.path.join(d, "inst.wav")
    open(inst, "wb").close()
    bb = Blackboard()
    bb.set_val("stems_dir", d)
    bb.set_val("instrumental_path", inst)
    return bb


def test_skipped_by_default(monkeypatch):
    monkeypatch.delenv("PGM_EXTRACT_CLAPS", raising=False)
    sep = _FakeSeparator()
    with tempfile.TemporaryDirectory() as d:
        bb = _bb(d)
        assert ExtractClapSnapEventsNode(sep).run(bb) == NodeStatus.SUCCESS
        assert sep.calls == 0
        assert "claps_snaps" not in bb.get_val("stems", {})


def test_runs_when_enabled(monkeypatch):
    monkeypatch.setenv("PGM_EXTRACT_CLAPS", "1")
    sep = _FakeSeparator()
    with tempfile.TemporaryDirectory() as d:
        bb = _bb(d)
        assert ExtractClapSnapEventsNode(sep).run(bb) == NodeStatus.SUCCESS
        assert sep.calls == 1
        assert bb.get_val("stems", {})["claps_snaps"].endswith("claps_snaps.wav")
