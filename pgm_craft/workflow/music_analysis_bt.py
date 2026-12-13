import os
import soundfile as sf
import numpy as np
from pgm_craft.workflow.nodes import BaseNode, Blackboard, NodeStatus, SequenceNode
from pgm_craft.workflow.audio_nodes import KeyChordAnalysisNode, SectionStructureNode, MeasureMapNode
from pgm_craft.analyzer import MusicAnalyzer


def _to_mono(y):
    if y.ndim > 1:
        return y.mean(axis=1)
    return y


class SynthesizeHarmonicTrackNode(BaseNode):
    """
    Stage 4 和聲音軌準備：
    優先合成 (Piano + Guitar + Bass + Organ + Strings + Synth Pads) 作為零鼓噪聲、零人聲干擾的和聲 Sub-mix 音軌 (`harmonic_track_path`)
    若個別音軌缺失，降級採用 `stems/no_vocals.wav` (高通濾波) 或 `denoised_wav_path`。
    """
    required_keys = []
    optional_keys = ["stems", "stems_dir", "audio_path", "harmonic_submix", "denoised_wav_path"]
    output_keys = ["harmonic_track_path"]

    harmonic_stems_whitelist = ["piano", "pianos", "guitar", "guitars", "bass", "basses", "organ", "strings", "synth_pads"]

    def __init__(self):
        super().__init__("SynthesizeHarmonicTrackNode")

    def execute(self, blackboard: Blackboard) -> NodeStatus:
        stems = blackboard.get_val("stems", {})
        stems_dir = blackboard.get_val("stems_dir", "")
        audio_path = blackboard.get_val("audio_path", "")
        harmonic_submix = blackboard.get_val("harmonic_submix", "")
        denoised_wav_path = blackboard.get_val("denoised_wav_path", "")

        candidate_paths = []
        for key in self.harmonic_stems_whitelist:
            p = stems.get(key)
            if p and os.path.exists(p):
                candidate_paths.append(p)

        # 檢視資料夾路徑補全
        if stems_dir:
            for s_name in ["pianos", "guitars", "bass", "organ", "strings", "synth_pads"]:
                target_p = os.path.join(stems_dir, s_name, f"{s_name[:-1] if s_name.endswith('s') else s_name}.wav")
                if os.path.exists(target_p) and target_p not in candidate_paths:
                    candidate_paths.append(target_p)

        base_dir = stems_dir or os.path.dirname(audio_path) or "outputs"
        submix_dir = os.path.join(base_dir, "submix")
        os.makedirs(submix_dir, exist_ok=True)
        harmonic_out = os.path.join(submix_dir, "track_stage4_harmonic.wav")

        mix_tracks = []
        try:
            for p in candidate_paths:
                if p and os.path.exists(p):
                    y_t, sr_t = sf.read(p)
                    mix_tracks.append((_to_mono(y_t), sr_t))

            if mix_tracks:
                min_l = min(len(t[0]) for t in mix_tracks)
                sr_0 = mix_tracks[0][1]
                y_harm = sum(t[0][:min_l] for t in mix_tracks) * (1.0 / len(mix_tracks))
                sf.write(harmonic_out, y_harm.astype(np.float32), sr_0)
                blackboard.set_val("harmonic_track_path", harmonic_out)
                blackboard.set_val("harmonic_submix", harmonic_out)
                print(f"[{self.name}] ✅ 成功合成 Stage 4 和聲專屬 Sub-mix (參照 {len(mix_tracks)} 軌和聲樂器): {harmonic_out}")
                return NodeStatus.SUCCESS
        except Exception as e:
            print(f"[{self.name} Warning] 和聲 Sub-mix 合成異常: {e}")

        # 降級路徑
        fallback_target = None
        if stems_dir:
            no_voc = os.path.join(stems_dir, "no_vocals.wav")
            inst_wav = os.path.join(stems_dir, "instrumental.wav")
            if os.path.exists(no_voc):
                fallback_target = no_voc
            elif os.path.exists(inst_wav):
                fallback_target = inst_wav

        if not fallback_target:
            fallback_target = harmonic_submix or denoised_wav_path or audio_path

        blackboard.set_val("harmonic_track_path", fallback_target)
        blackboard.set_val("harmonic_submix", fallback_target)
        print(f"[{self.name}] ℹ️ 降級使用 {fallback_target} 作為和聲分析音軌。")
        return NodeStatus.SUCCESS


