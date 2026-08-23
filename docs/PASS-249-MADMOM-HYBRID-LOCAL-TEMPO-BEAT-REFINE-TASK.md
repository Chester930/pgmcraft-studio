# Pass 249：madmom hybrid 小節內部拍點局部節奏精修

> **同步狀態（2026-08-23）：** 程式與測試已存在；離線校準未找到優於
> Pass248 baseline 的參數，因此本功能維持 opt-in，尚未納入預設 production
> 路徑。Pass249 專項測試目前為 **6 passed**。

## 實作狀態

已加入 `pgm_craft/workflow/madmom_hybrid.py` 的獨立
`_estimate_local_tempo_beats()`。它不重用或修改 legacy 的
`MicroTimingTransientSnapNode`，也不重新偵測音訊：

- 每個相鄰降拍區間只處理第 2、3、4 拍。
- 在名目等分位置的 `cluster_tolerance_ratio * q` 視窗內合併搜尋
  `kick_anchors`、`snare_anchors`、`bass_anchors`，有候選時取中位數。
- 完全沒有候選且有前後小節時，以 `max_ramp_ratio` 限制線性拍距斜率；
  四個拍距的總和仍精確等於既有降拍間距。
- 首尾缺少鄰居時退回等分；降拍列在結構上直接複製，不能被修改。
- `MadmomPrimarySegmentSpliceNode` 仍須同時取得
  `madmom_hybrid_approved=True` 與
  `madmom_hybrid_micro_timing_snap_enabled=True` 才會執行。

## 真實資料離線校準

使用保存的 Pass245 onset 捕捉、Pass236 madmom 降拍與 Pass237 真實
pipeline 黃金 `measure_map`，掃描：

`cluster_tolerance_ratio ∈ {0.15, 0.20, 0.25, 0.30}` ×
`max_ramp_ratio ∈ {0.10, 0.15, 0.20}`。

完整結果保存在 `scratch/pass249_offline_calibration.json`。Pass248
baseline 的兩個目標區段合併 mean absolute error 約為 **167.87 ms**；
掃描結果的 Intro 約 **168.27–176.17 ms**、Chorus1 約
**224.96–229.93 ms**，沒有任何組合同時優於 baseline。

保存的 Pass245 捕捉檔只有 `kick` 通道，沒有獨立的 `snare` 與 `bass`
陣列；因此本次結果不能宣稱已完成規格要求的三路 onset 校準。沒有硬
選參數包裝成成功，`CALIBRATION_STATUS` 明確記為
`NO_IMPROVEMENT_FOUND`，hybrid 也沒有被設為預設行為。

## 測試

`tests/test_sdd_pass249.py` 覆蓋多路中位數、無訊號斜率、等速退化、首尾
fallback 與降拍不變保證；目前 Pass249 測試為 6 passed。
