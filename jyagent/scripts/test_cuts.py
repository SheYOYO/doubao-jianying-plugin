# -*- coding: utf-8 -*-
"""去水词 / 字幕 / 切片算法测试。纯逻辑，不碰真实工程。

用法: python scripts/test_cuts.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..")))

from jyagent import cuts, slicer  # noqa: E402


def words_from(text, t0=0.0, per=0.22):
    """把一段文字按固定字长铺开，造带时间戳的假 ASR 结果。"""
    out = []
    t = t0
    for ch in text:
        out.append({"token": ch, "start": round(t, 3), "end": round(t + per, 3)})
        t += per
    return out, t


def main():
    fails = []

    def check(label, cond, detail=""):
        status = "OK" if cond else "FAIL"
        if not cond:
            fails.append(label)
        print(f"[{status}] {label}  {detail}")

    # ---------- 1. 纯静音方案 ----------
    silences = [
        {"start": 0.0, "end": 1.2, "duration": 1.2},      # 片头静音，应整段删
        {"start": 5.0, "end": 5.3, "duration": 0.3},      # 太短，保留
        {"start": 10.0, "end": 11.5, "duration": 1.5},    # 长停顿，删中间
        {"start": 19.0, "end": 20.0, "duration": 1.0},    # 片尾静音，整段删
    ]
    plan = cuts.plan_from_silences(silences, 20.0, min_pause=0.45, keep_gap=0.12)
    print("\n=== 纯静音方案 ===")
    print(f"  源 {plan['source_duration']}s -> 成片 {plan['result_duration']}s，"
          f"删 {plan['removed_seconds']}s，{plan['segment_count']} 段")
    for k in plan["keep"]:
        print(f"    keep 源[{k['src_start']}-{k['src_end']}] -> 成片[{k['dst_start']}-{k['dst_end']}]")
    check("片头片尾静音被删", plan["keep"][0]["src_start"] > 1.0
          and plan["keep"][-1]["src_end"] < 19.1)
    check("短停顿被保留", any(k["src_start"] <= 5.0 <= k["src_end"] or
                            (k["src_start"] < 5.0 and k["src_end"] > 5.3)
                            for k in plan["keep"]))
    check("长停顿被切开", len(plan["keep"]) >= 2)
    # keep 区间必须首尾相接、无重叠
    ok = all(plan["keep"][i]["src_end"] <= plan["keep"][i + 1]["src_start"] + 1e-6
             for i in range(len(plan["keep"]) - 1))
    check("keep 区间不重叠", ok)

    # ---------- 2. 语气词 ----------
    text = "大家好呃今天我们来讲然后那个剪辑"
    words, total = words_from(text)
    fc = cuts.filler_cuts(words, level="balanced")
    print("\n=== 语气词检测（balanced）===")
    for c in fc:
        print(f"    删 {c['start']}-{c['end']}  {c['reason']}")
    reasons = " ".join(c["reason"] for c in fc)
    check("识别到「呃」", "呃" in reasons)
    check("识别到「那个」", "那个" in reasons)
    check("识别到「然后呢」之外的「然后」——balanced 不含", "然后" not in reasons)

    fc_agg = cuts.filler_cuts(words, level="aggressive")
    reasons_agg = " ".join(c["reason"] for c in fc_agg)
    check("aggressive 档能删「然后」", "然后" in reasons_agg)

    fc_con = cuts.filler_cuts(words, level="conservative")
    reasons_con = " ".join(c["reason"] for c in fc_con)
    check("conservative 档只删纯语气词", "呃" in reasons_con and "那个" not in reasons_con)

    # ---------- 3. 重复 ----------
    rep_text = "我们今天我们今天来讲"
    rwords, rtotal = words_from(rep_text)
    rc = cuts.repeat_cuts(rwords)
    print("\n=== 重复检测 ===")
    for c in rc:
        print(f"    删 {c['start']}-{c['end']}  {c['reason']}")
    check("检测到连续重复", len(rc) >= 1)

    # ---------- 4. 完整方案 ----------
    plan2 = cuts.plan_from_words(words, total, level="balanced", silences=None)
    print("\n=== 完整方案（无静音输入）===")
    print(f"  源 {plan2['source_duration']:.2f}s -> {plan2['result_duration']:.2f}s，"
          f"删 {plan2['removed_seconds']:.2f}s")
    check("方案非空", plan2["segment_count"] >= 1)

    # ---------- 5. 字幕切分 ----------
    sub_text = "大家好今天我们来讲一讲剪映的粗剪流程第一是去水词第二是加字幕第三是配乐"
    swords, stotal = words_from(sub_text, per=0.2)
    lines = cuts.words_to_subtitles(swords, max_chars=10, max_duration=3.5)
    print("\n=== 字幕切分 ===")
    for l in lines:
        print(f"    [{l['start']:>6.2f} - {l['end']:>6.2f}] {l['text']}")
    check("字幕条数合理", len(lines) >= 3)
    check("字幕不重叠", all(lines[i]["end"] <= lines[i + 1]["start"] + 1e-6
                          for i in range(len(lines) - 1)))
    check("字幕无空文本", all(l["text"].strip() for l in lines))

    # ---------- 6. 时间重映射 ----------
    mapped = [cuts.remap_time(t, plan) for t in (0.5, 10.7, 15.0)]
    print(f"\n=== 时间重映射 ===\n    源 0.5/10.7/15.0 -> 成片 {mapped}")
    check("映射结果单调不减", mapped == sorted(mapped))

    # ---------- 7. 批量切片 ----------
    sentences = []
    t = 0.0
    for i in range(12):
        d = 4.0
        sentences.append({"text": f"第{i}句话内容在这里", "start": t, "end": t + d})
        t += d + 0.4
    sl = slicer.plan_slices(sentences, min_len=8.0, max_len=20.0)
    print(f"\n=== 批量切片 ===\n  切出 {sl['count']} 条")
    for s in sl["slices"]:
        print(f"    #{s['index']} 源[{s['src_start']}-{s['src_end']}] "
              f"{s['duration']}s 「{s['title']}」 {len(s['lines'])} 句")
    check("切出多条", sl["count"] >= 2)
    check("每条不超上限", all(s["duration"] <= 20.0 + 1.0 for s in sl["slices"]))
    check("片内字幕时间已归零", all(l["start"] >= -0.2 for s in sl["slices"] for l in s["lines"]))

    # ---------- 8. 多版本 ----------
    vers = slicer.multi_versions(plan, [{"name": "10秒版", "max_duration": 10},
                                        {"name": "5秒版", "max_duration": 5}])
    print("\n=== 多版本 ===")
    for v in vers:
        print(f"    {v['name']}: {v['result_duration']}s / {v['segment_count']} 段")
    check("多版本时长不超目标", all(v["result_duration"] <= v["max_duration"] + 0.01
                                 for v in vers))

    print(f"\n{'='*60}\n失败 {len(fails)} 项: {fails or '无'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