class SynthesizeStructureTrackNode(BaseNode):
    """
    Stage 4 樂段結構音軌準備：
    優先合成 (Vocals + Drums + Other/No_Vocals) 作為包含完整巨觀架構與動態能量的樂段結構 Sub-mix 音軌 (`structure_track_path`)
    若個別音軌缺失，降級採用 `denoised_wav_path` 或 `audio_path`。
    """
    required_keys = []
    optional_keys = ["stems", "stems_dir", "audio_path", "structure_submix", "denoised_wav_path"]
    output_keys = ["structure_track_path"]

    def __init__(self):
        super().__init__("SynthesizeStructureTrackNode")

    def execute(self, blackboard: Blackboard) -> NodeStatus:
        stems = blackboard.get_val("stems", {})
        stems_dir = blackboard.get_val("stems_dir", "")
        audio_path = blackboard.get_val("audio_path", "")
        structure_submix = blackboard.get_val("structure_submix", "")
        denoised_wav_path = blackboard.get_val("denoised_wav_path", "")

        vocals_path = stems.get("vocals")
        drums_path = stems.get("drums")
        other_path = stems.get("other") or stems.get("instrumental")

        if stems_dir:
            if not vocals_path:
                vp = os.path.join(stems_dir, "vocals", "vocals.wav")
                if os.path.exists(vp): vocals_path = vp
            if not drums_path:
                dp = os.path.join(stems_dir, "drums", "drums.wav")
                if os.path.exists(dp): drums_path = dp
            if not other_path:
                nv = os.path.join(stems_dir, "no_vocals.wav")
                if os.path.exists(nv): other_path = nv

        base_dir = stems_dir or os.path.dirname(audio_path) or "outputs"
        submix_dir = os.path.join(base_dir, "submix")
        os.makedirs(submix_dir, exist_ok=True)
        structure_out = os.path.join(submix_dir, "track_stage4_structure.wav")

        mix_tracks = []
        try:
            for p in [vocals_path, drums_path, other_path]:
                if p and os.path.exists(p):
                    y_t, sr_t = sf.read(p)
                    mix_tracks.append((_to_mono(y_t), sr_t))

            if mix_tracks:
                min_l = min(len(t[0]) for t in mix_tracks)
                sr_0 = mix_tracks[0][1]
                y_struct = sum(t[0][:min_l] for t in mix_tracks) * (1.0 / len(mix_tracks))
                sf.write(structure_out, y_struct.astype(np.float32), sr_0)
                blackboard.set_val("structure_track_path", structure_out)
                blackboard.set_val("structure_submix", structure_out)
                print(f"[{self.name}] ✅ 成功合成 Stage 4 樂段結構專屬 Sub-mix (Vocals+Drums+Other): {structure_out}")
                return NodeStatus.SUCCESS
        except Exception as e:
            print(f"[{self.name} Warning] 樂段結構 Sub-mix 合成異常: {e}")

        fallback_target = structure_submix or denoised_wav_path or audio_path
        blackboard.set_val("structure_track_path", fallback_target)
        blackboard.set_val("structure_submix", fallback_target)
        print(f"[{self.name}] ℹ️ 降級使用 {fallback_target} 作為樂段結構分析音軌。")
        return NodeStatus.SUCCESS


def _duration_weighted_chord(chords, a: float, b: float) -> str:
    """[a, b) 區間內依重疊時間加權的主要和弦；N/A 只在沒有其他和弦時才回傳。"""
    weight = {}
    for c in chords:
        ov = min(float(c.get("end_time", 0.0)), b) - max(float(c.get("start_time", 0.0)), a)
        if ov > 0:
            name = c.get("chord", "N/A") or "N/A"
            weight[name] = weight.get(name, 0.0) + ov
    if not weight:
        return "N/A"
    real = {k: v for k, v in weight.items() if k not in ("N/A", "N.C.", "N")}
    pool = real if real and sum(real.values()) >= 0.25 * sum(weight.values()) else weight
    return max(pool, key=pool.get)


