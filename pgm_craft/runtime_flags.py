"""
執行期開關。

`PGM_DISABLE_HEAVY_MODELS=1`：不載入重型神經網路模型（Demucs 分軌、torchcrepe 音高），
直接走各自既有的退回路徑（HPSS、pyin）。供測試與快速預覽使用；正式流程預設不設定。
`tests/conftest.py` 會在測試時預設開啟；要在測試中跑真模型，設 `PGM_DISABLE_HEAVY_MODELS=0`。
"""

import os


def heavy_models_disabled() -> bool:
    return os.environ.get("PGM_DISABLE_HEAVY_MODELS", "").strip().lower() in ("1", "true", "yes", "on")


def ensure_heavy_models_allowed(name: str) -> None:
    """重型模型入口呼叫；開關開啟時拋出 RuntimeError，讓呼叫端走既有退回路徑並記錄降級原因。"""
    if heavy_models_disabled():
        raise RuntimeError(f"{name} disabled by PGM_DISABLE_HEAVY_MODELS")
