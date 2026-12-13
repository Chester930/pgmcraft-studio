# PGMCraft 優化建議（依據樂團譜任務實測、參考文獻與程式現況）

**日期：** 2026-12-11
**分支：** `feat/band-chart-integration`
**依據：**
- 樂團譜草稿任務 15 首實歌的實測（[`BAND-CHART-DRAFT-LESSONS-20261211.md`](BAND-CHART-DRAFT-LESSONS-20261211.md)）
- 參考文獻（已查證，列於 [`REFERENCES.md`](REFERENCES.md)「樂團譜（段落／和弦／樂器進出）相關」）
- 本次閱讀的程式現況（下表「現況」欄附檔案位置）

> 標記說明：**已實作（本分支）**＝程式與測試已在本分支；**建議**＝尚未實作；**未驗證**＝只有構想或文獻依據，未在本專案資料上量測。

---

## 0. 本分支已整合的內容

| 項目 | 位置 | 狀態 |
|---|---|---|
| 純函式模組：平均間隔 BPM、倍速爭議偵測、分軌樂器進出、段落樂器摘要、other / piano 軌細分、鼓過門偵測、雙和弦仲裁、候選轉調點、人工覆寫 | `pgm_craft/band_chart.py` | 已實作（本分支），`tests/test_band_chart.py` 16 項 |
| `InstrumentPresenceNode` 有分軌時改走 stem-based 判定，新增 `instrument_events`、`section_instrument_summary`；無分軌時沿用舊頻帶判定 | `pgm_craft/workflow/audio_nodes.py` | 已實作（本分支），舊測試不變 |
| 黑板契約、參考文獻 | `docs/BLACKBOARD-CONTRACT.md`、`docs/REFERENCES.md` | 已更新 |

| 段落分析：All-In-One（若已安裝）→ Laplacian 頻譜分群 → 固定比例 fallback | `pgm_craft/structure.py`、`SectionStructureNode` | 已實作（本分支），見 1.1 量測 |
| 評估工具：段落、和弦（mir_eval WCSR）、轉調點、樂器進出，與真值檔格式 | `pgm_craft/band_chart_eval.py` | 已實作（本分支），見 1.2 |
| 轉調偵測節點：接在 `DownbeatAlignedSectionNode` 之後，輸出 `key_changes`（候選） | `KeyChangeNode`（`music_analysis_bt.py`） | 已實作（本分支），見 1.4 |

尚未接進預設 BT 樹的部分（和弦仲裁、鼓過門、other 軌細分分類器），目前是可被節點呼叫的函式，接線見下方各項。

---

## 1. 優先度高

### 1.1 段落分析換成真正的模型（目前是固定比例佔位）

- **現況：** `SectionStructureNode`（`pgm_craft/workflow/audio_nodes.py`）把全曲依固定比例切成 Intro 15%／Verse 35%／Chorus 35%／Outro，沒有分析音訊。下游的段落吸附（Pass 165）、Marker 匯出、Live 提詞器都建立在這個結果上。
- **建議：** 加一個 `AllInOneSectionNode`（optional，失敗時 fallback 回現有節點），用 All-In-One（Kim & Nam, WASPAA 2023，`allin1` 套件）輸出段落邊界與功能標籤（intro / verse / chorus / bridge / outro）。它本身就吃分軌頻譜，也同時輸出 beat / downbeat，可多一個 downbeat 候選。
- **依據：** 樂團譜任務 15 首都用 allin1 切段，再以人工覆寫修正少數段落；固定比例在任何一首都不會對。
- **本分支已做：** 沒有 All-In-One 時改用 Laplacian 頻譜分群（McFee & Ellis, ISMIR 2014；`pgm_craft/structure.py`），小節格線同步、最短 4 小節、6 群。15 首實歌以 All-In-One 的段落邊界為參照（**不是人工真值**），`mir_eval.segment.detection` ±3 s F-measure：

  | 方法 | 平均 F@3s |
  |---|---|
  | 舊版固定比例 | 0.185 |
  | Laplacian，最短 2 小節，k=5／6／8 | 0.501／0.501／0.501 |
  | Laplacian，最短 4 小節，k=5／6／8 | 0.524／**0.536**／0.529 |

  限制：Laplacian 只知道「哪些段落相像」，標籤為 A1／B1，不是 verse／chorus；有功能標籤需求仍應安裝 All-In-One。
- **再加一層：** 同一功能標籤的段落編號（A1 / A2、C1 / C2），以及 `band_chart.apply_band_overrides` 的人工覆寫。

### 1.2 建立「和弦／段落／樂器」的真值集與 mir_eval 評估