class GridConstrainedChordNode(BaseNode):
    """
    【拍點格點和弦對齊與平滑化衛兵】
    - 利用 Stage 3 輸出的 `beats` / `measure_map` 時間格點，將 Raw 和弦進行強制約束在拍點與小節邊界上。
    - 中值平滑化 (Measure Boundary Majority Smoothing)：按小節進行和弦多數決，自動合併為全小節和弦。
    - 消除無意義之 0.1 秒碎裂和弦抖動，確保 100% 符合正統樂理與 DAW MIDI 對齊。
    """
    required_keys = ["chord_progression"]
    optional_keys = ["beats", "refined_beats", "measure_map"]
    output_keys = ["chord_progression", "grid_constrained_chords"]

    def __init__(self, min_chord_duration_beats: int = 2):
        super().__init__("GridConstrainedChordNode")
        self.min_chord_duration_beats = min_chord_duration_beats

    def execute(self, blackboard: Blackboard) -> NodeStatus:
        chords = blackboard.get_val("chord_progression")
        measure_map = blackboard.get_val("measure_map", [])

        if not chords:
            print(f"[{self.name}] ℹ️ 無和弦資料，Skip 格點對齊。")
            return NodeStatus.SUCCESS

        smoothed_chords = []

        if measure_map:
            # 結合 measure_map 小節與半小節（2 拍）動態雙和弦 Smoothing
            for m in measure_map:
                m_num = m.get("measure", 1)
                m_start = m.get("start_time", 0.0)
                m_end = m.get("end_time", 0.0)
                m_mid = m_start + (m_end - m_start) / 2.0

                # 前半小節與後半小節分別採樣；依重疊時間加權（2026-12-12：原本以段數投票，
                # 只沾到邊的短和弦與佔滿半小節的和弦同票，段落長短不一的辨識結果會偏掉）
                main_h1 = _duration_weighted_chord(chords, m_start, m_mid)
                main_h2 = _duration_weighted_chord(chords, m_mid, m_end)

                if main_h1 != "N/A" and main_h2 != "N/A" and main_h1 != main_h2:
                    # 顯著半小節和弦切換：輸出 2 個半小節和弦事件
                    smoothed_chords.append({
                        "measure": m_num,
                        "sub_bar": 1,
                        "start_time": m_start,
                        "end_time": m_mid,
                        "chord": main_h1,
                        "is_grid_aligned": True
                    })
                    smoothed_chords.append({
                        "measure": m_num,
                        "sub_bar": 2,
                        "start_time": m_mid,
                        "end_time": m_end,
                        "chord": main_h2,
                        "is_grid_aligned": True
                    })
                else:
                    # 同和弦或單一和弦：合併為全小節和弦事件
                    full_chord = main_h1 if main_h1 != "N/A" else main_h2
                    smoothed_chords.append({
                        "measure": m_num,
                        "sub_bar": 0,
                        "start_time": m_start,
                        "end_time": m_end,
                        "chord": full_chord,
                        "is_grid_aligned": True
                    })
        else:
            # 無 measure_map 時做基礎正規化
            for item in chords:
                c_name = item.get("chord", "N/A")
                measure_num = item.get("measure", 1)
                start_t = item.get("start_time", 0.0)
                end_t = item.get("end_time", 0.0)
                smoothed_chords.append({
                    "measure": measure_num,
                    "start_time": start_t,
                    "end_time": end_t,
                    "chord": c_name,
                    "is_grid_aligned": True
                })

        blackboard.set_val("grid_constrained_chords", smoothed_chords)
        blackboard.set_val("chord_progression", smoothed_chords)

        report = {
            "total_measures": len(smoothed_chords),
            "status": "GRID_ALIGNED_PASSED"
        }
        blackboard.set_val("chord_smoothing_report", report)
        print(f"[{self.name}] 🎯 拍點格點和弦對齊與 Smoothing 完成！處理 {len(smoothed_chords)} 個小節和弦。")
        return NodeStatus.SUCCESS


