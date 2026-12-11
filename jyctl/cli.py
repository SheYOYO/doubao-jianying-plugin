# -*- coding: utf-8 -*-
"""命令行入口。

    python -m jyctl list
    python -m jyctl info  工程名
    python -m jyctl text  工程名 "你好" --start 0 --duration 3
    python -m jyctl image 工程名 图片路径 --start 0 --duration 3
    python -m jyctl batch 工程名 指令.json
    python -m jyctl open  工程名
"""
import argparse
import json
import sys

from . import __version__
from .draft import Draft, DraftEncrypted, DraftNotFound, list_drafts, US


def _out(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def apply_ops(d, ops):
    """把一组指令作用到草稿上。ops 为 dict 列表。"""
    done = []
    for i, op in enumerate(ops):
        kind = op.get("op")
        if kind == "text":
            d.add_text(op["text"], start=op.get("start", 0),
                       duration=op.get("duration", 3),
                       size=op.get("size", 8.0), color=op.get("color", "#FFFFFF"),
                       x=op.get("x", 0.0), y=op.get("y", -0.6),
                       align=op.get("align", 1),
                       stroke_color=op.get("stroke_color", "#000000"),
                       stroke_width=op.get("stroke_width", 0.08),
                       bold=op.get("bold", False))
        elif kind == "image":
            d.add_image(op["path"], start=op.get("start", 0),
                        duration=op.get("duration", 3),
                        x=op.get("x", 0.0), y=op.get("y", 0.0),
                        scale=op.get("scale", 1.0), alpha=op.get("alpha", 1.0),
                        overlay=op.get("overlay", False))
        elif kind == "video":
            d.add_video(op["path"], start=op.get("start", 0),
                        duration=op.get("duration"),
                        source_start=op.get("source_start", 0),
                        x=op.get("x", 0.0), y=op.get("y", 0.0),
                        scale=op.get("scale", 1.0), volume=op.get("volume", 1.0),
                        overlay=op.get("overlay", False))
        elif kind == "audio":
            d.add_audio(op["path"], start=op.get("start", 0),
                        duration=op.get("duration"),
                        source_start=op.get("source_start", 0),
                        volume=op.get("volume", 1.0), loop=op.get("loop", False),
                        fade_in=op.get("fade_in", 0), fade_out=op.get("fade_out", 0))
        elif kind == "canvas":
            d.set_canvas(op.get("width", 1920), op.get("height", 1080),
                         op.get("ratio", "16:9"), op.get("background", "#000000"))
        elif kind == "fps":
            d.set_fps(op.get("fps", 30.0))
        elif kind == "clear":
            d.clear()
        else:
            raise ValueError(f"第 {i + 1} 条指令的 op 无法识别：{kind!r}")
        done.append(kind)
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jyctl", description="剪映本地草稿编辑接口")
    ap.add_argument("--version", action="version", version=f"jyctl {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="列出本机草稿")

    p = sub.add_parser("info", help="查看草稿结构")
    p.add_argument("draft")

    p = sub.add_parser("open", help="在剪映中打开（重载）草稿")
    p.add_argument("draft")
    p.add_argument("--reload", action="store_true", help="先关闭剪映再打开")

    def add_common(p):
        p.add_argument("draft")
        p.add_argument("--no-reopen", action="store_true", help="写盘后不自动打开剪映")
        p.add_argument("--no-backup", action="store_true")

    p = sub.add_parser("text", help="添加文字")
    add_common(p)
    p.add_argument("text")
    p.add_argument("--start", type=float, default=0)
    p.add_argument("--duration", type=float, default=3)
    p.add_argument("--size", type=float, default=8.0)
    p.add_argument("--color", default="#FFFFFF")
    p.add_argument("--x", type=float, default=0.0)
    p.add_argument("--y", type=float, default=-0.6)
    p.add_argument("--align", type=int, default=1)
    p.add_argument("--bold", action="store_true")

    for name, helptext in (("image", "添加图片"), ("video", "添加视频"), ("audio", "添加音频")):
        p = sub.add_parser(name, help=helptext)
        add_common(p)
        p.add_argument("path")
        p.add_argument("--start", type=float, default=0)
        p.add_argument("--duration", type=float, default=None)
        p.add_argument("--source-start", type=float, default=0)
        p.add_argument("--x", type=float, default=0.0)
        p.add_argument("--y", type=float, default=0.0)
        p.add_argument("--scale", type=float, default=1.0)
        p.add_argument("--volume", type=float, default=1.0)
        p.add_argument("--overlay", action="store_true")

    p = sub.add_parser("canvas", help="设置画布")
    add_common(p)
    p.add_argument("--width", type=int, default=1920)
    p.add_argument("--height", type=int, default=1080)
    p.add_argument("--ratio", default="16:9")

    p = sub.add_parser("clear", help="清空时间线")
    add_common(p)

    p = sub.add_parser("batch", help="按 JSON 指令文件批量编辑")
    add_common(p)
    p.add_argument("ops_file")

    a = ap.parse_args(argv)

    if a.cmd == "list":
        _out(list_drafts())
        return 0

    try:
        if a.cmd == "open":
            d = Draft(a.draft).load()
            if a.reload:
                d.reload()
            else:
                d.open_in_jianying()
            _out({"ok": True, "opened": d.name})
            return 0

        if a.cmd == "info":
            d = Draft(a.draft).load()
            _out(d.summary())
            return 0

        ops = []
        if a.cmd == "text":
            ops = [{"op": "text", "text": a.text, "start": a.start,
                    "duration": a.duration, "size": a.size, "color": a.color,
                    "x": a.x, "y": a.y, "align": a.align, "bold": a.bold}]
        elif a.cmd in ("image", "video", "audio"):
            op = {"op": a.cmd, "path": a.path, "start": a.start,
                  "source_start": a.source_start}
            if a.duration is not None:
                op["duration"] = a.duration
            if a.cmd == "audio":
                op["volume"] = a.volume
            else:
                op.update(x=a.x, y=a.y, scale=a.scale, overlay=a.overlay)
            ops = [op]
        elif a.cmd == "canvas":
            ops = [{"op": "canvas", "width": a.width, "height": a.height,
                    "ratio": a.ratio}]
        elif a.cmd == "clear":
            ops = [{"op": "clear"}]
        elif a.cmd == "batch":
            ops = json.load(open(a.ops_file, "r", encoding="utf-8"))
            if isinstance(ops, dict):
                ops = ops.get("ops", [])

        with Draft(a.draft).edit(reopen=not a.no_reopen,
                                 backup=not a.no_backup) as d:
            done = apply_ops(d, ops)
        _out({"ok": True, "applied": done, "summary": d.summary()})
        return 0

    except DraftNotFound as e:
        _out({"ok": False, "error": "draft_not_found", "message": str(e)})
        return 2
    except DraftEncrypted as e:
        _out({"ok": False, "error": "draft_encrypted", "message": str(e)})
        return 3
    except Exception as e:
        _out({"ok": False, "error": type(e).__name__, "message": str(e)})
        return 1


if __name__ == "__main__":
    sys.exit(main())