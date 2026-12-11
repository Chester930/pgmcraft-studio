# 樂團譜草稿自動化：實作紀錄與可移植到 PGMCraft 的做法

**日期：** 2026-12-10 ～ 2026-12-11
**來源任務：** 0213 青商會演出，15 首歌，從 YouTube 影片自動產生簡譜樂隊譜草稿（段落／小節／和弦／樂器進出／鼓）
**程式與資料備份：** `D:\Users\666\Desktop\樂團譜草稿\tool\`（腳本、Dockerfile、songs.json、各模型輸出在 `analysis\`）；詳細時間序見同資料夾 `進度紀錄.md`
**輸出：** `C:\Users\666\Downloads\樂團譜草稿\{NN}_{歌名}.pdf` 與 `00_段落與樂器總表.pdf`

> 本文件記錄這次任務實際驗證過的模型組合、數字與教訓，以及哪些可以接進 PGMCraft 的 BT 流程。標「未驗證」者僅為構想。
>
> **2026-12-11 更新：** 其中的純演算法已移植為 `pgm_craft/band_chart.py`（測試 `tests/test_band_chart.py`），`InstrumentPresenceNode` 已改用分軌判定；後續優化建議見 [`OPTIMIZATION-PROPOSALS-20261211.md`](OPTIMIZATION-PROPOSALS-20261211.md)。

---

## 1. 這次的流程（全部 CPU、Docker 隔離）

```text
YouTube 音檔
-> demucs htdemucs_6s 分軌（vocals / drums / bass / guitar / piano / other）
-> madmom：beats / downbeats、CNN 和弦（主）
-> allin1：段落標籤（intro / verse / chorus …）
-> Beat This!：第二個 beat/downbeat 意見（檢查倍速／半速與小節相位）
-> lv-chordia：第二個和弦意見（大小調、根音投票）
-> 網路參考譜（只當和弦第二意見，不改結構與調性）
-> ADTOF-pytorch：鼓譜轉錄（kick/snare/tom/hh/cymbal）-> 過門與 groove 摘要
-> PANNs Cnn14：other / piano 軌逐小節樂器分類 -> 細分 Pn / EP / Kb / Org / Str / Brass …
-> 人工覆寫檔 songs.json（段落、轉調點、存疑區間）
-> fill.py 產生 PDF 譜；make_summary.py 產生段落與樂器總表
```

Docker 映像（避免 torch 版本衝突）：
- `chartdraft-chord`：python 3.12、torch 2.15 CPU、lv-chordia
- `chartdraft-beat`：torch／torchaudio **2.11.0+cpu**（torch 2.15 沒有對應的 CPU torchaudio wheel）、beat-this
- `chartdraft-adtof`：FROM chartdraft-beat ＋ ADTOF-pytorch（需傳 `device="cpu"`，預設 cuda）
- `chartdraft-panns`：FROM chartdraft-beat ＋ panns-inference（MIT，首次執行下載約 300 MB checkpoint）

---

## 2. 實測結果與教訓

### 2.1 和弦：雙模型合併有效，但要注意評估偏誤

以網路參考譜對齊後當真值，半小節多數決取樣（單點取樣會因 madmom 邊界延遲而嚴重偏向 lv-chordia）：

| 真值對齊方式 | madmom | lv-chordia | 合併 |
|---|---|---|---|
| 以 madmom 對齊 | 89.8% | 86.2% | **91.8%** |
| 以 lv-chordia 對齊 | 86.1% | 91.0% | 89.9% |

- 合併規則：每個 madmom 區段取 4 個取樣點投票（需 ≥3 票）。同根音時由 lv-chordia 決定大小調；不同根音時，只在參考譜多數也同意 lv-chordia 時才換根音，否則把 lv 的看法以「L:」灰字列為第二意見。
- **教訓：** 真值對齊用哪個模型，那個模型就佔便宜；兩種對齊都要報。
- **轉調不能自動處理：** 你的微笑是 Gb（主歌）↔ Eb（副歌）來回轉三次，全曲單一調性會把級數全部寫錯。目前靠人工 `keys: [[小節, 調], …]` 覆寫，每小節依自己的調寫級數，提示也跟著換算。

### 2.2 節拍：Beat This! 最大的價值是抓倍速／半速

- 多數歌 Beat This! 與 madmom 網格一致、沒有小節相位錯誤。
- 倍速爭議出現在 3/15 首（戀愛ING、挪威的森林、存在）。使用者規則：**一般取較低速度**，但戀愛ING 例外要 197（兩倍），因為會影響譜的結構與段落切法 —— 倍速判斷終究需要人工確認或歌單參考 BPM。
- 兩首歌 Beat This! 會在某些段落把一小節拆成兩半（2 拍小節），判斷不需改。
- **BPM 量化陷阱：** madmom 以 10 ms 幀輸出，用「拍間隔中位數」算 BPM 會被量化（例：Butterfly 算成 162/167，實際 165）。改用**平均拍間隔**後與使用者手寫譜一致。
- 半速轉換（挪威的森林）：每隔一拍取 madmom 拍點（奇偶與 Beat This! 對齊），下拍用 Beat This!，連續的 2 拍小節兩兩合併（以和弦變化點評分）；結果 94% 的和弦變化落在小節第一拍。

### 2.3 鼓：ADTOF 讓過門偵測可用

- 過門規則：小節第 3–4 拍內 tom ≥2 或（snare ≥3 且 hh ≤1），且下一個下拍 0.06 s 內有 crash。
- 命中率：段落前一小節 34% vs 其他小節 6%（**5.7 倍**；舊的能量法只有 1.8 倍）。
- Groove 摘要：每段取 kick/snare 在 8 分音符格上的最常見型態，段落 ≥4 小節、一致性 ≥50%、與前段不同才標，例如 `Dr: BD 1.3.3& SD 2.4`。
- 授權：ADTOF 為 CC BY-NC-SA，**僅限非商業**；PGMCraft 若要商用不能直接內建。

### 2.4 樂器進出與細分：PANNs 可分出部分音色

- 進出判定：各分軌逐小節 RMS，在該軌 90 百分位以下 18 dB 內且 > −45 dBFS 視為有聲；變化需維持 2 小節（人聲 4 小節，以免把句間空檔當成退出）。
- 細分：other 軌逐小節取 PANNs 最高分類別（Str 弦樂／Org 風琴／Brass／Sax／Wind／Bell／Harp／Acc），最高分 < 0.08 歸 Kb（合成器、Pad 等）；piano 軌分 Pn／EP（電鋼琴）；5 小節眾數平滑、至少維持 4 小節。
- 結果：弦樂、風琴、電鋼琴分得出來；**合成器幾乎認不出來**（音色差異太大），Pad／Lead 分不開。
- **分軌串音：** htdemucs_6s 的 piano 軌常被 PANNs 判成吉他，代表吉他和弦漏進 piano 軌。樂器標記的上限受分軌品質限制。
- 以上都**未經人工驗證**。

### 2.5 人工覆寫是必要的一層

使用者的修正都是模型很難自己判斷的：倍速取捨、前奏幾小節、人聲第幾拍進、轉調點、段落要不要拆開。做法是每首一組覆寫欄位，重產時套用：

| 欄位 | 用途 |
|---|---|
| `sections` | `{小節索引: 標籤}`，取代同類自動標籤（例：In、A1、A2） |
| `keys` | `[[小節索引, "Eb"], …]` 轉調點 |
| `amb` | `[[t0, t1]]` 大小調存疑區間，譜上標「m?」 |

---

## 3. 可能的突破與優化方向（依預期效益排序）

1. **用使用者確認過的譜建立小型真值集**（效益最高）
   - 每次排練回報的錯誤都轉成標註（段落邊界、和弦、樂器進出、轉調點），累積成 golden set。
   - PGMCraft 已有 `golden_benchmark.py` 與 70 ms 參考評估，可以直接擴充到「和弦」與「段落」兩項指標；之後每個新模型或規則都用同一組數字決定要不要上線。
2. **改用 RoFormer 系列分軌來減少串音**
   - PGMCraft 的 `separator.py` 已有 BS-RoFormer／Mel-Band RoFormer 設定。樂器細分若改吃這些分軌（特別是把 piano／guitar 分乾淨），PANNs 的判斷應會更準。（未驗證，需用 golden set 比較）
3. **自動偵測轉調**
   - 以 8–16 小節滑動窗做調性估計（chroma 或和弦序列對 24 調樣板），在段落邊界附近找調性跳變，輸出候選轉調點給人確認，取代目前完全人工的 `keys`。
4. **合成器音色細分改用文字查詢模型**
   - PANNs 只有固定類別，沒有 Pad／Lead。可試 CLAP 類（音訊-文字對比）模型，用「synth pad」「synth lead」「organ」「electric piano」等文字直接比對每小節。（未驗證，授權與效果都要先查）
5. **倍速／半速的決策規則**
   - 兩個 tracker 速度比例接近 2 時，不自動選，改輸出兩個版本並標記；若歌單或使用者有參考 BPM，就以它為準。這與 PGMCraft 的 Tempo Inertia／Phase Reconciliation 可以互補。
6. **和弦雙模型合併接進 PGMCraft**
   - 目前 PGMCraft 用 Multi-Band Chroma Key 處理關係大小調。lv-chordia 可作為獨立的第二和弦候選，沿用本次「同根音由 lv 決定大小調、異根音需第三方同意」的仲裁規則。
7. **樂器進出時間軸接到 Live 提詞器**
   - `live_dashboard.html` 已有小節、和弦、歌詞；加上「下一段誰進／誰出」「過門」提示，對現場樂手最實用。
8. **效能**
   - 全部 CPU：15 首重跑樂器活動約 10 分鐘，PANNs 兩軌約 10 分鐘。快取各模型輸出（本次以 `out/{id}.*.json` 分檔）是必要的；有 GPU 可再縮短。

---

## 4. 移植到 PGMCraft 時的注意事項

- 授權：ADTOF 為 CC BY-NC-SA（非商業）；PANNs、Beat This!、lv-chordia 請在接入前於 `docs/MODEL-AND-THIRD-PARTY-NOTES.md` 逐一核對。
- 依賴隔離：torch／torchaudio 版本互相牽制，建議比照本次以獨立 Docker 映像或獨立 venv 執行各模型，透過 JSON 交換結果。
- 參考譜只當第二意見：結構、調性、速度一律以指定的影片版本為準，商業樂譜不可重新散布。