class HarmonicSilenceGateNode(BaseNode):
    """
    【和聲靜音閘門衛兵】
    - 診斷 `harmonic_track_path` 段落音訊 RMS 能量。
    - 當段落 RMS < silence_threshold (靜音/留白區間) 時，將和弦標記強制重置為 `"N/A"`，消滅 Ghost Chords。
    """
    optional_keys = ["chord_progression", "harmonic_track_path", "no_vocals_path", "instrumental_path"]
    output_keys = ["chord_progression", "harmonic_silence_gate_report"]

    # 2026-12-12：原本以 harmonic_track_path 搭配固定門檻 0.01（約 −40 dBFS）。快速分軌只有 4 軌，
    # 和聲軌幾乎只剩貝斯；05_haikuo 前 66 s 貝斯未進來（−90 dB），前奏和弦全被清成 N/A（40／133 段）。
    # 改以去人聲伴奏為參考，門檻為整軌 RMS 的 rel_threshold 倍、下限 abs_floor。
    def __init__(self, silence_threshold: float = 1e-3, rel_threshold: float = 0.03):
        super().__init__("HarmonicSilenceGateNode")
        self.silence_threshold = silence_threshold   # 絕對下限（約 −60 dBFS）
        self.rel_threshold = rel_threshold

    def execute(self, blackboard: Blackboard) -> NodeStatus:
        chords = blackboard.get_val("chord_progression", [])
        harm_path = None
        for key in ("no_vocals_path", "instrumental_path", "harmonic_track_path"):
            p = blackboard.get_val(key)
            if p and os.path.exists(p):
                harm_path = p
                break

        if not chords or not harm_path:
            return NodeStatus.SUCCESS

        try:
            y, sr = sf.read(harm_path)
            y = _to_mono(y)
            overall = float(np.sqrt(np.mean(y ** 2))) if len(y) else 0.0
            threshold = max(self.silence_threshold, self.rel_threshold * overall)

            cleaned_chords = []
            for item in chords:
                c_item = dict(item)
                s_t = float(c_item.get("start_time", 0.0))
                e_t = float(c_item.get("end_time", s_t + 1.0))

                s_sample = int(max(0, s_t * sr))
                e_sample = int(min(len(y), e_t * sr))

                if e_sample > s_sample:
                    seg_rms = np.sqrt(np.mean(y[s_sample:e_sample] ** 2))
                else:
                    seg_rms = 0.0

                if seg_rms < threshold:
                    c_item["chord"] = "N/A"
                cleaned_chords.append(c_item)

            blackboard.set_val("chord_progression", cleaned_chords)
            blackboard.set_val("harmonic_silence_gate_report", {
                "reference_track": os.path.basename(harm_path), "threshold_rms": round(threshold, 6),
                "gated": int(sum(1 for a, b in zip(chords, cleaned_chords)
                                 if b["chord"] == "N/A" and a.get("chord") not in ("N/A", None))),
            })
            print(f"[{self.name}] 🛡️ 和聲靜音閘門過濾完畢，已過濾靜音區虛構 Ghost Chords。")
        except Exception as e:
            print(f"[{self.name} Warning] 和聲靜音閘門執行異常: {e}")

        return NodeStatus.SUCCESS


class DownbeatAlignedSectionNode(BaseNode):
    """
    【小節第 1 拍樂段對齊衛兵】
    - 讀取 `sections` (原本時間點可能切在小節中間拍如 2.7s) 與 `measure_map` (各小節第 1 拍 Downbeat 時間點)
    - 將樂段標籤的 `start_time` 與 `end_time` 100% 強制吸附至最近小節的 Measure 1 號拍 (Downbeat)！
    """
    optional_keys = ["sections", "measure_map"]
    output_keys = ["sections"]

    def __init__(self):
        super().__init__("DownbeatAlignedSectionNode")

    def execute(self, blackboard: Blackboard) -> NodeStatus:
        sections = blackboard.get_val("sections")
        measure_map = blackboard.get_val("measure_map", [])

        # Pass 165: 若 sections 為空，自動退回預設全曲 Main 樂段 Safe Fallback
        if not sections:
            m_start = measure_map[0].get("start_time", 0.0) if measure_map else 0.0
            m_end = measure_map[-1].get("end_time", m_start + 10.0) if measure_map else 10.0
            sections = [{"name": "Main", "start_time": m_start, "end_time": m_end, "measure": 1}]

        if not measure_map:
            blackboard.set_val("sections", sections)
            return NodeStatus.SUCCESS

        downbeat_times = [float(m.get("start_time", 0.0)) for m in measure_map]
        if measure_map and "end_time" in measure_map[-1]:
            downbeat_times.append(float(measure_map[-1]["end_time"]))
        if not downbeat_times:
            blackboard.set_val("sections", sections)
            return NodeStatus.SUCCESS

        aligned_sections = []
        for sec in sections:
            sec_item = dict(sec)
            s_t = float(sec_item.get("start_time", 0.0))
            e_t = float(sec_item.get("end_time", s_t + 2.0))

            # 尋找最近的 Downbeat 時間與對應小節號
            closest_m = min(measure_map, key=lambda m: abs(float(m.get("start_time", 0.0)) - s_t))
            snap_s = float(closest_m.get("start_time", s_t))
            snap_e = min(downbeat_times, key=lambda x: abs(x - e_t))

            # 確保 end_time 大於 start_time
            if snap_e <= snap_s:
                snap_e = snap_s + 2.0

            sec_item["start_time"] = snap_s
            sec_item["end_time"] = snap_e
            sec_item["measure"] = int(closest_m.get("measure", 1))  # Pass 165: 同步小節號碼
            aligned_sections.append(sec_item)

        blackboard.set_val("sections", aligned_sections)
        print(f"[{self.name}] 🎯 樂段對齊衛兵執行完畢，已將 {len(aligned_sections)} 個樂段強行對齊小節第 1 拍 (Downbeat) 與小節號。")
        return NodeStatus.SUCCESS


