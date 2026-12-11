# -*- coding: utf-8 -*-
"""去水词：把「停顿 / 语气词 / 重复」变成一份可执行的剪切方案。

三档输入：
1. 只有静音检测结果  → 能删长停顿（零模型，默认档）
2. 有 ASR 逐字时间戳 → 额外能删语气词、连续重复

输出统一是 keep 区间列表，apply 时直接映射成主轨片段。
"""
import re

# ---------------------------------------------------------------- 语气词表

# 保守：只删纯语气词，删掉几乎不会改变语义
FILLER_CONSERVATIVE = [
    "呃", "额", "嗯", "唔", "哦", "噢", "唉", "诶", "哎", "啊",
]

# 均衡：加上口播里最常见的连接性水词
FILLER_BALANCED = FILLER_CONSERVATIVE + [
    "那个", "就是说", "然后呢", "怎么说呢", "你知道吗",
]

# 激进：再加上高频但偶尔有语义的口头禅
FILLER_AGGRESSIVE = FILLER_BALANCED + [
    "就是", "然后", "其实", "基本上", "所以说", "那么",
]

LEVELS = {
    "conservative": FILLER_CONSERVATIVE,
    "balanced": FILLER_BALANCED,
    "aggressive": FILLER_AGGRESSIVE,
}


# ---------------------------------------------------------------- 停顿

def pauses_to_cuts(silences, total_duration, min_pause=0.45, keep_gap=0.12):
    """把静音段变成待删区间。

    min_pause: 超过这个长度的静音才删（低于它的保留，避免切太碎）
    keep_gap:  每个切口中间保留多少秒静音，让节奏不显得赶
    """
    cuts = []
    for s in silences:
        st, en, d = s.get("start"), s.get("end"), s.get("duration")
        if st is None:
            continue
        if en is None:
            en = total_duration
        if d is None:
            d = en - st
        if d < min_pause:
            continue
        # 首尾静音整段删掉；中间留一点气口
        if st <= 0.05 or en >= total_duration - 0.05:
            cuts.append({"start": round(st, 3), "end": round(en, 3), "reason": "首尾静音"})
        else:
            cut_start = st + keep_gap
            cut_end = en - keep_gap
            if cut_end - cut_start > 0.05:
                cuts.append({"start": round(cut_start, 3), "end": round(cut_end, 3),
                             "reason": f"停顿 {d:.2f}s"})
    return cuts


# ---------------------------------------------------------------- 语气词

def _words_to_text(words):
    """把逐字 token 拼回带位置索引的文本。"""
    return "".join(w["token"] for w in words)


def filler_cuts(words, level="balanced"):
    """按语气词表找待删区间。需要 words 里有 start/end 时间戳。"""
    table = LEVELS.get(level, FILLER_BALANCED)
    # 长词优先，避免 "就是说" 被 "就是" 抢先匹配
    table = sorted(table, key=len, reverse=True)
    cuts = []

    tokens = [w["token"] for w in words]
    n = len(tokens)
    i = 0
    while i < n:
        matched = None
        for phrase in table:
            L = len(phrase)
            if i + L <= n and "".join(tokens[i:i + L]) == phrase:
                matched = phrase
                break
        if matched:
            L = len(matched)
            seg = words[i:i + L]
            st = seg[0].get("start")
            en = seg[-1].get("end")
            if st is not None and en is not None and en > st:
                cuts.append({"start": round(st, 3), "end": round(en, 3),
                             "reason": f"语气词「{matched}」"})
            i += L
        else:
            i += 1
    return cuts


# ---------------------------------------------------------------- 重复

def repeat_cuts(words, max_n=8, min_n=1):
    """检测紧邻重复（口吃 / 重说），返回待删区间。

    只删**后一次**重复，保留前一次——这是口播剪辑的惯例。
    """
    cuts = []
    tokens = [w["token"] for w in words]
    n = len(tokens)
    i = 0
    while i < n:
        found = False
        for L in range(min_n, max_n + 1):
            if i + 2 * L > n:
                break
            a = tokens[i:i + L]
            b = tokens[i + L:i + 2 * L]
            if a == b:
                seg = words[i + L:i + 2 * L]
                st = seg[0].get("start")
                en = seg[-1].get("end")
                if st is not None and en is not None and en > st:
                    text = "".join(a)
                    cuts.append({"start": round(st, 3), "end": round(en, 3),
                                 "reason": f"重复「{text}」"})
                i += 2 * L
                found = True
                break
        if not found:
            i += 1
    return cuts


# ---------------------------------------------------------------- 合并与求补

def merge_cuts(cuts, gap=0.06):
    """把相邻/重叠的待删区间合并，避免产生碎片切口。"""
    if not cuts:
        return []
    items = sorted(cuts, key=lambda c: c["start"])
    merged = [dict(items[0])]
    for c in items[1:]:
        last = merged[-1]
        if c["start"] <= last["end"] + gap:
            if c["end"] > last["end"]:
                last["end"] = c["end"]
            last["reason"] = last["reason"] + " + " + c["reason"]
        else:
            merged.append(dict(c))
    return merged


