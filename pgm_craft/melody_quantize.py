"""
音高曲線（CREPE / pyin 輸出）→ 拍格量化的旋律音符與 MIDI。

輸入 `contour`：[{"time": 秒, "freq_hz": Hz, "confidence": 0–1}]（`CREPEPitchNode` 的 pitch_contour.json 格式）。
方法：把每拍切成 `subdivisions` 格；每格取信心 ≥ `min_conf` 的幀，有聲比例 ≥ `min_voiced` 才算有音，
音高取 MIDI 值中位數四捨五入；相鄰同音高的格合併成一個音；短於 `min_cells` 格的音丟棄。
"""

from __future__ import annotations

from typing import Optional, Sequence

import numpy as np


def beat_times_from(beats) -> list[float]:
    """beats 可為 1D 時間陣列或 N×2（time, beat_number）。"""
    arr = np.asarray(beats if beats is not None else [], dtype=float)
    if arr.ndim == 2:
        arr = arr[:, 0]
    return [float(x) for x in arr]


def quantize_contour(contour: Sequence[dict], beat_times: Sequence[float], subdivisions: int = 4,
                     min_conf: float = 0.5, min_voiced: float = 0.5, min_cells: int = 1) -> list[dict]:
    """回傳音符 `[{"cell_start", "cell_end", "start_time", "end_time", "midi"}]`；cell 以拍格計（拍 × subdivisions）。"""
    beats = list(beat_times)
    if len(beats) < 2 or not contour:
        return []
    t = np.array([float(p.get("time", 0.0)) for p in contour])
    f = np.array([float(p.get("freq_hz", 0.0) or 0.0) for p in contour])
    c = np.array([float(p.get("confidence", 1.0)) for p in contour])
    voiced = (f > 0) & (c >= min_conf)
    midi = np.where(voiced, 69.0 + 12.0 * np.log2(np.maximum(f, 1e-6) / 440.0), np.nan)

    cells = []  # (start_time, end_time)
    for a, b in zip(beats[:-1], beats[1:]):
        step = (b - a) / subdivisions
        cells.extend((a + k * step, a + (k + 1) * step) for k in range(subdivisions))
    pitch: list[Optional[int]] = []
    for a, b in cells:
        m = (t >= a) & (t < b)
        if not m.any():
            pitch.append(None)
            continue
        v = midi[m]
        good = v[~np.isnan(v)]
        pitch.append(int(round(float(np.median(good)))) if len(good) >= min_voiced * m.sum() and len(good) else None)

    notes = []
    i = 0
    while i < len(pitch):
        if pitch[i] is None:
            i += 1
            continue
        j = i
        while j + 1 < len(pitch) and pitch[j + 1] == pitch[i]:
            j += 1
        if j - i + 1 >= min_cells:
            notes.append({"cell_start": i, "cell_end": j + 1, "start_time": cells[i][0], "end_time": cells[j][1],
                          "midi": pitch[i]})
        i = j + 1
    return notes


def write_quantized_midi(notes: Sequence[dict], path: str, bpm: float, subdivisions: int = 4,
                         ticks_per_beat: int = 480, track_name: str = "Vocal Lead Quantized") -> None:
    """以拍格時間寫 MIDI（音符起訖都落在格線上）；`bpm` 只寫入 tempo meta。"""
    import mido
    mid = mido.MidiFile(ticks_per_beat=ticks_per_beat)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    tr.append(mido.MetaMessage("track_name", name=track_name, time=0))
    tr.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm if bpm > 0 else 120.0), time=0))
    per_cell = ticks_per_beat // subdivisions
    now = 0
    for n in notes:
        on = n["cell_start"] * per_cell
        off = n["cell_end"] * per_cell
        tr.append(mido.Message("note_on", note=int(n["midi"]), velocity=90, time=max(0, on - now)))
        tr.append(mido.Message("note_off", note=int(n["midi"]), velocity=0, time=off - on))
        now = off
    mid.save(path)
