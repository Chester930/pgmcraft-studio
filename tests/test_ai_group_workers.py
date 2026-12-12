"""AI 分析群組預設依序執行（PGM_AI_WORKERS 可調）。"""
from pgm_craft.workflow import builder


def _groups(tree):
    out, stack = [], [tree]
    while stack:
        n = stack.pop()
        if getattr(n, "name", "") == "AIAnalysisGroup":
            out.append(n)
        stack.extend(getattr(n, "children", []) or [])
        if getattr(n, "child", None) is not None:
            stack.append(n.child)
    return out


def test_ai_workers_default_and_env(monkeypatch):
    monkeypatch.delenv("PGM_AI_WORKERS", raising=False)
    assert builder._ai_workers() == 1
    monkeypatch.setenv("PGM_AI_WORKERS", "4")
    assert builder._ai_workers() == 4
    monkeypatch.setenv("PGM_AI_WORKERS", "x")
    assert builder._ai_workers() == 1


def test_built_trees_use_sequential_ai_group(monkeypatch):
    monkeypatch.delenv("PGM_AI_WORKERS", raising=False)
    for tree in (builder.build_full_pipeline_tree(), builder.build_master_pipeline_tree("full")):
        groups = _groups(tree)
        assert groups and all(g.max_workers == 1 for g in groups)