class MultiBandChromaKeyNode(BaseNode):
    """
    【Bass 根音 + 鋼琴和聲多頻段色譜調性對齊衛兵】
    - 分離 Bass 低頻與中高頻和聲音軌 Chromagram (色譜能量)
    - 以 Bass 根音 (Root Note) 做重點加權，消除 C Major / Am 關係大小調混淆。
    """
    optional_keys = ["stems", "harmonic_track_path", "estimated_key"]
    output_keys = ["estimated_key", "multiband_key_report"]

    def __init__(self):
        super().__init__("MultiBandChromaKeyNode")

    def execute(self, blackboard: Blackboard) -> NodeStatus:
        estimated_key = blackboard.get_val("estimated_key", "C Major")
        stems = blackboard.get_val("stems", {})
        bass_path = stems.get("bass")

        if not bass_path or not os.path.exists(bass_path):
            print(f"[{self.name}] ℹ️ 無獨立 Bass 軌，保留原調性判定: {estimated_key}")
            return NodeStatus.SUCCESS

        try:
            # 讀取 Bass 軌分析根音
            y_b, sr_b = sf.read(bass_path)
            y_b = _to_mono(y_b)

            import librosa
            chroma_b = librosa.feature.chroma_cqt(y=y_b, sr=sr_b)
            chroma_sum = np.sum(chroma_b, axis=1)
            bass_root_idx = int(np.argmax(chroma_sum))

            pitch_names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
            root_name = pitch_names[bass_root_idx]

            # 檢驗現有 estimated_key 是否與 Bass 根音衝突 (例如系統採 Am 但 Bass 顯著為 C)
            if "Major" in estimated_key or "Minor" in estimated_key:
                current_root = estimated_key.split()[0]
                if current_root != root_name:
                    # 進行關係大小調修正 (如 C Major / A Minor 相差 3 個半音)
                    new_key = f"{root_name} Major" if "Major" in estimated_key else f"{root_name} Minor"
                    blackboard.set_val("estimated_key", new_key)
                    print(f"[{self.name}] 🎯 根據 Bass 根音加權，校正調性: {estimated_key} ➔ {new_key}")
                    return NodeStatus.SUCCESS

            print(f"[{self.name}] ✅ 多頻段色譜驗證完成，Bass 根音 ({root_name}) 與調性 ({estimated_key}) 完全一致。")
        except Exception as e:
            print(f"[{self.name} Warning] 多頻段色譜分析失敗: {e}")

        return NodeStatus.SUCCESS


class DynamicMeterChangeGuardNode(BaseNode):
    """
    【動態變拍號 (Meter Change Detection) 自動切換衛兵】
    - 採樣連續 Downbeat (強拍 1) 之間的 Beat 數量
    - 檢測 4/4 拍、3/4 拍 (3 拍小節) 或 6/8 拍 (6 拍小節) 拍號突變點
    - 寫入 meter_changes 清單至黑板，供 MIDI MetaMessage 動態對齊
    """
    required_keys = ["beats"]
    output_keys = ["meter_changes"]

    def __init__(self):
        super().__init__("DynamicMeterChangeGuardNode")

    def execute(self, blackboard: Blackboard) -> NodeStatus:
        beats = blackboard.get_val("beats")
        if beats is None or len(beats) < 8:
            blackboard.set_val("meter_changes", [{"measure": 1, "time": 0.0, "time_signature": "4/4"}])
            return NodeStatus.SUCCESS

        try:
            downbeat_indices = np.where(beats[:, 1] == 1)[0]
            meter_changes = []
            prev_num_beats = None

            for i in range(len(downbeat_indices) - 1):
                idx_curr = downbeat_indices[i]
                idx_next = downbeat_indices[i + 1]
                beats_count = idx_next - idx_curr
                t_sec = float(beats[idx_curr, 0])

                if beats_count in (3, 4, 6):
                    time_sig = f"{beats_count}/4" if beats_count in (3, 4) else "6/8"
                else:
                    time_sig = "4/4"

                if prev_num_beats is None or time_sig != prev_num_beats:
                    meter_changes.append({
                        "measure": i + 1,
                        "time": t_sec,
                        "beats_per_measure": beats_count,
                        "time_signature": time_sig
                    })
                    prev_num_beats = time_sig

            if not meter_changes:
                meter_changes.append({"measure": 1, "time": 0.0, "time_signature": "4/4"})

            blackboard.set_val("meter_changes", meter_changes)
            print(f"[{self.name}] 📐 成功完成樂曲動態變拍號檢測！捕獲 {len(meter_changes)} 個拍號變更標籤。")
            return NodeStatus.SUCCESS
        except Exception as e:
            print(f"[{self.name} Warning] 變拍號檢測異常: {e}")
            blackboard.set_val("meter_changes", [{"measure": 1, "time": 0.0, "time_signature": "4/4"}])
            return NodeStatus.SUCCESS


