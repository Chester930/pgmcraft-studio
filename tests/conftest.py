"""pytest 共用設定。

測試預設不載入重型模型（Demucs、torchcrepe），避免在已安裝這些套件的環境中，
單元測試實際下載與執行模型而大幅變慢。要跑真模型：PGM_DISABLE_HEAVY_MODELS=0 pytest ...
"""

import os

os.environ.setdefault("PGM_DISABLE_HEAVY_MODELS", "1")
