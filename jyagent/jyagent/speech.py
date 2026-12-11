# -*- coding: utf-8 -*-
"""本地语音识别（ASR）管理。

模型：SenseVoice int8（中文/英文/日文/韩文/粤语），约 239 MB。
选它是因为它是 CTC 结构，**天然带逐字时间戳**——去水词必须靠时间戳定位。

内存纪律：
- 模型只在需要时下载，下载由显式工具触发，不偷偷后台拉。
- 推理一律走子进程（asr_worker.py），跑完即退，内存立刻释放。
- 推理前过内存门禁，不够就拒绝，绝不硬跑把机器拖死。
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

from . import guard
from .media import extract_wav
from .mcp_core import ToolError

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_ROOT = os.path.normpath(os.path.join(HERE, "..", "models"))
SENSEVOICE_DIR = os.path.join(MODEL_ROOT, "sense-voice")

# 同一模型的多镜像，依次尝试
MODEL_FILES = {
    "model.int8.onnx": [
        "https://hf-mirror.com/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/model.int8.onnx",
        "https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/model.int8.onnx",
    ],
    "tokens.txt": [
        "https://hf-mirror.com/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/tokens.txt",
        "https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/tokens.txt",
    ],
}

EXPECTED_SIZE = {"model.int8.onnx": 239_233_841}


# ---------------------------------------------------------------- 状态

def sherpa_installed():
    try:
        r = subprocess.run([sys.executable, "-c", "import sherpa_onnx"],
                           capture_output=True, timeout=60)
        return r.returncode == 0
    except Exception:
        return False


def model_ready():
    return all(os.path.exists(os.path.join(SENSEVOICE_DIR, f)) for f in MODEL_FILES)


def status():
    files = {}
    for f in MODEL_FILES:
        p = os.path.join(SENSEVOICE_DIR, f)
        files[f] = os.path.getsize(p) if os.path.exists(p) else None
    return {
        "sherpa_onnx_installed": sherpa_installed(),
        "model_ready": model_ready(),
        "model_dir": SENSEVOICE_DIR,
        "files": files,
        "memory": guard.snapshot(),
    }


# ---------------------------------------------------------------- 下载

def _download(url, dst, expect_size=None, progress=None):
    req = urllib.request.Request(url, headers={"User-Agent": "jyagent/1.0"})
    tmp = dst + ".part"
    got = 0
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
        while True:
            chunk = r.read(1024 * 512)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if progress:
                progress(got, expect_size, time.time() - t0)
    if expect_size and abs(got - expect_size) > 1024:
        os.remove(tmp)
        raise IOError(f"下载大小不符：{got} != {expect_size}")
    os.replace(tmp, dst)
    return got


def setup_model(force=False):
    """下载模型。返回每个文件的下载结果。"""
    os.makedirs(SENSEVOICE_DIR, exist_ok=True)
    report = {}
    for fname, urls in MODEL_FILES.items():
        dst = os.path.join(SENSEVOICE_DIR, fname)
        if os.path.exists(dst) and not force:
            report[fname] = {"skipped": True, "size": os.path.getsize(dst)}
            continue
        last_err = None
        for url in urls:
            try:
                size = _download(url, dst, EXPECTED_SIZE.get(fname))
                report[fname] = {"ok": True, "size": size, "from": url}
                last_err = None
                break
            except Exception as e:
                last_err = e
                continue
        if last_err is not None:
            report[fname] = {"ok": False, "error": str(last_err)}
    return report


# ---------------------------------------------------------------- 推理

def transcribe(path, start=0.0, duration=None, language="zh", timeout=1800,
               chunk_seconds=30.0, silences=None):
    """转写一段音频，返回 {'text','words':[{token,start,end}],...}。

    words 的时间是**相对整条素材**的绝对秒数。
    silences: 可选，jy_detect_pauses 的结果，用来把分块边界对齐到静音处，
              避免把字切断。
    """
    if not sherpa_installed():
        raise ToolError("未安装 sherpa-onnx。请先运行 jy_setup（会自动 pip install）。")
    if not model_ready():
        raise ToolError(
            "ASR 模型未就绪。请先调用 jy_setup(download_model=true) 下载模型（约 239 MB），"
            "或改用零模型的 jy_detect_pauses 方案。")

    guard.check("asr")

    tmpdir = tempfile.mkdtemp(prefix="jyagent_asr_")
    wav = os.path.join(tmpdir, "seg.wav")
    out = os.path.join(tmpdir, "out.json")
    bfile = os.path.join(tmpdir, "boundaries.json")
    try:
        extract_wav(path, wav, start=start, duration=duration, sample_rate=16000)
        if silences:
            # 换算成相对本片段的时间，让分块边界落在静音处，不切断字
            rel = [{"start": round(s["start"] - start, 3)}
                   for s in silences
                   if s.get("start") is not None and s["start"] >= start
                   and (duration is None or s["start"] <= start + duration)]
            with open(bfile, "w", encoding="utf-8") as f:
                json.dump(rel, f, ensure_ascii=False)
        worker = os.path.join(HERE, "asr_worker.py")
        cmd = [sys.executable, worker, SENSEVOICE_DIR, wav, out, language,
               str(chunk_seconds)]
        if silences:
            cmd.append(bfile)
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        if not os.path.exists(out):
            err = r.stderr.decode("utf-8", "ignore")[-800:]
            raise ToolError(f"ASR 子进程未产出结果：{err}")
        data = json.load(open(out, "r", encoding="utf-8"))
        if not data.get("ok"):
            raise ToolError(data.get("error", "ASR 失败"))
        # 时间戳加上片段起点偏移
        for w in data.get("words", []):
            if w.get("start") is not None:
                w["start"] = round(w["start"] + start, 3)
            if w.get("end") is not None:
                w["end"] = round(w["end"] + start, 3)
        data["segment"] = {"start": start, "duration": duration}
        return data
    finally:
        # 子进程已退出，模型内存已释放；清理临时文件
        try:
            for fn in os.listdir(tmpdir):
                os.remove(os.path.join(tmpdir, fn))
            os.rmdir(tmpdir)
        except Exception:
            pass
