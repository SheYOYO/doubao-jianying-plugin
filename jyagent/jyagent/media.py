# -*- coding: utf-8 -*-
"""媒体探测与音频解码。

解码器直接用**剪映自带**的 ffmpeg.exe —— 已经装在机器上、免费、
不额外占内存（进程跑完即退）。不需要用户另装 ffmpeg。
"""
import glob
import os
import re
import subprocess
import sys

from .mcp_core import ToolError

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(os.path.dirname(HERE))   # .../Desktop/剪映          # .../Desktop/剪映
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from jyctl.media import probe as _jyctl_probe  # noqa: E402

_FFMPEG_CACHE = None


def ffmpeg_path():
    """定位 ffmpeg：环境变量 > 剪映自带（取版本号最大的）> PATH。"""
    global _FFMPEG_CACHE
    if _FFMPEG_CACHE and os.path.exists(_FFMPEG_CACHE):
        return _FFMPEG_CACHE

    env = os.environ.get("JYAGENT_FFMPEG")
    if env and os.path.exists(env):
        _FFMPEG_CACHE = env
        return env

    local = os.environ.get("LOCALAPPDATA", "")
    pattern = os.path.join(local, "JianyingPro", "Apps", "*", "ffmpeg.exe")
    cands = glob.glob(pattern)
    if cands:
        def ver(p):
            m = re.search(r"Apps[\\/]([\d.]+)[\\/]", p)
            if not m:
                return (0,)
            return tuple(int(x) for x in m.group(1).split(".") if x.isdigit())
        cands.sort(key=ver, reverse=True)
        _FFMPEG_CACHE = cands[0]
        return _FFMPEG_CACHE

    try:
        r = subprocess.run(["ffmpeg", "-version"], capture_output=True, timeout=10)
        if r.returncode == 0:
            _FFMPEG_CACHE = "ffmpeg"
            return _FFMPEG_CACHE
    except Exception:
        pass

    raise ToolError(
        "找不到可用的 ffmpeg。请确认剪映专业版已安装，"
        "或设置环境变量 JYAGENT_FFMPEG 指向任意 ffmpeg.exe。"
    )


def probe(path):
    """复用 jyctl 的零依赖探测：返回 kind/width/height/duration_us。"""
    if not os.path.exists(path):
        raise ToolError(f"素材不存在：{path}")
    return _jyctl_probe(path)


def _run_ffmpeg(args, timeout=1800):
    ff = ffmpeg_path()
    cmd = [ff, "-hide_banner", "-nostdin"] + args
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ToolError("ffmpeg 执行超时")
    return r


def detect_silences(path, noise_db=-35.0, min_duration=0.35, timeout=1800):
    """用 ffmpeg silencedetect 找静音段。

    这是**零模型**方案：进程流式扫一遍音频，内存占用几十 MB，
    不加载任何神经网络。返回 [{'start':秒,'end':秒,'duration':秒}]。

    注意：ffmpeg 的输出是「silence_start 行」与「silence_end 行」交错出现，
    且文件末尾的静音只有 start 没有 end。必须按出现顺序配对，
    不能把两个列表按下标硬配——那样会把片头静音和片尾静音错配。
    """
    r = _run_ffmpeg([
        "-i", path,
        "-vn", "-sn", "-dn",
        "-af", f"silencedetect=noise={noise_db}dB:d={min_duration}",
        "-f", "null", "-",
    ], timeout=timeout)
    text = r.stderr.decode("utf-8", "ignore")

    pattern = re.compile(
        r"silence_start:\s*(-?[\d.]+)"
        r"|silence_end:\s*(-?[\d.]+)\s*\|\s*silence_duration:\s*(-?[\d.]+)")

    out = []
    pending = []
    for m in pattern.finditer(text):
        if m.group(1) is not None:
            pending.append(max(float(m.group(1)), 0.0))
        else:
            end = float(m.group(2))
            dur = float(m.group(3))
            start = pending.pop(0) if pending else max(end - dur, 0.0)
            out.append({"start": round(start, 3), "end": round(end, 3),
                        "duration": round(dur, 3)})
    # 剩下没有配对的 start：一直静音到文件结束
    for s in pending:
        out.append({"start": round(s, 3), "end": None, "duration": None})

    out.sort(key=lambda x: x["start"])
    return out


def detect_volume(path, timeout=900):
    """整体音量统计：mean_volume / max_volume（dB）。"""
    r = _run_ffmpeg(["-i", path, "-vn", "-af", "volumedetect", "-f", "null", "-"],
                    timeout=timeout)
    text = r.stderr.decode("utf-8", "ignore")
    mean = re.search(r"mean_volume:\s*(-?[\d.]+) dB", text)
    mx = re.search(r"max_volume:\s*(-?[\d.]+) dB", text)
    return {
        "mean_volume_db": float(mean.group(1)) if mean else None,
        "max_volume_db": float(mx.group(1)) if mx else None,
    }


def decode_pcm16(path, start=0.0, duration=None, sample_rate=16000, timeout=1800):
    """解码成 16kHz 单声道 s16le PCM，返回 bytes。

    用管道流式读取，不落盘中间文件。
    """
    args = ["-ss", f"{max(start, 0):.3f}"]
    if duration is not None:
        args += ["-t", f"{duration:.3f}"]
    args += ["-i", path, "-vn", "-sn", "-dn",
             "-ac", "1", "-ar", str(sample_rate), "-f", "s16le", "-"]
    r = _run_ffmpeg(args, timeout=timeout)
    if r.returncode != 0 and not r.stdout:
        err = r.stderr.decode("utf-8", "ignore")[-600:]
        raise ToolError(f"音频解码失败：{err}")
    return r.stdout


def extract_wav(path, out_path, start=0.0, duration=None, sample_rate=16000):
    """导出 wav 片段到磁盘（给 ASR 模型用）。"""
    args = ["-y", "-ss", f"{max(start, 0):.3f}"]
    if duration is not None:
        args += ["-t", f"{duration:.3f}"]
    args += ["-i", path, "-vn", "-sn", "-dn",
             "-ac", "1", "-ar", str(sample_rate), "-c:a", "pcm_s16le", out_path]
    r = _run_ffmpeg(args)
    if r.returncode != 0 or not os.path.exists(out_path):
        err = r.stderr.decode("utf-8", "ignore")[-600:]
        raise ToolError(f"导出 wav 失败：{err}")
    return out_path
