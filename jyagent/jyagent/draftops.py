# -*- coding: utf-8 -*-
"""草稿写入层：把剪切方案、字幕、配乐落成剪映真实轨道。

底层复用 jyctl（已实测 11.9.1 / 11.9.3），这里只做编排。

路线纪律（重要）：
- 本层走**文件路线**：写盘前必须关掉剪映，写完再打开。
- 官方连接器走**实时路线**：它一操作就会触发剪映自动保存并加密草稿。
- 两者不能对同一个工程来回混用。推荐顺序：本地批量写 → 官方打开看 → 官方导出。
"""
import os
import sys

from . import guard
from .mcp_core import ToolError

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(os.path.dirname(HERE))   # .../Desktop/剪映
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from jyctl.draft import Draft, list_drafts, close_jianying, jianying_pids  # noqa: E402
from jyctl.draft import DraftNotFound, DraftEncrypted                      # noqa: E402

US = 1_000_000


def jianying_running():
    return bool(jianying_pids())


def drafts():
    return list_drafts()


def _open(name):
    try:
        return Draft(name).load()
    except DraftNotFound as e:
        raise ToolError(str(e))
    except DraftEncrypted as e:
        raise ToolError(str(e))


def summary(name):
    d = _open(name)
    return d.summary()


# ---------------------------------------------------------------- 剪切方案落盘

def apply_cut_plan(name, plan, video_path, volume=1.0, overlay=False,
                   clear_first=True, reopen=True, keep_audio=True):
    """按 keep 区间把素材铺到主轨。

    plan 来自 cuts.build_plan()。
    """
    if not plan or not plan.get("keep"):
        raise ToolError("剪切方案为空，没有可保留的区间。")
    if not os.path.exists(video_path):
        raise ToolError(f"素材不存在：{video_path}")

    guard.check("light")
    close_jianying()
    d = Draft(name).load()
    if clear_first:
        d.clear()

    added = 0
    for seg in plan["keep"]:
        src_start = seg["src_start"]
        dur = seg["src_end"] - seg["src_start"]
        if dur <= 0.02:
            continue
        d.add_video(video_path, start=seg["dst_start"], duration=dur,
                    source_start=src_start, volume=volume if keep_audio else 0.0,
                    overlay=overlay)
        added += 1
    d.save(backup=True)
    if reopen:
        d.open_in_jianying()
    return {"draft": d.name, "segments": added,
            "result_duration_s": plan["result_duration"],
            "reopened": reopen, "summary": d.summary()}


# ---------------------------------------------------------------- 字幕

def add_subtitles(name, lines, size=12.0, color="#FFFFFF", stroke_color="#000000",
                  stroke_width=0.08, y=-0.55, x=0.0, align=1, bold=False,
                  font_path=r"C:\Windows\Fonts\msyh.ttc", clear_text_tracks=True,
                  reopen=True, highlights=None):
    """把字幕条写成文本轨。

    highlights: [{'text': '关键词', 'color': '#FFD700'}]，命中的词单独上色。
    """
    if not lines:
        raise ToolError("字幕列表为空。")
    guard.check("light")
    close_jianying()
    d = Draft(name).load()

    if clear_text_tracks:
        d.content["tracks"] = [t for t in d.content.get("tracks", [])
                               if t.get("type") != "text"]
        d.content["materials"]["texts"] = []

    from .richtext import add_rich_text
    for ln in lines:
        text = ln["text"]
        st = ln["start"]
        dur = max(ln["end"] - ln["start"], 0.1)
        if highlights:
            add_rich_text(d.content, text, start=int(st * US), duration=int(dur * US),
                          size=size, color=color, stroke_color=stroke_color,
                          stroke_width=stroke_width, x=x, y=y, align=align,
                          bold=bold, font_path=font_path, highlights=highlights)
        else:
            d.add_text(text, start=st, duration=dur, size=size, color=color,
                       stroke_color=stroke_color, stroke_width=stroke_width,
                       x=x, y=y, align=align, bold=bold, font_path=font_path)

    d.save(backup=True)
    if reopen:
        d.open_in_jianying()
    return {"draft": d.name, "subtitles": len(lines), "reopened": reopen,
            "summary": d.summary()}


# ---------------------------------------------------------------- 配乐 / 音效

def add_music(name, audio_path, start=0.0, duration=None, volume=0.2,
              fade_in=1.2, fade_out=2.4, loop=True, reopen=True):
    guard.check("light")
    close_jianying()
    d = Draft(name).load()
    d.add_audio(audio_path, start=start, duration=duration, volume=volume,
                fade_in=int(fade_in * US), fade_out=int(fade_out * US), loop=loop)
    d.save(backup=True)
    if reopen:
        d.open_in_jianying()
    return {"draft": d.name, "reopened": reopen, "summary": d.summary()}


# ---------------------------------------------------------------- 通用批量

def apply_ops(name, ops, reopen=True):
    """一次落盘多条指令。ops 格式同 jyctl batch。"""
    guard.check("light")
    close_jianying()
    d = Draft(name).load()
    for op in ops:
        kind = op.get("op")
        if kind == "clear":
            d.clear()
        elif kind == "canvas":
            d.set_canvas(op.get("width", 1920), op.get("height", 1080),
                         op.get("ratio", "16:9"))
        elif kind == "fps":
            d.set_fps(op.get("fps", 30.0))
        elif kind == "image":
            d.add_image(op["path"], start=op.get("start", 0),
                        duration=op.get("duration", 3),
                        x=op.get("x", 0.0), y=op.get("y", 0.0),
                        scale=op.get("scale", 1.0), overlay=op.get("overlay", False))
        elif kind == "video":
            d.add_video(op["path"], start=op.get("start", 0),
                        duration=op.get("duration"),
                        source_start=op.get("source_start", 0),
                        x=op.get("x", 0.0), y=op.get("y", 0.0),
                        scale=op.get("scale", 1.0), volume=op.get("volume", 1.0),
                        overlay=op.get("overlay", False))
        elif kind == "audio":
            d.add_audio(op["path"], start=op.get("start", 0),
                        duration=op.get("duration"), volume=op.get("volume", 1.0),
                        fade_in=int(op.get("fade_in", 0) * US),
                        fade_out=int(op.get("fade_out", 0) * US),
                        loop=op.get("loop", False))
        elif kind == "text":
            d.add_text(op["text"], start=op.get("start", 0),
                       duration=op.get("duration", 3), size=op.get("size", 8.0),
                       color=op.get("color", "#FFFFFF"), x=op.get("x", 0.0),
                       y=op.get("y", -0.6), bold=op.get("bold", False))
        else:
            raise ToolError(f"未知指令 op={kind}")
    d.save(backup=True)
    if reopen:
        d.open_in_jianying()
    return {"draft": d.name, "ops": len(ops), "reopened": reopen,
            "summary": d.summary()}