def build_plan(total_duration, cuts, min_keep=0.12):
    """由待删区间求保留区间，并算出每个保留段在成片里的位置。"""
    cuts = merge_cuts(cuts)
    keep = []
    cursor = 0.0
    dst = 0.0
    for c in cuts:
        st, en = max(c["start"], 0.0), min(c["end"], total_duration)
        if st - cursor >= min_keep:
            seg = {"src_start": round(cursor, 3), "src_end": round(st, 3),
                   "dst_start": round(dst, 3), "dst_end": round(dst + (st - cursor), 3)}
            keep.append(seg)
            dst += st - cursor
        cursor = max(cursor, en)
    if total_duration - cursor >= min_keep:
        keep.append({"src_start": round(cursor, 3), "src_end": round(total_duration, 3),
                     "dst_start": round(dst, 3),
                     "dst_end": round(dst + (total_duration - cursor), 3)})
        dst += total_duration - cursor

    removed_total = sum(c["end"] - c["start"] for c in cuts)
    return {
        "source_duration": round(total_duration, 3),
        "result_duration": round(dst, 3),
        "removed_seconds": round(removed_total, 3),
        "removed_ratio": round(removed_total / total_duration, 4) if total_duration else 0,
        "keep": keep,
        "cuts": cuts,
        "segment_count": len(keep),
    }


def plan_from_silences(silences, total_duration, min_pause=0.45, keep_gap=0.12):
    """零模型方案：只删长停顿。"""
    cuts = pauses_to_cuts(silences, total_duration, min_pause, keep_gap)
    return build_plan(total_duration, cuts)


def plan_from_words(words, total_duration, level="balanced",
                    min_pause=0.45, keep_gap=0.12, silences=None,
                    detect_repeats=True):
    """完整方案：停顿 + 语气词 + 重复。"""
    cuts = []
    if silences:
        cuts += pauses_to_cuts(silences, total_duration, min_pause, keep_gap)
    cuts += filler_cuts(words, level=level)
    if detect_repeats:
        cuts += repeat_cuts(words)
    return build_plan(total_duration, cuts)


# ---------------------------------------------------------------- 字幕

def words_to_subtitles(words, max_chars=16, max_duration=3.5, min_duration=0.5,
                       offset=0.0):
    """把逐字时间戳切成字幕条。

    按标点优先断句，标点不够时按 max_chars 硬断。
    offset: 词级时间戳的额外偏移（用于映射到成片时间轴）。
    """
    if not words:
        return []
    punct = set("，。！？；、,.!?;…")
    lines = []
    cur_tokens, cur_start, cur_end = [], None, None

    def flush():
        nonlocal cur_tokens, cur_start, cur_end
        if not cur_tokens:
            return
        text = "".join(t["token"] for t in cur_tokens).strip()
        text = re.sub(r"[，。、；,.!?;]+$", "", text)
        if text:
            st = (cur_start or 0.0) + offset
            en = (cur_end or st) + offset
            if en - st < min_duration:
                en = st + min_duration
            lines.append({"text": text, "start": round(st, 3), "end": round(en, 3)})
        cur_tokens, cur_start, cur_end = [], None, None

    for w in words:
        tok = w.get("token") or ""
        if not tok.strip():
            continue
        st, en = w.get("start"), w.get("end")
        if st is None:
            continue
        if cur_start is None:
            cur_start = st
        cur_tokens.append({"token": tok, "start": st, "end": en})
        cur_end = en if en is not None else st
        cur_len = sum(len(t["token"]) for t in cur_tokens)
        cur_dur = (cur_end or 0) - (cur_start or 0)
        if tok in punct:
            flush()
        elif cur_len >= max_chars or cur_dur >= max_duration:
            flush()
    flush()

    # 修掉重叠
    for i in range(len(lines) - 1):
        if lines[i]["end"] > lines[i + 1]["start"]:
            lines[i]["end"] = lines[i + 1]["start"]
    return lines


def remap_time(t, plan):
    """把源时间映射到成片时间；落在被删区间里则贴到最近的保留段边界。"""
    for seg in plan["keep"]:
        if seg["src_start"] <= t <= seg["src_end"]:
            return round(seg["dst_start"] + (t - seg["src_start"]), 3)
    # 落在切口里：找最近的保留段
    best = None
    best_d = 1e9
    for seg in plan["keep"]:
        d = min(abs(t - seg["src_start"]), abs(t - seg["src_end"]))
        if d < best_d:
            best_d = d
            best = seg["dst_start"] if t < seg["src_start"] else seg["dst_end"]
    return round(best, 3) if best is not None else 0.0