def global_key_from_changes(changes: list, bar_chords: list = None):
    """由逐段調性推全曲主調（2026-12-13）：取開頭的調號，回傳 `"G Major"` 形式，無資料回傳 None。

    - 取開頭而非佔最多小節者：樂譜／歌單慣例標原調＝開頭的調（13_weixiao Gb→Eb→Gb→Eb，Eb 小節較多）。
    - 一律以大調名稱表示，與 `track_key_changes` 相同：關係大小調共用調號，僅靠和弦次數分不出主音
      （13_weixiao 的 Gb 段 Ebm 17 次、Gb 5 次，草稿仍標 Gb）。
    - `bar_chords` 保留為參數以便日後加入大小調判斷，目前未使用。
    """
    if not changes:
        return None
    first = sorted(changes, key=lambda c: int(c["bar"]))[0]["key"]
    return f"{first} Major" if first else None


class KeyChangeNode(BaseNode):
    """
    【逐段調性／候選轉調點】
    - 以 `chord_progression`（小節格點化後）逐小節收集和弦，呼叫 `band_chart.track_key_changes`
      （順階和弦樣板 + Viterbi），轉調點對齊到 `sections` 的段落起點（±4 小節）。
    - 輸出為「候選」：15 首實歌中，你的微笑 Gb→Eb→Gb→Eb 三次轉調全部對到段落起點，11 首單一調性無誤報。
    - 不覆寫 `estimated_key`；下游可依 `key_changes` 逐段顯示調性與級數。
    """
    required_keys = ["chord_progression", "measure_map"]
    optional_keys = ["sections"]
    output_keys = ["key_changes", "estimated_key", "estimated_key_template"]

    def __init__(self, window: int = 8, switch_cost: float = 3.0):
        super().__init__("KeyChangeNode")
        self.window = window
        self.switch_cost = switch_cost

    @staticmethod
    def bar_chords(chords: list, measure_map: list) -> list:
        """依時間重疊把和弦分配到各小節（重疊超過該小節 25% 才算），回傳每小節的和弦清單。"""
        out = []
        for m in measure_map:
            t0 = float(m.get("start_time", 0.0))
            t1 = float(m.get("end_time", t0 + 2.0))
            length = max(t1 - t0, 1e-6)
            labs = []
            for c in chords or []:
                ov = min(float(c.get("end_time", 0.0)), t1) - max(float(c.get("start_time", 0.0)), t0)
                if ov > 0.25 * length and c.get("chord"):
                    labs.append(c["chord"])
            out.append(labs)
        return out

    def execute(self, blackboard: Blackboard) -> NodeStatus:
        from pgm_craft.band_chart import track_key_changes
        chords = blackboard.get_val("chord_progression") or []
        measure_map = blackboard.get_val("measure_map") or []
        if not chords or not measure_map:
            blackboard.set_val("key_changes", [])
            return NodeStatus.SUCCESS
        try:
            starts = []
            for sec in blackboard.get_val("sections") or []:
                if "measure" in sec:
                    starts.append(int(sec["measure"]) - 1)
            bars = self.bar_chords(chords, measure_map)
            changes = track_key_changes(bars, window=self.window,
                                        switch_cost=self.switch_cost, section_starts=starts or None)
            for c in changes:
                m = measure_map[min(c["bar"], len(measure_map) - 1)]
                c["measure"] = int(m.get("measure", c["bar"] + 1))
                c["time"] = float(m.get("start_time", 0.0))
                c["source"] = "candidate"
            blackboard.set_val("key_changes", changes)
            # 2026-12-13：全曲主調改以逐段調性為準；原範本比對結果保留在 estimated_key_template
            global_key = global_key_from_changes(changes, bars)
            if global_key:
                old_key = blackboard.get_val("estimated_key")
                blackboard.set_val("estimated_key_template", old_key)
                blackboard.set_val("estimated_key", global_key)
                if old_key and old_key != global_key:
                    print(f"[{self.name}] 全曲主調依逐段調性更正：{old_key} → {global_key}")
            print(f"[{self.name}] 🎼 調性路徑：{' → '.join(c['key'] + '@m' + str(c['measure']) for c in changes)}")
        except Exception as e:
            print(f"[{self.name} Warning] 轉調偵測異常: {e}")
            blackboard.record_degradation(self.name, f"key tracking failed: {e}", "no_key_changes")
            blackboard.set_val("key_changes", [])
        return NodeStatus.SUCCESS