- **現況：** 節拍已有 70 ms reference 評估與 `golden_benchmark.py`；和弦、段落、樂器進出沒有任何客觀數字，改了也無法判斷變好或變壞。
- **建議：** 延伸 golden benchmark：每首存一份人工確認過的 `chords`（逐小節）、`sections`（邊界＋標籤）、`instrument_events`。評估用 mir_eval（Raffel et al., ISMIR 2014）的 `chord`（WCSR、root / majmin）與 `segment`（boundary hit rate、pairwise F）函式，數字才能和文獻比較。
- **資料來源：** 樂團譜任務的使用者排練回報，每修一次就是一筆真值；15 首的初稿與修正紀錄在 `D:\Users\666\Desktop\樂團譜草稿\tool\`。
- **本分支已做：** `pgm_craft/band_chart_eval.py` 與真值檔格式（見模組說明）；下一步是把使用者確認過的樂團譜轉成真值檔放進 golden benchmark。
- **教訓：** 和弦真值若由某一模型對齊而來，該模型會被高估；兩種對齊都要報（實測 madmom 對齊 89.8% vs lv 對齊 86.1%）。

### 1.3 加入第二個機器學習和弦模型，並以仲裁規則合併

- **現況：** `MusicAnalyzer.analyze_chords`（`pgm_craft/analyzer.py`）用 chroma 對和弦樣板做內積，每小節取一個；`GridConstrainedChordNode` 再做半小節平滑。
- **建議：** 新增 optional 候選節點（lv-chordia：Jiang et al., ISMIR 2019；或 madmom CNN），輸出逐小節候選後交給 `band_chart.arbitrate_chords`：同根音由第二模型決定大小調、異根音需第三來源同意，否則列為 `alt` 給人工看。
- **依據：** 15 首實測，單模型 89.8% → 合併 91.8%。
- **注意：** 先完成 1.2，才能確認在本專案素材上的效益。

### 1.4 調性改為「逐段」：自動轉調偵測

- **現況：** `KeyChordAnalysisNode` 只輸出一個全曲 `estimated_key`。
- **建議：** 在和弦之後加 `KeyChangeNode`，呼叫 `band_chart.track_key_changes(逐小節和弦, section_starts=段落起點)`，輸出 `key_changes`（候選），Marker 與提詞器依段落顯示調性與級數（`band_chart.degree_of`）。
- **依據：** 以順階和弦樣板＋Viterbi 偵測調性變化，與 Noland & Sandler（ISMIR 2006）、Mearns（QMUL 博論）在和弦序列上用 HMM 偵測轉調的思路相同。實測：你的微笑 Gb→Eb→Gb→Eb 三次轉調全部對到段落起點，11 首單一調性無誤報；三天三夜、存在、眉飛色舞有候選點待人工確認。
- **限制：** 輸入和弦錯，轉調點就會錯；結果應標示為候選。
- **本分支已做：** `KeyChangeNode` 已接進 `build_music_analysis_tree()`（段落對齊之後），輸出 `key_changes`；下游（Marker、提詞器）尚未讀取。

---

## 2. 優先度中

### 2.1 分軌改用 RoFormer 系列，降低樂器判定的串音

- **現況：** `separator.py` 已列 BS-RoFormer、Mel-Band RoFormer 的 checkpoint 設定；樂器判定目前以 htdemucs_6s 為主。
- **建議：** 樂器進出與細分改吃 RoFormer 分出的 vocals / drums，再以 htdemucs_6s 取 guitar / piano / other；以 1.2 的樂器真值比較兩者。
- **依據：** BS-RoFormer 為 SDX'23 音樂分軌第一名（Lu et al., 2023）；Mel-Band RoFormer 在 vocals / drums / other 優於 BS-RoFormer（2023）。HT Demucs 在額外資料下 MUSDB 9.20 dB（Rouard et al., ICASSP 2023）。樂團譜任務中 htdemucs_6s 的 piano 軌常被判成吉他，代表串音明顯。（未驗證於本專案）

### 2.2 鼓譜轉錄 → 過門提示與 groove

- **現況：** `DrumFillDetectionNode` 以 kick / snare anchors 與能量判斷過門，用途是避開 transient snap。
- **建議：** 若有鼓譜音符（ADTOF 類模型輸出），用 `band_chart.detect_drum_fills`：實測段落前小節命中 34% vs 其他小節 6%（5.7 倍；能量法 1.8 倍）。過門也可直接成為 Live 提詞器的「下一段要進了」提示。
- **授權：** ADTOF 資料與模型為非商業授權，商用前需另找替代或取得授權；先以 optional plugin 形式存在。

### 2.3 倍速／半速改為明確決策，不要讓模型默默選

- **現況：** BeatNet、Beat This!、Librosa 融合後輸出單一網格。
- **建議：** 用 `band_chart.tempo_octave_candidates` 偵測兩個 tracker 速度比接近 2 的情況，報告中標示並讓使用者選；預設取低速，但保留「倍速會影響小節與段落切法」的覆寫（實例：戀愛ING 使用者要 197）。
- **依據：** 15 首中 3 首出現倍速爭議；Beat This!（Foscarin et al., ISMIR 2024）不用 DBN，對速度與拍號變化比較穩，適合做這個仲裁的第二意見。

### 2.4 報告中的 BPM 改用平均間隔

- **現況：** 例如 `beat_tracking_bt.py` gap reinforcement 報告以 `60 / median(intervals)` 計算 tempo。
- **建議：** 對外顯示的單一 BPM 改用 `band_chart.mean_interval_bpm`。拍點以 10 / 20 ms 幀輸出時，中位數會被量化（測試案例：165 BPM 量化後中位數得到 166.7）。速度曲線（逐拍 BPM）不受影響。

### 2.5 other 軌細分：先 PANNs，合成器再試 CLAP

- **現況：** `stem_sublabel_scores` 介面已在 `InstrumentPresenceNode` 支援；分類器本身尚未接入。
- **建議：** 以 optional adapter 接 PANNs（`panns_inference`，MIT）產生 Str / Org / Brass / EP 等分數。合成器的 Pad / Lead 分不出來，可試 LAION-CLAP 以文字（"synth pad"、"synth lead"、"organ"）做 zero-shot 比對。（未驗證；文獻指出 CLAP 類模型在單音樂器資料集上表現好，但混音分軌上未知）

---

## 3. 優先度低／產品面

1. **Live 提詞器加樂器進出與過門提示：** `live_dashboard.html` 已有小節、和弦、歌詞；加上 `instrument_events`（「下一段 Pn in」）、過門小節與轉調點，對現場樂手最直接。
2. **人工覆寫檔成為正式輸入：** 段落、轉調點、存疑區間（大小調不確定的小節）以一個 JSON 輸入，重產時套用（`band_chart.apply_band_overrides`）。這比反覆調模型參數有效，也正好累積 1.2 的真值。
3. **重型模型以獨立環境執行、結果快取：** torch／torchaudio 版本互相牽制（例：torch 2.15 沒有對應的 CPU torchaudio wheel）。樂團譜任務以每個模型一個 Docker 映像、JSON 交換結果，CPU 上 15 首每種模型約 10 分鐘；結果依音檔 hash 快取（`Blackboard.get_cached_artifact` 已有基礎）。

---

## 4. 建議執行順序

1. 1.2 真值集與 mir_eval 評估（之後每項都用它判斷）。
2. 1.1 段落模型（影響最多下游輸出）。
3. 1.4 轉調偵測接線（演算法已在本分支）。
4. 1.3 第二和弦模型。
5. 2.x 依評估結果決定。

---

## 5. 全專案檢查（第二輪，2026-12-11）

範圍從樂團譜相關擴大到整個專案，重點是「看起來有輸出、實際沒有分析」與可靠性。數字以本分支 `7c3e144` 之後的程式為準。

### 5.1 名不符實的實作（優先度最高：會誤導使用者與下游決策）

| 位置 | 現況 | 影響 | 建議 |
|---|---|---|---|
| `separator.py::probe_clap_semantic_similarity` | 名稱是 CLAP，實際是 `energy*0.15 + (1-spectral_flatness)*0.3`；傳入的 `prompts` 完全未使用 | `CLAPSemanticProbeConditionNode` 以此分數（門檻 0.35）決定 **Tier-3 分軌是否執行**，流程分支建立在無語意的公式上 | 短期：改名為 `spectral_presence_heuristic` 並在報告標示「非 CLAP」；中期：接真正的 LAION-CLAP（音訊-文字 embedding 相似度），以 1.2 的真值驗證門檻 |
| `HybridPitchNode`（`audio_nodes.py`） | 輸出檔名 `vocal_lead_quantized.mid`，內容永遠是一個固定 A4（MIDI 69）、480 ticks；註解說依賴 CREPE pitch contour，實際未讀取 | 使用者匯入 DAW 會拿到假的主旋律 | 讀 `pitch_contour_json`（CREPE 已產出）做音高量化到拍格；未完成前從預設樹移除或輸出 `status: NOT_IMPLEMENTED` |
| `SectionStructureNode` 固定比例 | 本分支已改（見 1.1） | — | — |

> 依 `AGENTS.md`：「未完成真實整合與測試前，應視為 roadmap 或 experimental」。以上兩項目前在預設樹（`builder.py`）中執行，與這條原則衝突。

**已處理（本分支，2026-12-11）：**
- CLAP：原公式改名 `spectral_presence_heuristic`；`probe_clap_semantic_similarity` 有安裝 `laion_clap` 時改用真正的音訊-文字 embedding 相似度，否則退回啟發式；節點新增輸出 `clap_probe_method`（`laion_clap`／`spectral_heuristic`），並在 log 標示「非 CLAP」。門檻 0.35 尚未依兩種尺度分別校正。
- `HybridPitchNode`：改為讀 CREPE 的 `pitch_contour`（或 `pitch_contour_json`），依 `refined_beats`／`beats` 每拍 4 格量化（`pgm_craft/melody_quantize.py`）；沒有音高曲線時輸出空 MIDI，並以 `vocal_lead_quantized_status`（`OK`／`NO_PITCH_CONTOUR`／`NO_BEATS`／`NO_VOICED_NOTES`）說明原因，不再產生假音符。尚未以真實歌曲評估量化準確度。

### 5.2 錯誤被吞掉、輸出看似正常

- `except Exception` 在 6 個主要檔案共 116 處（beat_tracking_bt 28、separator 24、stem_separation_bt 20、audio_nodes 17、audio_quality_bt 16、export_bt 11）。許多分支在失敗後仍回傳 `SUCCESS` 並填入預設值，例如 `InstrumentPresenceNode` 舊路徑失敗時輸出「每小節鼓、貝斯、人聲全部在場」。
- **建議：** 統一一個 blackboard 欄位（例如 `node_degradations: [{"node", "reason", "fallback"}]`），所有 fallback 都寫入；`Module3OutputSummaryNode`／報告與 GUI 顯示「本次有哪些結果是降級值」。目前只有 7 處用到 `ai_model_status` 類欄位，覆蓋不足。
- **已處理（本分支，2026-12-11）：** 新增 `Blackboard.record_degradation(node, reason, fallback)`，寫入 `node_degradations`；`pipeline.py` 報告輸出此欄位，`cli.py` 診斷列出「哪些結果是替代值」。已接上的退回點：basic_pitch、CREPE、Whisper、樂器進出（分軌失敗／無音訊／整段失敗→全部在場）、段落（分群失敗或長曲無音訊→固定比例）、轉調偵測、主旋律量化（非 OK）、CLAP（未安裝→頻譜啟發式）。其餘約 100 處 `except Exception` 尚未逐一接上，之後改到哪個節點就順手補。

### 5.3 重複解碼音訊、快取機制未被使用

- `librosa.load(` 在 `pgm_craft/` 共 38 處；同一首歌在不同節點以不同取樣率反覆解碼。
- `Blackboard.get_cached_artifact` / `set_cached_artifact`（依音檔 hash 的 JSON 快取）已實作，但**全專案沒有任何呼叫**。
- **建議：** 加一個 `load_audio(path, sr, mono)` 共用函式（記憶體 LRU，以 path+mtime+sr 為鍵），節點改呼叫它；重型模型輸出（beat、chord、stem 分析、PANNs 分數）改用 `set_cached_artifact` 依 hash 快取，重跑同一首只算一次。樂團譜任務中，快取讓 15 首重產從數十分鐘降到只跑改過的步驟。
- **已處理（本分支，2026-12-11）：** 新增 `pgm_craft/audio_io.py::load_audio`（與 `librosa.load` 同介面），8 個檔案的 38 處呼叫全部改走它；行程內 LRU 快取，鍵含路徑、mtime、大小與所有參數，回傳複本，上限 `PGM_AUDIO_CACHE_MB`（預設 512，設 0 停用）。尚未以完整流程量測實際節省的時間；模型輸出依 hash 存檔（`set_cached_artifact`）仍未接上。

### 5.4 測試與相依套件

- **已修（本分支）：** `pyproject.toml` 加 `[tool.pytest.ini_options] testpaths = ["tests"]`。之前在專案根目錄跑 `pytest` 會收集到 `scratch/` 的診斷腳本，其中 `test_pass192_logic.py` 在匯入時 `exit(1)`，整個測試中斷；現在根目錄收集 898 項，與 `tests/` 一致。
- `tests/test_sdd_pass15.py::test_demucs_separate_uses_cache_on_hit` 在沒有安裝 demucs 的環境必定失敗，但 `requirements.txt` 沒列 demucs / torch。**建議：** 該測試改 `pytest.importorskip("demucs")`，或把 demucs 列入 `requirements-optional.txt` 並在 CI 安裝。
- `requirements.txt` 沒有版本範圍（numpy、librosa 等），而 madmom、BeatNet 對 numpy 版本敏感（`MODEL-COMBINATION-EVALUATION.md` 已記錄）。**建議：** 至少鎖主版本，或提供 `requirements-lock.txt`。

### 5.5 維護性

- 單檔過大：`module3_barstart_v2_bt.py` 3530 行、`beat_tracking_bt.py` 3393 行、`audio_nodes.py` 1925 行、`app.py` 1649 行。Pass 文件累積到 249，邏輯多以「再加一個修補節點」疊加。
- **建議：** 不做大重構；之後每個 Pass 若動到這些檔案，順手把被改到的節點搬到依功能分的小模組（例如 `workflow/sections/`、`workflow/harmony/`），並保留原 import 路徑相容。純演算法比照 `band_chart.py` 抽成無 BT 依賴的函式，測試成本最低。

### 5.6 建議順序（含第 4 節）

1. 5.1 名不符實的兩項（標示或移出預設樹，成本低、避免誤導）。
2. 1.2 真值集（之後所有改動的判斷依據）。
3. 5.2 降級紀錄欄位（讓使用者知道哪些結果不可靠）。
4. 5.3 音訊載入共用與快取（效能）。
5. 1.3 第二和弦模型、2.x 各項。

---

## 6. 實歌完整流程檢查（第三輪，2026-12-11）

單元測試多用合成音訊或 mock，看不出整條流程的問題。以 `05_haikuo.wav`（約 5 分 17 秒）執行
`python -m pgm_craft.cli --audio ... --stem --diagnostics`，觀察 `node_degradations` 與各節點耗時。

### 6.1 修正前基準

總耗時 1275 s，可以跑完，但降級紀錄與耗時顯示：

| 問題 | 證據 | 原因 |
|---|---|---|
| 音高追蹤佔總時間 78% | `CREPEPitchNode` 983 s | 退回 pyin 時優先拿黑板全曲混音 `y`（44.1 kHz），不是人聲軌；內容錯且慢 |
| 段落分群退回固定比例 | `width=3 must be at least 1 ...` | 黑板 `y` 為立體聲 (2, N)，分群當單聲道處理（本分支 1.1 引入的錯誤） |
| basic-pitch 從未真正執行 | `predict_and_save() missing ... 'model_or_model_path'` | basic-pitch 0.4 API 變更；且原寫法的輸出檔名 `<stem>_basic_pitch.mid` 與節點處理的 `melody_lead.mid` 不一致 |
| 沒有 Demucs 時人聲改用 HPSS，但未記錄 | log 有 `No module named 'demucs'`，降級紀錄沒有 | `separator.py` 不是節點，拿不到黑板 |

### 6.2 已修正（本分支）

- `SectionStructureNode`：優先用結構分軌混音；黑板 `y` 先轉單聲道。新增立體聲輸入測試。
- `BasicPitchNode`：改用 `predict(audio, ICASSP_2022_MODEL_PATH)` 並寫到 `melody_lead.mid`。實歌人聲軌約 36 s，`REAL_MODEL`。
- `CREPEPitchNode`：crepe（TensorFlow）→ torchcrepe tiny → pyin；三者都只分析人聲軌。整首人聲 983 s → **41.8 s**，且為真正的 CREPE 模型。
  30 秒人聲實測：torchcrepe tiny 5.9 s、full 88.8 s（CPU 不採用）、pyin 原設定 16.9 s、pyin 65–1000 Hz hop 512 6.1 s。
- `pgm_craft/degradations.py`：非節點程式碼的降級暫存；`separator.py` 8 個 Demucs 退回點回報，`pipeline.py` 組報告時併入 `node_degradations`。
- `pgm_craft/runtime_flags.py`：`PGM_DISABLE_HEAVY_MODELS=1` 時不載入 Demucs、torchcrepe。`tests/conftest.py` 在測試中預設開啟，避免裝了模型的環境測試變慢（裝好後未加開關時，80 項相關測試 818 s）。
- `tests/test_sdd_pass15.py::test_demucs_separate_uses_cache_on_hit`：之前被當成「環境沒裝 demucs」的既有失敗，實際是測試過時（快取鍵少了 `file_size` 欄位，永遠不命中）。已改為實際格式並通過。

### 6.3 環境（venv）安裝狀態

| 套件 | 狀態 | 備註 |
|---|---|---|
| demucs 4.1.0 | 已安裝 | 不改動 torch 2.13 / numpy 2.4 |
| yt-dlp | 已安裝 | |
| torchcrepe 0.0.24 | 已安裝（`--no-deps`） | 載入時需 torchaudio |
| torchaudio 2.11.1 | 已安裝 | 與 torch 2.13 搭配可用（2.9 起幾乎純 Python）；已以 440 Hz 測試音驗證 |
| crepe（TensorFlow） | 未安裝 | Python 3.13 建置失敗；由 torchcrepe 取代 |
| laion-clap | 未安裝 | 會把 numpy 降到 1.26，並帶入無法確認來源的相依（`httpx2`、`cwevals` 等）；需要時建議另開環境或容器 |
| allin1 | 未安裝 | 執行時需 natten 與 madmom，Windows／Python 3.13 無可用版本；需要時建議用容器 |

### 6.4 其他發現（未處理）

- `pgm_craft/music_ai.py` 沒有被任何程式 import；其中 `pitch_estimation_crepe` 回傳寫死的數值、`audio_to_midi_transcription` 用舊版 basic-pitch 呼叫並在失敗時寫出空 MIDI 檔頭。建議刪除或標為範例，避免被誤用。

### 6.5 修正後重跑與分軌模式（2026-12-11）

修正後以同一首歌重跑：流程 SUCCESS，降級只剩 CLAP（未安裝 laion_clap），人聲／鼓／貝斯皆為真正的 Demucs。
但總耗時 **6720 s**，其中分軌 6329 s：原設計為「逐層剝離」，人聲、鼓、貝斯各對前一步的殘餘混音再跑一次完整
4 軌 htdemucs_ft（每次 30–37 分鐘），輸入不同所以快取不命中。

CPU 實測 30 秒片段：htdemucs 44.5 s、htdemucs_ft 312.8 s（約 7 倍；Demucs 官方說明 ft 版約慢 4 倍、可能稍好）。

經使用者同意改為：
- **`PGM_STEM_MODE=fast`（預設）**：4 軌用 htdemucs，整首只分一次；鼓、貝斯步驟收到前一步合成的殘餘混音時，追溯回原始輸入並沿用同一份分軌。推估分軌約 8 分鐘。
- **`PGM_STEM_MODE=quality`**：原本的 htdemucs_ft 逐層剝離，行為不變。
- **分軌快取**：跨節點共用記憶體快取，加上依檔案內容 SHA-1＋模型名的磁碟快取（`PGM_STEM_CACHE_DIR`，預設 `cache/stems`；`PGM_STEM_CACHE=0` 停用），同一首歌第二次分析不再分軌。
- 逐層剝離實際帶來多少品質差異，專案內尚無量測；建立人聲／鼓真值後可用 SDR 比較兩種模式。

### 6.6 fast 模式實測與 AI 群組依序化（2026-12-12）

| 情況（05_haikuo，5 分 22 秒） | 總耗時 | 降級 |
|---|---|---|
| ft 逐層剝離 | 6720 s | CLAP |
| fast 冷啟動（鼓步驟未命中快取，已修正，未重跑驗證） | 1700 s | CLAP |
| fast 磁碟快取命中 | 445 s | CLAP |
| **fast 冷啟動（修正後，AI 依序；2026-12-12 實測）** | **794 s** | CLAP |

- 冷啟動鼓步驟重分原因：`SeparateVocalsNode` 把 instrumental 搬到 `stems/` 根目錄，路徑改變後追溯失效；以 `separator.alias_derived` 修正。修正後的實歌冷啟動因系統記憶體不足被中止，尚未驗證。
- **AI 分析群組**（BasicPitch／CREPE／InstrumentPresence／Whisper）原本併行執行：流程中 233 s；單獨依序執行僅 100 s（17／41／1.5／41 s）。各模型都會用滿 CPU 執行緒，併行互搶且記憶體峰值疊加。改為預設依序（`PGM_AI_WORKERS`，預設 1）。
- 快取命中後剩餘的較大項目：拍手／彈指事件擷取 35 s（全長 HPSS；輸出只寫入 `stems/events/` 供下載，分析流程未使用）、節拍追蹤 55 s、音質檢查 23 s。
- 2026-12-12 修正後冷啟動實測 794 s：Demucs 只跑一次（人聲步驟 414 s），鼓、貝斯步驟皆命中跨節點快取；AI 群組 188 s（CREPE 124 s，單獨量測 41 s，差異疑為同時段機器上其他程式負載，未深究）。

### 6.7 無鼓前奏整段遺失（2026-12-12 修正）與小節第一拍相位問題（未修）

**修正**：換成真 Demucs 後，05_haikuo 前約 100 秒鼓軌近乎靜音（< −78 dB），A 軌（鼓＋貝斯）節拍從 105.6 s 才開始。
`BeatFusionArbitratorNode` 原本只走訪 A 軌的拍子，B 軌（去人聲伴奏）前奏 130 多拍全被丟棄，小節表只剩 61 小節。
新增 `_fill_outside_track_a`：A 軌範圍外（前奏、尾奏、長於 2 拍的空白）改由 B 軌補，標籤依拍號由相鄰 A 拍往前／後數。

| 05_haikuo | 修正前 | 修正後 |
|---|---|---|
| 節拍範圍 | 105.6–306.1 s | 1.1–306.1 s |
| 小節數 | 61 | 94（樂團譜工具 100） |
| 第一段落起點 | 106.4 s | 3.4 s |
| 段落邊界 vs 樂團譜草稿（±3 s F） | 0.38 | 0.73 |
| 和弦根音一致 vs 樂團譜草稿 | 0.25 | 0.33 |

（「vs 樂團譜草稿」是兩套自動結果互比，不是準確度；真值要等使用者改完 golden CSV。）

**未修——小節第一拍相位**：拍子本身準（樂團譜工具 Beat This 的小節第一拍 98% 落在 PGMCraft 某拍 ±70 ms 內，誤差中位數 12 ms），
但 PGMCraft 標為第 1 拍的位置與 Beat This 相差 0–3 拍，且隨段落跳動（3→1→2→3→2→0→2→0→3），修正前即如此。
小節線錯位會連帶讓逐小節和弦、段落起點錯開，是和弦一致度低的可能原因之一。

### 6.8 接上 Beat This 校正小節第一拍（2026-12-12）

經使用者同意安裝 `beat-this` 1.1.0（＋`rotary-embedding-torch`，未動 torch／numpy）。新節點 `BeatThisDownbeatNode`
放在 `MeasureMapNode` 前，只改拍號、不動拍子時間；結果依檔案 SHA-1 存磁碟快取；無法執行時保留原拍號並記錄降級。

| 05_haikuo | 修正前 | 修正後 |
|---|---|---|
| 小節第一拍與 Beat This 一致（±150 ms） | 0.09 | **0.96**（對上 96／102，拍號 4） |
| 小節數 | 94 | 96 |
| 段落邊界與草稿完全相同（±0.5 s） | 0／8 | **5／8**，其餘 3 個各差 1 小節 |
| 段落邊界 F（±3 s） | 0.73 | 0.45（差 1 小節＝3.12 s，剛好超過門檻；應改以小節為單位評估） |
| 和弦根音一致 vs 草稿 | 0.33 | 0.36 |

觀察：相位修好後和弦一致度幾乎不變，主因應在和弦辨識本身（PGMCraft 的和弦引擎 vs 樂團譜工具的 lv-chordia）；
段落數 8 vs 草稿 14，偏少。兩項都等使用者改完 golden 真值再定優先順序。

### 6.9 接上 lv-chordia、和弦對齊依時間加權、靜音過濾改參考軌（2026-12-12）

原和弦辨識（`MusicAnalyzer.analyze_chords`）是逐小節平均 chroma 比對固定範本，未用訓練過的模型。
經使用者同意安裝 `lv-chordia` 1.1.0（無其他新相依），Windows 上整首約 34 s，結果與樂團譜工具 Docker 版逐段相同。

1. **`LvChordiaChordNode`**（KeyChordAnalysisNode 之後）：以 lv-chordia 原始段落取代範本結果，Harte 標記換成內部和弦名；
   依 SHA-1 磁碟快取；失敗保留原結果並記降級。
2. **`GridConstrainedChordNode`**：半小節主和弦原以「碰到幾段」投票，改依重疊時間加權（`_duration_weighted_chord`）。
3. **`HarmonicSilenceGateNode`**：原以 `harmonic_track_path`＋固定門檻 0.01。快速分軌只有 4 軌，和聲軌近乎只剩貝斯，
   05_haikuo 前 66 s 為 −90 dB，40／133 段和弦被清成 N/A。改以去人聲伴奏為參考、門檻＝整軌 RMS×0.03（下限 −60 dBFS）。

| 05_haikuo 和弦 vs 樂團譜草稿 | 根音 | 大小調 |
|---|---|---|
| 範本比對（原） | 0.36 | 0.22 |
| lv-chordia＋舊靜音過濾（整條流程實跑） | 0.64 | 0.63 |
| lv-chordia＋對齊小節＋新靜音過濾（和弦後段離線重跑） | **0.95** | **0.93** |
| lv-chordia 原始輸出 | 0.97 | 0.95 |

（最後兩列以 run8 的小節表離線重跑和弦後段三個節點；整條流程待記憶體充裕時再驗證。草稿本身以 lv-chordia 為基礎，
這裡的一致度偏樂觀，準確度以使用者改完的 golden 為準。）

## 7. 三首對照（2026-12-13，分支 feat/multi-song-eval）

以 05_haikuo、12_santian、13_weixiao（皆 48 kHz）跑完整流程，與樂團譜草稿比對（對照腳本見樂團譜工具 golden 資料夾說明）。
草稿由 Beat This＋lv-chordia 產生、使用者尚未修改：以下是**兩套自動結果的一致度，不是準確度**，且和弦、小節線偏樂觀。

### 7.1 新增評估：段落以小節為單位
`eval_sections_bars`：依小節第一拍把段落起點換成第幾小節，一對一配對，回報差 0／±1 小節。秒數窗對慢歌不公平
（05_haikuo 一小節 3.12 s）。`pgm_report.json` 也補上 `key_changes`、`chord_source`、`downbeat_phase_report`、`harmonic_silence_gate_report`。

### 7.2 修正：伴奏補拍改以實際時間為準（13_weixiao）
13_weixiao 的鼓＋貝斯軌整首幾乎低於能量門檻（A 軌只有 8 拍通過）。`BeatFusionArbitratorNode` 原本逐拍替換，
B 候選距上一拍過近／過遠時以「上一拍＋拍距」慣性推算，不看實際時間；誤差累積後拍子排到 322.6 s（音檔 264.5 s），
180–240 s 反而沒有拍子。改為：A 軌連續低能量區段直接採用 B 軌在該時間範圍內的實際拍子，B 無拍時才保留 A 原拍。

### 7.3 結果（修正後，整條流程實跑）

| 歌 | 小節第一拍一致 | 和弦根音／大小調 | 段落 F（0／±1 小節） | 段落數 PGM／草稿 | 轉調 |
|---|---|---|---|---|---|
| 05_haikuo | 0.96 | 0.95／0.93 | 0.40／0.70 | 8／14 | F（同） |
| 12_santian | 0.96 | 0.93／0.91 | 0.37／0.59 | 13／16 | PGM 判 6 次轉調（G→A→G→E→G→A→G），草稿整首 G |
| 13_weixiao | 0.93（修正前 0.45） | 0.86／0.86（0.65） | 0.43／0.78（0.48） | 11／13 | 起始調對；4 次轉調各晚 3–5 小節 |

### 7.4 仍待處理
- **段落偏少**（三首皆少於草稿），±1 小節 F 0.59–0.78。
- **轉調**：12_santian 是否真有轉調需真值確認；13_weixiao 轉調點系統性晚 3–5 小節。

### 7.5 修正：全曲主調改以逐段調性為準
`KeyChangeNode` 算出逐段調性後，以開頭的調號覆寫 `estimated_key`（一律大調名稱，與逐段調性同一套寫法），
原範本比對結果另存 `estimated_key_template`。離線驗證：05_haikuo F→F、12_santian D→G、13_weixiao D#→Gb，三首皆與草稿一致。
不做大小調判斷：13_weixiao 的 Gb 段 Ebm 17 次、Gb 5 次，靠和弦次數會誤判為 Eb 小調。

### 7.6 修正：曲首／曲尾缺拍以 Beat This 補上；掌聲分析改預設略過
- librosa 兩軌都漏掉安靜前奏（13_weixiao 從 8.2 s 起、247.7 s 止）。`BeatThisDownbeatNode` 先以 Beat This 的拍子補上曲首／曲尾
  （既有拍子不動），再一起校正小節第一拍。補拍數：weixiao 首 15／尾 32、santian 首 1／尾 6、haikuo 首 0／尾 14。
- `ExtractClapSnapEventsNode` 預設略過（`PGM_EXTRACT_CLAPS=1` 開啟）：輸出沒有後續節點讀取、不在交付壓縮包內，每首省約 22 s。

| 歌 | 拍子涵蓋 | 小節第一拍 | 和弦根音 | 段落 F（0／±1 小節） | 耗時（快取） |
|---|---|---|---|---|---|
| 05_haikuo | 1.1–316.9 s | 0.96→0.98 | 0.95→0.97 | 0.40／0.70 → 0.32／0.63 | 308→235 s |
| 12_santian | 0.3–264.5 s | 0.96 | 0.93 | 0.37／0.59（不變） | 296→274 s |
| 13_weixiao | 8.2→0.4 s 起 | 0.93→0.98 | 0.86→0.88 | 0.43／0.78 → 0.50／0.75 | （本輪仍含掌聲分析） |

05_haikuo 段落少偵測到 1 個邊界（7→6），屬段落切分本身的不穩定，留待真值修正後一併處理。

## 8. 六首對照（2026-12-13）：另加 3 首未調過的歌，和弦改用人寫的譜當答案

和弦答案：`D`＝使用者 Drive 手寫／出版譜（依演奏順序整理成和弦序列，以樂團譜工具 webchords 對齊時間），`W`＝網路譜。
小節第一拍、段落仍是與樂團譜草稿互比（一致度，非準確度）。

### 8.1 修正：Beat This 小節第一拍大多對不上時，改用 Beat This 整組拍子
04_butterfly：我方拍子半速（85 vs 165 BPM，使用者手寫譜標 165）且落在反拍，Beat This 小節第一拍只對上 5/165，
原本推出拍號 10、只有 78 小節。`BeatThisDownbeatNode` 在對上不到一半（`min_match_ratio=0.5`）時改用 Beat This 拍子。
其餘 5 首對上 98% 以上，不觸發。

### 8.2 結果

| 歌 | 小節第一拍 | 和弦根音（對答案） | 答案 | 段落 F（±1 小節） | 段落數 PGM／草稿 |
|---|---|---|---|---|---|
| 03_aiqing | 0.97 | 0.97 | D | 0.80 | 11／11 |
| 04_butterfly | 0.01→0.94 | 0.76→0.96 | W | 0.43→0.36 | 20／15 |
| 05_haikuo | 0.98 | 0.96 | D | 0.63 | 7／14 |
| 12_santian | 0.96 | 0.88（大小調 0.83） | D | 0.59 | 13／16 |
| 13_weixiao | 0.98 | 0.90 | W | 0.75 | 11／14 |
| 14_meifei | 0.87 | 0.83 | D（原版譜） | 0.61 | 10／15 |

### 8.3 待確認／待處理
- **段落**仍是最弱項，且方向不一：haikuo 太少（7／14）、butterfly 太多（20／15）。
- **14_meifei**：草稿前 60 s 小節長約 4.2 s（開頭慢段），PGM 全曲 1.74 s；PGM 開頭 16 小節判為 D 調、草稿全曲 F。需聽音檔確認 Plus 版開頭。
- **12_santian** 和弦對使用者譜 0.88，低於其他首；多判的 6 次轉調仍待確認。

### 8.4 段落：多分群數投票（離線實驗，六首、以草稿段落為參照）

| 做法 | ±0 小節 F | ±1 小節 F |
|---|---|---|
| 現行 Laplacian（k=6、最短 4 小節） | 0.358 | 0.626 |
| 只調 k／最短段長（k=4–8） | 0.20–0.43 | 0.33–0.66，各首忽高忽低 |
| 逐小節新奇度（分軌能量＋和弦＋MFCC，checkerboard） | 0.11–0.28 | 0.18–0.41 |
| 邊界對齊 4 小節樂句格線 | 下降 | 下降 |
| **多分群數投票**（k=4,5,6,7,8,10；票數 ≥0.4） | **0.410** | **0.663** |

採用投票版（`structure.laplacian_segments_vote`）。改善幅度小、只有 6 首，仍在誤差範圍邊緣；
Laplacian 這條路的上限約 0.65。草稿段落由 All-In-One 產生，要再大幅提升可考慮接 All-In-One
（只能在 Docker／Linux 跑；且與草稿比對會自我印證，需以使用者手寫譜的段落另做驗證）。

### 8.5 以使用者手寫譜的段落為答案（2026-12-13）

§8.4 的參照是 All-In-One 產生的草稿，可能自我印證。改用使用者 Drive 手寫譜：逐小節級數以 DTW 對齊草稿小節，
換算段落起點；只評估譜與影片版對得上的時間窗（影片多反覆、開頭非演奏的部分排除）。
三天三夜有轉調與 D.S./Coda 未展開，未納入。

| 歌（答案邊界數） | 草稿 All-In-One | 舊版 k=6 | 投票版 |
|---|---|---|---|
| 03 愛情（10） | 0.90 / 0.90 | 0.70 / 0.90 | 0.57 / 0.86 |
| 05 海闊天空（9） | 0.63 / 0.95 | 0.71 / 0.71 | 0.80 / 0.80 |
| 10 如果可以（8） | 0.73 / 0.73 | 0.46 / 0.62 | 0.35 / 0.71 |
| 14 眉飛色舞（11） | 0.83 / 0.83 | 0.32 / 0.84 | 0.63 / 0.84 |
| 15 紅蓮華（5） | 0.67 / 0.67 | 0.60 / 0.60 | 0.55 / 0.55 |
| **平均** | **0.75 / 0.82** | 0.56 / 0.73 | 0.58 / 0.75 |

（格式：±0 小節 F / ±1 小節 F）

結論：投票版對舊版 +0.02，兩首升兩首降，屬雜訊範圍，**不能宣稱改善**；保留投票版的理由只剩「不比舊版差、
各 k 結果較穩定」。All-In-One 在人工答案上明顯較好（±0 小節差約 0.17），段落要實質進步應接 All-In-One
（Docker／Linux）或其輸出。答案檔在樂團譜草稿 `tool/userchart/*.bars.txt`（本 repo 外）。

### 8.7 樂器進出：整首 6 軌分離＋PANNs 弦樂（2026-12-13，分支 feat/inst-6stem）

答案：使用者手寫譜 5 首（03 愛情、05 海闊天空、10 如果可以、14 美斐、15 紅蓮華）上明確寫出的樂器標記，
逐段「有／沒有」共 130 筆（另補 4 筆海闊天空前段無弦樂）。檔案在樂團譜草稿 `tool/userchart/instrument_truth.json`（本 repo 外）。
判定：段落內 ≥50% 小節在場算「有」。

改動前的問題：PGM 只判得出人聲、鼓、貝斯；吉他／鋼琴分軌只在逐層拆樂器時偶爾產生，`stringss/strings.wav` 是全靜音佔位。
PANNs 弦樂分數在 4 軌 other 上分不開（可驗證 14 筆只對 8），必須先拿掉吉他、鋼琴（6 軌的 other）。

做法（`InstrumentPresenceNode`）：
- 整首 htdemucs_6s 分離，吉他、鋼琴、Kb 改用 6 軌分軌（`PGM_INST_6STEM=0` 關閉；失敗時沿用原分軌，不用假分軌）。
- 弦樂：`pgm_craft/strings_tag.py` 對 6 軌 other 逐小節跑 PANNs（Cnn14），`band_chart.strings_activity` 以 5 小節中位數 ≥ 0.02
  且 other 有聲判定，**疊加**在 Kb 上（互斥歸類會讓鍵盤從 27/30 掉到 24/30）。門檻 0.02 為事先固定值。
- 需要 `panns_inference` 與 `~/panns_data/Cnn14_mAP=0.431.pth`（套件用 wget 下載，Windows 需手動 curl）；缺少時略過弦樂。

離線模擬（5 首，6 軌分軌與 PANNs 分數取自草稿流程，對應到 PGM 小節）：

| | Vo | Dr | Bs | Gtr | Keys | Str | 全部 |
|---|---|---|---|---|---|---|---|
| 改動前（只有 Vo/Dr/Bs） | 28/28 | 17/21 | 13/14 | — | — | — | — |
| 6 軌，無弦樂判斷 | 28/28 | 17/21 | 13/14 | 16/18 | 27/30 | 4/19 | 105/130 = 0.81 |
| 6 軌＋弦樂互斥 0.02 | 28/28 | 17/21 | 13/14 | 16/18 | 24/30 | 14/19 | 112/130 = 0.86 |
| **6 軌＋弦樂疊加 0.02（採用）** | 28/28 | 17/21 | 13/14 | 16/18 | 27/30 | **14/19** | **115/130 = 0.88** |

觀察（不採用，以免對答案調門檻）：疊加門檻 0.015 → Str 17/19，0.01 → 18/19。

實機（海闊天空完整流程）：47 筆對 44，弦樂 8/8（4 段有、4 段無皆對）。錯的 3 筆：鼓 2 筆為樂團編曲加鼓（原曲該段鼓分軌
−76～−85 dB），貝斯 1 筆為譜與影片版本不一致。成本：6 軌分離 CPU 約 6 分鐘（有分軌快取後免費），PANNs 約 1 分鐘。

剩餘錯誤：弦樂漏判集中在愛情（副歌弦樂被鋼琴、合成器蓋住）與紅蓮華間奏；鍵盤漏判在美斐前奏（In2、In3）。
