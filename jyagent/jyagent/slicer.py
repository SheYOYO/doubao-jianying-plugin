# -*- coding: utf-8 -*-
"""批量切片与多版本输出。

把一条长素材按「句子边界 + 时长约束」切成多条竖屏短片，
每条独立成稿，可分别加字幕、配乐、包装。
"""
import os
import sys

from .mcp_core import ToolError

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(HERE)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

US = 1_000_000


def plan_slices(sentences, min_len=8.0, max_len=60.0, max_slices=20,
                lead_in=0.15, tail_out=0.25):
    """把字幕句序列聚成切片。

    sentences: [{'text','start','end'}]，时间单位秒（源时间轴）
    规则：按句边界累加，够 min_len 就切一刀，超过 max_len 强制切。
    """
    if not sentences:
        raise ToolError("句子列表为空，无法规划切片。")

    slices = []
    cur = None
    for s in sentences:
        if cur is None:
            cur = {"start": s["start"], "end": s["end"], "lines": [s]}
            continue
        tentative = s["end"] - cur["start"]
        if tentative > max_len and (cur["end"] - cur["start"]) >= min_len:
            slices.append(cur)
            cur = {"start": s["start"], "end": s["end"], "lines": [s]}
        else:
            cur["end"] = s["end"]
            cur["lines"].append(s)

    if cur is not None:
        slices.append(cur)

    out = []
    for i, sl in enumerate(slices):
        st = max(sl["start"] - lead_in, 0.0)
        en = sl["end"] + tail_out
        dur = en - st
        if dur < min_len * 0.5:
            continue
        out.append({
            "index": len(out),
            "src_start": round(st, 3),
            "src_end": round(en, 3),
            "duration": round(dur, 3),
            "lines": [{"text": l["text"],
                       "start": round(l["start"] - st, 3),
                       "end": round(l["end"] - st, 3)} for l in sl["lines"]],
            "title": _guess_title(sl["lines"]),
        })
        if len(out) >= max_slices:
            break
    return {"count": len(out), "slices": out}


def _guess_title(lines):
    if not lines:
        return "片段"
    text = lines[0]["text"]
    return text[:14]


def multi_versions(plan, versions):
    """从同一份剪切方案派生多个时长版本。

    versions: [{'name':'30秒版','max_duration':30}]，按 keep 区间累加裁到目标时长。
    """
    out = []
    for v in versions or []:
        target = float(v.get("max_duration", 30))
        keep = []
        acc = 0.0
        for seg in plan["keep"]:
            d = seg["src_end"] - seg["src_start"]
            if acc + d > target:
                remain = target - acc
                if remain > 0.15:
                    keep.append({
                        "src_start": seg["src_start"],
                        "src_end": round(seg["src_start"] + remain, 3),
                        "dst_start": round(acc, 3),
                        "dst_end": round(acc + remain, 3),
                    })
                    acc += remain
                break
            keep.append(dict(seg))
            acc += d
        out.append({"name": v.get("name", f"{int(target)}秒版"),
                    "max_duration": target,
                    "result_duration": round(acc, 3),
                    "segment_count": len(keep),
                    "plan": {"source_duration": plan["source_duration"],
                             "result_duration": round(acc, 3),
                             "removed_seconds": round(plan["source_duration"] - acc, 3),
                             "removed_ratio": round(
                                 (plan["source_duration"] - acc) / plan["source_duration"], 4)
                             if plan["source_duration"] else 0,
                             "keep": keep, "cuts": plan.get("cuts", []),
                             "segment_count": len(keep)}})
    return out