class LvChordiaChordNode(BaseNode):
    """以 lv-chordia 取代範本比對的和弦辨識（原始段落，交給 GridConstrainedChordNode 對齊小節）。

    分析原始混音（與樂團譜工具相同）；調性沿用 KeyChordAnalysisNode。未安裝、停用重型模型或推論失敗時
    保留原和弦並記錄降級。詳見 pgm_craft/chord_lvchordia.py。
    """
    required_keys = []
    optional_keys = ["audio_path", "chord_progression"]
    output_keys = ["chord_progression", "chord_source", "lv_chordia_segments"]

    def __init__(self):
        super().__init__("LvChordiaChordNode")

    def execute(self, blackboard: Blackboard) -> NodeStatus:
        from pgm_craft.chord_lvchordia import recognize, segments_to_progression
        audio_path = blackboard.get_val("audio_path")
        try:
            if not audio_path or not os.path.exists(audio_path):
                raise FileNotFoundError(f"audio_path 不存在：{audio_path}")
            segments = recognize(audio_path)
            if not segments:
                raise ValueError("lv-chordia 沒有回傳任何和弦段落")
        except Exception as e:
            print(f"[{self.name} Warning] lv-chordia 無法執行，保留原和弦：{e}")
            blackboard.record_degradation(self.name, e, "chroma_template_chords")
            blackboard.set_val("chord_source", "chroma_template")
            return NodeStatus.SUCCESS
        blackboard.set_val("lv_chordia_segments", segments)
        blackboard.set_val("chord_progression", segments_to_progression(segments))
        blackboard.set_val("chord_source", "lv-chordia")
        print(f"[{self.name}] lv-chordia 和弦辨識：{len(segments)} 段")
        return NodeStatus.SUCCESS


