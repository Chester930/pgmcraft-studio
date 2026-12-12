"""
不在行為樹節點內（拿不到 Blackboard）的程式碼回報「改用替代方法」的暫存區。

例如 `separator.py` 在 Demucs 不可用時改用 HPSS。流程結束組報告前，
`PGMCraftEngine` 會以 `drain()` 取出並併入 blackboard 的 `node_degradations`。
"""

from __future__ import annotations

import threading

_PENDING: list[dict] = []
_LOCK = threading.Lock()


def report(component: str, reason, fallback: str) -> None:
    with _LOCK:
        if any(d["node"] == component and d["fallback"] == fallback for d in _PENDING):
            return
        _PENDING.append({"node": component, "reason": str(reason)[:300], "fallback": fallback})


def drain() -> list[dict]:
    with _LOCK:
        out = list(_PENDING)
        _PENDING.clear()
    return out
