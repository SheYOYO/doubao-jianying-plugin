# -*- coding: utf-8 -*-
"""ASR 工作进程 —— 必须在独立子进程里跑。

为什么隔离：模型加载后常驻 300~400 MB。放在主 MCP 进程里会一直占着，
用户 16 GB 内存（实际可用约 12.8 GB）经不起这样常驻。
放进子进程，转写完进程退出，内存立刻还给系统。

为什么分块：一条 1 小时口播的 16 kHz 单声道 float32 是 230 MB，
整条读进内存会顶掉用户机器。分块后内存恒定在几 MB。

用法：
    python asr_worker.py <model_dir> <wav_path> <out_json> [language]
                        [chunk_seconds] [boundaries_json]
"""
import json
import os
import sys
import time
import wave


def _write(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def _read_chunk(wf, n_frames):
    """读 n_frames 帧，返回 float32 数组（-1.0 ~ 1.0）。"""
    import numpy as np
    raw = wf.readframes(n_frames)
    if not raw:
        return None
    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    return arr


def main():
    if len(sys.argv) < 4:
        print(json.dumps({"ok": False, "error": "参数不足"}, ensure_ascii=False))
        return 2

    model_dir, wav_path, out_json = sys.argv[1], sys.argv[2], sys.argv[3]
    language = sys.argv[4] if len(sys.argv) > 4 else "zh"
    chunk_s = float(sys.argv[5]) if len(sys.argv) > 5 else 30.0
    boundaries = None
    if len(sys.argv) > 6 and os.path.exists(sys.argv[6]):
        try:
            boundaries = json.load(open(sys.argv[6], "r", encoding="utf-8"))
        except Exception:
            boundaries = None

    try:
        import numpy as np
        import sherpa_onnx
    except ImportError as e:
        _write(out_json, {"ok": False, "error": f"缺依赖：{e}"})
        return 3

    model = os.path.join(model_dir, "model.int8.onnx")
    tokens = os.path.join(model_dir, "tokens.txt")
    if not os.path.exists(model) or not os.path.exists(tokens):
        _write(out_json, {"ok": False, "error": f"模型文件不完整：{model_dir}"})
        return 4

    t0 = time.time()
    try:
        recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=model,
            tokens=tokens,
            num_threads=2,          # 限制线程，避免抢满 CPU
            use_itn=True,
            language=language,
            debug=False,
        )
    except Exception as e:
        _write(out_json, {"ok": False, "error": f"模型加载失败：{e}"})
        return 5
    load_s = time.time() - t0

    try:
        wf = wave.open(wav_path, "rb")
    except Exception as e:
        _write(out_json, {"ok": False, "error": f"读取 wav 失败：{e}"})
        return 6

    sr = wf.getframerate()
    nch = wf.getnchannels()
    sampwidth = wf.getsampwidth()
    total_frames = wf.getnframes()
    total_s = total_frames / sr if sr else 0.0

    if sampwidth != 2:
        _write(out_json, {"ok": False,
                          "error": f"只支持 16 位 PCM，实际 {sampwidth * 8} 位"})
        return 7

    # 切分点：优先用静音边界（不会切断字），否则按固定时长
    cuts = [0.0]
    if boundaries:
        for b in boundaries:
            v = b.get("start")
            if v is None:
                continue
            if cuts[-1] + 1.0 < v < total_s - 1.0:
                cuts.append(float(v))
    cuts.append(total_s)
    # 相邻切点太近就合并
    merged = [cuts[0]]
    for c in cuts[1:]:
        if c - merged[-1] >= 4.0:
            merged.append(c)
    if merged[-1] != total_s:
        merged[-1] = total_s
    cuts = merged

    t1 = time.time()
    all_words = []
    texts = []
    for i in range(len(cuts) - 1):
        seg_start = cuts[i]
        seg_end = cuts[i + 1]
        dur = seg_end - seg_start
        if dur <= 0.05:
            continue
        wf.setpos(int(seg_start * sr))
        frames = int(dur * sr)
        arr = _read_chunk(wf, frames)
        if arr is None or len(arr) == 0:
            continue
        if nch > 1:
            arr = arr.reshape(-1, nch).mean(axis=1)

        try:
            stream = recognizer.create_stream()
            stream.accept_waveform(sr, arr)
            recognizer.decode_stream(stream)
            res = stream.result
        except Exception as e:
            _write(out_json, {"ok": False, "error": f"识别失败：{e}"})
            return 8

        if res.text:
            texts.append(res.text)
        ts = list(getattr(res, "timestamps", []) or [])
        toks = list(getattr(res, "tokens", []) or [])
        for j, tok in enumerate(toks):
            st = float(ts[j]) if j < len(ts) else None
            en = float(ts[j + 1]) if j + 1 < len(ts) else None
            all_words.append({
                "token": tok,
                "start": None if st is None else round(seg_start + st, 3),
                "end": None if en is None else round(seg_start + en, 3),
            })
        del arr

    wf.close()
    decode_s = time.time() - t1

    _write(out_json, {
        "ok": True,
        "text": "".join(texts),
        "words": all_words,
        "load_seconds": round(load_s, 2),
        "decode_seconds": round(decode_s, 2),
        "sample_rate": sr,
        "total_seconds": round(total_s, 3),
        "chunks": len(cuts) - 1,
    })
    return 0


if __name__ == "__main__":
    sys.exit(main())