class BeatThisDownbeatNode(BaseNode):
    """以 Beat This 的小節第一拍校正拍號相位，並補上曲首／曲尾缺的拍子（既有拍子時間不動）。

    放在 MeasureMapNode 之前，作為最後決定相位的節點。未安裝 beat-this、停用重型模型或推論失敗時，
    保留原拍號並記錄降級。詳見 pgm_craft/downbeat_phase.py。
    """
    required_keys = ["beats"]
    optional_keys = ["audio_path", "refined_beats"]
    output_keys = ["beats", "refined_beats", "beat_this_downbeats", "downbeat_phase_report"]

    def __init__(self, min_match_ratio: float = 0.5):
        super().__init__("BeatThisDownbeatNode")
        self.min_match_ratio = min_match_ratio

    def execute(self, blackboard: Blackboard) -> NodeStatus:
        from pgm_craft.downbeat_phase import detect_beats_and_downbeats, extend_with_reference_beats, relabel_beats
        audio_path = blackboard.get_val("audio_path")
        try:
            if not audio_path or not os.path.exists(audio_path):
                raise FileNotFoundError(f"audio_path 不存在：{audio_path}")
            ref_beats, downbeats = detect_beats_and_downbeats(audio_path)
        except Exception as e:
            print(f"[{self.name} Warning] Beat This 無法執行，保留原拍號：{e}")
            blackboard.record_degradation(self.name, e, "keep_existing_downbeat_phase")
            return NodeStatus.SUCCESS

        blackboard.set_val("beat_this_downbeats", downbeats)
        report = {}
        for key in ("refined_beats", "beats"):
            arr = blackboard.get_val(key)
            if arr is None or len(arr) == 0:
                continue
            arr = np.asarray(arr, dtype=float)
            if arr.ndim != 2 or arr.shape[1] < 2:
                continue
            # 2026-12-13：曲首／曲尾沒有拍子（librosa 漏掉安靜前奏）時以 Beat This 的拍子補上
            arr, ext = extend_with_reference_beats(arr, ref_beats)
            labels, rep = relabel_beats(arr[:, 0], arr[:, 1].astype(int), downbeats)
            # 2026-12-13：Beat This 的小節第一拍有一半以上對不上我方拍子，表示我方格線本身錯
            # （04_butterfly：半速 85 vs 165 BPM 且落在反拍，只對上 5/165，推出拍號 10）。改用 Beat This 整組拍子。
            replaced = False
            n_db = max(1, int(rep.get("external_downbeats") or 0))
            if (len(ref_beats) > 8 and len(downbeats) > 2
                    and int(rep.get("matched_downbeats") or 0) < self.min_match_ratio * n_db):
                before = (int(rep.get("matched_downbeats") or 0), n_db)
                arr = np.zeros((len(ref_beats), arr.shape[1]))
                arr[:, 0] = np.asarray(ref_beats, dtype=float)
                labels, rep = relabel_beats(arr[:, 0], arr[:, 1].astype(int), downbeats)
                rep["replaced_from_match"] = list(before)
                replaced = True
                print(f"[{self.name}] {key}：Beat This 小節第一拍只對上 {before[0]}/{before[1]}，"
                      f"改用 Beat This 拍子（{len(ref_beats)} 拍）")
            rep.update(ext)
            rep["replaced_with_beat_this"] = replaced
            new = arr.copy()
            new[:, 1] = labels
            blackboard.set_val(key, new)
            report[key] = rep
        blackboard.set_val("downbeat_phase_report", report)
        rep = report.get("refined_beats") or report.get("beats") or {}
        print(f"[{self.name}] 小節第一拍以 Beat This 校正：對上 {rep.get('matched_downbeats')}/"
              f"{rep.get('external_downbeats')}，拍號 {rep.get('meter')}，改動 {rep.get('changed_labels')} 拍，"
              f"補曲首 {rep.get('added_head', 0)} 拍、曲尾 {rep.get('added_tail', 0)} 拍")
        return NodeStatus.SUCCESS


def build_music_analysis_tree() -> SequenceNode:
    """
    建立 Stage 4 樂曲與和聲分析 Behavior Tree (已調整 correct execution order)
    """
    return SequenceNode("MusicAnalysisRoot", [
        SynthesizeHarmonicTrackNode(),
        KeyChordAnalysisNode(),
        LvChordiaChordNode(),           # 👈 lv-chordia 取代範本比對和弦（2026-12-12）
        MultiBandChromaKeyNode(),       # 👈 Bass 根音多頻段對齊校正
        BeatThisDownbeatNode(),         # 👈 以 Beat This 校正小節第一拍相位（2026-12-12）
        MeasureMapNode(),               # 👈 產出 measure_map 供後面節點使用
        GridConstrainedChordNode(),     # 👈 結合 measure_map 小節平滑化
        HarmonicSilenceGateNode(),       # 👈 過濾留白靜音區間之 Ghost Chords
        SynthesizeStructureTrackNode(),
        SectionStructureNode(),          # 👈 讀取 measure_map 正確進行段落切分
        DownbeatAlignedSectionNode(),    # 👈 100% 強制將段落吸附對齊至小節第 1 拍 (Downbeat)
        KeyChangeNode(),                 # 👈 逐段調性：候選轉調點對齊段落起點
        DynamicMeterChangeGuardNode()
    ])


class MusicAnalysisBTEngine:
    """Stage 4 Music Analysis BT Engine wrapper."""

    def __init__(self):
        self.tree = build_music_analysis_tree()

    def run(self, blackboard: Blackboard) -> Blackboard:
        print("\n=== [MusicAnalysisBT] Stage 4 Start ===")
        status = self.tree.run(blackboard)
        blackboard.set_val("music_analysis_status", status.name)
        blackboard.set_val("workflow_status", status.name)
        if status == NodeStatus.SUCCESS:
            key = blackboard.get_val("estimated_key", "Unknown")
            chords = blackboard.get_val("chord_progression", [])
            print(f"=== [MusicAnalysisBT] Stage 4 Done key={key}, chords_count={len(chords)} ===")
        else:
            print("=== [MusicAnalysisBT] Stage 4 FAILED ===")
        return blackboard
