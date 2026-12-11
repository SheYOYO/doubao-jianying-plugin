# -*- coding: utf-8 -*-
"""jyagent —— 剪映本地剪辑 MCP 服务端（stdio）。

给豆包工作用：在「技能·连接器」里新建自定义连接器，传输类型选 STDIO，
命令填本机的 python.exe，参数填本文件绝对路径。

零第三方依赖启动：协议层手写，没装 sherpa-onnx / pyJianYingDraft 也能跑，
只是对应的工具会明确告诉你缺什么。
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from jyagent import guard, media, speech, cuts, slicer, draftops, fx, richtext  # noqa: E402
from jyagent.mcp_core import MCPServer, ToolError, schema, prop                 # noqa: E402
from jyagent.bridge import OfficialBridge                                       # noqa: E402

VERSION = "1.0.0"
BRIDGE = OfficialBridge()

INSTRUCTIONS = """你是通过 jyagent 操作本机剪映专业版的助手。

【两条路线，别混用】
1. 本地路线（jy_* 工具，免费）：直接改写草稿文件。写盘前必须关掉剪映，写完再打开。
   适合批量、确定性、可脚本化的剪辑。
2. 官方路线（jy_official_* 工具）：走剪映自己的实时通道，能实时打开、预览、导出。
   它一操作就会触发剪映自动保存并加密草稿。

推荐顺序：本地批量写 → 官方打开看 → 官方导出。不要对同一个工程来回交替。

【积分】
- jy_* 全部零积分、零次数限制。
- jy_official_* 里只有「提交任务给剪映 Agent」和「Hub 生成素材」可能消耗积分，
  工具描述里会写明。除非用户明确要 AI 生成素材，否则优先用 jy_*。
- 剪映 VIP 特效/转场在 jy_list_effects 里会标 vip=true；用户没开 VIP 就只用免费的。

【省内存】
用户机器内存紧张。任何重活前先看 jy_status 的内存水位；
ASR 模型只在需要逐字时间戳时才加载，跑完立刻释放。
没有 ASR 时，jy_detect_pauses 的纯静音方案照样能去长停顿。

【剪映免费功能优先】
先查 jy_list_effects 拿可用目录，再决定用哪个效果，不要凭空猜效果名。
"""


server = MCPServer("jyagent", VERSION, INSTRUCTIONS)


# ================================================================ 环境

def t_status(args):
    mem = guard.snapshot()
    return {
        "version": VERSION,
        "memory": mem,
        "memory_note": "低于 1.6 GB 时 ASR 类工具会拒绝执行",
        "jianying_running": draftops.jianying_running(),
        "ffmpeg": _safe(media.ffmpeg_path),
        "asr": speech.status(),
        "official_bridge": BRIDGE.status(),
    }


def _safe(fn):
    try:
        return fn()
    except Exception as e:
        return f"不可用：{e}"


def t_setup(args):
    """安装依赖 + 可选下载 ASR 模型。"""
    steps = []
    pkgs = []
    if args.get("install_deps", True):
        pkgs = ["pyJianYingDraft", "sherpa-onnx"]
    if args.get("install_deps") is False:
        pkgs = []

    for p in pkgs:
        r = subprocess.run([sys.executable, "-m", "pip", "install", p, "--quiet"],
                           capture_output=True, text=True, timeout=900)
        steps.append({"package": p, "ok": r.returncode == 0,
                      "detail": (r.stderr or r.stdout)[-300:] if r.returncode else "已安装"})

    if args.get("download_model"):
        steps.append({"model": "sense-voice", "report": speech.setup_model()})

    return {"steps": steps, "status": t_status({})}


server.tool(
    "jy_status",
    "查看环境状态：内存水位、剪映是否在运行、ffmpeg、ASR 模型、官方连接器。动手前先调它。",
    schema({}, []),
    t_status,
)

server.tool(
    "jy_setup",
    "安装依赖（pyJianYingDraft 提供特效目录，sherpa-onnx 提供本地语音识别），"
    "可选下载 ASR 模型（约 239 MB）。download_model=false 时只装依赖。",
    schema({
        "install_deps": prop("boolean", "是否安装 pip 依赖", True),
        "download_model": prop("boolean", "是否下载 ASR 模型", False),
    }, []),
    t_setup,
)


# ================================================================ 草稿读写

server.tool(
    "jy_list_drafts",
    "列出本机所有剪映草稿，标注是否已加密、是否可编辑。",
    schema({}, []),
    lambda a: {"drafts": draftops.drafts()},
)

server.tool(
    "jy_draft_info",
    "查看某个草稿的结构：时长、画布、各轨道片段数、读取来源。",
    schema({"name": prop("string", "草稿名称或 id")}, ["name"]),
    lambda a: draftops.summary(a["name"]),
)

server.tool(
    "jy_apply_ops",
    "一次落盘多条编辑指令（本地路线，零积分）。"
    "ops 支持 op: clear / canvas / fps / image / video / audio / text。"
    "时间单位秒；x/y 为归一化坐标，原点画面中心，范围约 -1~1，y 负值向下。",
    schema({
        "name": prop("string", "草稿名称"),
        "ops": {"type": "array", "description": "指令数组",
                "items": {"type": "object"}},
        "reopen": prop("boolean", "写完是否自动打开剪映", True),
    }, ["name", "ops"]),
    lambda a: draftops.apply_ops(a["name"], a["ops"], a.get("reopen", True)),
)

server.tool(
    "jy_add_text",
    "给草稿加一段文字（本地路线）。",
    schema({
        "name": prop("string", "草稿名称"),
        "text": prop("string", "文字内容"),
        "start": prop("number", "开始时间（秒）", 0),
        "duration": prop("number", "持续时间（秒）", 3),
        "size": prop("number", "字号", 12.0),
        "color": prop("string", "颜色 #RRGGBB", "#FFFFFF"),
        "stroke_color": prop("string", "描边颜色", "#000000"),
        "stroke_width": prop("number", "描边宽度", 0.08),
        "x": prop("number", "水平位置", 0.0),
        "y": prop("number", "垂直位置，负值向下", -0.55),
        "bold": prop("boolean", "加粗", False),
        "reopen": prop("boolean", "写完是否打开剪映", True),
    }, ["name", "text"]),
    lambda a: draftops.apply_ops(a["name"], [{
        "op": "text", "text": a["text"], "start": a.get("start", 0),
        "duration": a.get("duration", 3), "size": a.get("size", 12.0),
        "color": a.get("color", "#FFFFFF"), "x": a.get("x", 0.0),
        "y": a.get("y", -0.55), "bold": a.get("bold", False),
    }], a.get("reopen", True)),
)

server.tool(
    "jy_add_media",
    "给草稿加图片/视频/音频（本地路线）。kind 决定类型。",
    schema({
        "name": prop("string", "草稿名称"),
        "kind": prop("string", "素材类型", "video", ["image", "video", "audio"]),
        "path": prop("string", "素材绝对路径"),
        "start": prop("number", "放在时间线的位置（秒）", 0),
        "duration": prop("number", "持续时间（秒），省略则用素材原长"),
        "source_start": prop("number", "从素材第几秒开始取", 0),
        "x": prop("number", "水平位置", 0.0),
        "y": prop("number", "垂直位置", 0.0),
        "scale": prop("number", "缩放", 1.0),
        "volume": prop("number", "音量 0~1", 1.0),
        "overlay": prop("boolean", "是否放画中画轨", False),
        "loop": prop("boolean", "音频循环铺满", False),
        "fade_in": prop("number", "音频淡入秒数", 0),
        "fade_out": prop("number", "音频淡出秒数", 0),
        "reopen": prop("boolean", "写完是否打开剪映", True),
    }, ["name", "kind", "path"]),
    lambda a: draftops.apply_ops(a["name"], [{
        "op": a["kind"], "path": a["path"], "start": a.get("start", 0),
        "duration": a.get("duration"), "source_start": a.get("source_start", 0),
        "x": a.get("x", 0.0), "y": a.get("y", 0.0),
        "scale": a.get("scale", 1.0), "volume": a.get("volume", 1.0),
        "overlay": a.get("overlay", False), "loop": a.get("loop", False),
        "fade_in": a.get("fade_in", 0), "fade_out": a.get("fade_out", 0),
    }], a.get("reopen", True)),
)


# ================================================================ 去水词 / 字幕

server.tool(
    "jy_detect_pauses",
    "【零模型、零积分】用 ffmpeg 静音检测找出素材里的停顿。"
    "不需要 ASR，内存占用极低。返回静音区间列表。",
    schema({
        "path": prop("string", "素材绝对路径"),
        "noise_db": prop("number", "静音判定阈值（dB），越低越严", -35.0),
        "min_duration": prop("number", "最短静音时长（秒）", 0.35),
    }, ["path"]),
    lambda a: {
        "silences": media.detect_silences(a["path"], a.get("noise_db", -35.0),
                                          a.get("min_duration", 0.35)),
        "volume": media.detect_volume(a["path"]),
        "probe": media.probe(a["path"]),
    },
)

server.tool(
    "jy_transcribe",
    "【本地 ASR、零积分】识别语音并给出逐字时间戳。"
    "模型在独立子进程里跑，转写完立刻释放内存。"
    "words 的时间是相对整条素材的绝对秒数。",
    schema({
        "path": prop("string", "素材绝对路径"),
        "start": prop("number", "从第几秒开始", 0),
        "duration": prop("number", "识别多长（秒），省略则整条"),
        "language": prop("string", "语言", "zh", ["zh", "en", "ja", "ko", "yue", "auto"]),
    }, ["path"]),
    lambda a: speech.transcribe(a["path"], a.get("start", 0), a.get("duration"),
                                a.get("language", "zh")),
)

server.tool(
    "jy_plan_cuts",
    "生成去水词剪切方案。只给 silences 就能删长停顿（零模型）；"
    "给了 words 还能删语气词和连续重复。返回 keep 保留区间与 cuts 删除区间。",
    schema({
        "total_duration": prop("number", "素材总时长（秒）"),
        "silences": {"type": "array", "description": "jy_detect_pauses 的 silences",
                     "items": {"type": "object"}},
        "words": {"type": "array", "description": "jy_transcribe 的 words",
                  "items": {"type": "object"}},
        "level": prop("string", "语气词强度", "balanced",
                      ["conservative", "balanced", "aggressive"]),
        "min_pause": prop("number", "超过多少秒的停顿才删", 0.45),
        "keep_gap": prop("number", "每个切口保留多少秒气口", 0.12),
        "detect_repeats": prop("boolean", "是否检测连续重复", True),
    }, ["total_duration"]),
    lambda a: (cuts.plan_from_words(
        a["words"], a["total_duration"], a.get("level", "balanced"),
        a.get("min_pause", 0.45), a.get("keep_gap", 0.12),
        a.get("silences"), a.get("detect_repeats", True))
        if a.get("words") else
        cuts.plan_from_silences(a.get("silences") or [], a["total_duration"],
                                a.get("min_pause", 0.45), a.get("keep_gap", 0.12))),
)

server.tool(
    "jy_apply_cuts",
    "把剪切方案落成主轨片段（本地路线）。会自动关剪映、备份、写盘、重开。",
    schema({
        "name": prop("string", "草稿名称"),
        "plan": {"type": "object", "description": "jy_plan_cuts 的结果"},
        "video_path": prop("string", "素材绝对路径"),
        "volume": prop("number", "原声音量", 1.0),
        "clear_first": prop("boolean", "是否先清空工程", True),
        "reopen": prop("boolean", "写完是否打开剪映", True),
    }, ["name", "plan", "video_path"]),
    lambda a: draftops.apply_cut_plan(a["name"], a["plan"], a["video_path"],
                                     a.get("volume", 1.0), False,
                                     a.get("clear_first", True),
                                     a.get("reopen", True)),
)

server.tool(
    "jy_subtitles_from_words",
    "把逐字时间戳切成字幕条。offset 用于映射到成片时间轴。",
    schema({
        "words": {"type": "array", "description": "jy_transcribe 的 words",
                  "items": {"type": "object"}},
        "max_chars": prop("number", "每条最多字数", 16),
        "max_duration": prop("number", "每条最长秒数", 3.5),
        "offset": prop("number", "时间偏移（秒）", 0.0),
    }, ["words"]),
    lambda a: {"lines": cuts.words_to_subtitles(
        a["words"], a.get("max_chars", 16), a.get("max_duration", 3.5),
        0.5, a.get("offset", 0.0))},
)

server.tool(
    "jy_add_subtitles",
    "把字幕条写成文本轨（本地路线）。highlights 可给重点词单独上色。",
    schema({
        "name": prop("string", "草稿名称"),
        "lines": {"type": "array", "description": "字幕条 [{'text','start','end'}]",
                  "items": {"type": "object"}},
        "size": prop("number", "字号", 12.0),
        "color": prop("string", "文字颜色", "#FFFFFF"),
        "stroke_color": prop("string", "描边颜色", "#000000"),
        "stroke_width": prop("number", "描边宽度", 0.08),
        "x": prop("number", "水平位置", 0.0),
        "y": prop("number", "垂直位置", -0.55),
        "bold": prop("boolean", "加粗", False),
        "highlights": {"type": "array",
                       "description": "[{'text':'关键词','color':'#FFD700'}]",
                       "items": {"type": "object"}},
        "clear_text_tracks": prop("boolean", "是否先清空已有文字轨", True),
        "reopen": prop("boolean", "写完是否打开剪映", True),
    }, ["name", "lines"]),
    lambda a: draftops.add_subtitles(
        a["name"], a["lines"], a.get("size", 12.0), a.get("color", "#FFFFFF"),
        a.get("stroke_color", "#000000"), a.get("stroke_width", 0.08),
        a.get("y", -0.55), a.get("x", 0.0), 1, a.get("bold", False),
        clear_text_tracks=a.get("clear_text_tracks", True),
        reopen=a.get("reopen", True), highlights=a.get("highlights")),
)


# ================================================================ 批量切片 / 多版本

server.tool(
    "jy_plan_slices",
    "把长素材的字幕句聚成多条切片（批量切片）。返回每条的源区间与片内字幕。",
    schema({
        "sentences": {"type": "array", "description": "字幕句 [{'text','start','end'}]",
                      "items": {"type": "object"}},
        "min_len": prop("number", "每条最短秒数", 8.0),
        "max_len": prop("number", "每条最长秒数", 60.0),
        "max_slices": prop("number", "最多切几条", 20),
    }, ["sentences"]),
    lambda a: slicer.plan_slices(a["sentences"], a.get("min_len", 8.0),
                                 a.get("max_len", 60.0), a.get("max_slices", 20)),
)

server.tool(
    "jy_multi_versions",
    "从同一份剪切方案派生多个时长版本（如 30 秒版 / 60 秒版）。",
    schema({
        "plan": {"type": "object", "description": "jy_plan_cuts 的结果"},
        "versions": {"type": "array",
                     "description": "[{'name':'30秒版','max_duration':30}]",
                     "items": {"type": "object"}},
    }, ["plan", "versions"]),
    lambda a: {"versions": slicer.multi_versions(a["plan"], a["versions"])},
)


# ================================================================ 特效 / 转场 / 蒙版 / 关键帧

server.tool(
    "jy_list_effects",
    "查询剪映效果目录。free_only=true 只列不耗 VIP 的。"
    "kind: transition / video_effect / character_effect / filter / mask / "
    "video_intro / video_outro / text_intro / text_outro / text_loop / "
    "audio_effect / tone_effect",
    schema({
        "kind": prop("string", "目录类型", "transition",
                     list(fx.CATALOGS.keys())),
        "keyword": prop("string", "按名称包含匹配"),
        "free_only": prop("boolean", "只看免费", True),
        "limit": prop("number", "最多返回几条", 60),
    }, ["kind"]),
    lambda a: fx.list_catalog(a["kind"], a.get("keyword"),
                              a.get("free_only", True), a.get("limit", 60)),
)


def _edit_draft(name, fn, reopen=True):
    """统一的「关剪映 → 读 → 改 → 写 → 开」包装。"""
    guard.check("light")
    draftops.close_jianying()
    from jyctl.draft import Draft
    d = Draft(name).load()
    result = fn(d.content)
    d.save(backup=True)
    if reopen:
        d.open_in_jianying()
    return {"draft": d.name, "result": result, "reopened": reopen,
            "summary": d.summary()}


server.tool(
    "jy_add_transition",
    "给第 N 个视频片段的尾部加转场（本地路线）。先用 jy_list_effects(kind='transition') 查名称。",
    schema({
        "name": prop("string", "草稿名称"),
        "segment_index": prop("number", "第几个视频片段（从 0 起）", 0),
        "transition": prop("string", "转场名称", "叠化"),
        "duration": prop("number", "转场时长（秒），省略用默认"),
        "reopen": prop("boolean", "写完是否打开剪映", True),
    }, ["name", "transition"]),
    lambda a: _edit_draft(a["name"], lambda c: fx.add_transition(
        c, a.get("segment_index", 0), a["transition"], a.get("duration")),
        a.get("reopen", True)),
)

server.tool(
    "jy_add_mask",
    "给视频片段加蒙版。center_x/center_y 为像素偏移（相对素材中心），size 为高度占比。",
    schema({
        "name": prop("string", "草稿名称"),
        "segment_index": prop("number", "第几个视频片段", 0),
        "mask_type": prop("string", "蒙版类型", "矩形",
                          ["线性", "镜面", "圆形", "矩形", "爱心", "星形"]),
        "center_x": prop("number", "中心 X 偏移（像素）", 0.0),
        "center_y": prop("number", "中心 Y 偏移（像素）", 0.0),
        "size": prop("number", "高度占比 0~1", 0.5),
        "rect_width": prop("number", "矩形宽度（像素），省略按比例算"),
        "rotation": prop("number", "旋转角度", 0.0),
        "feather": prop("number", "羽化 0~1", 0.0),
        "invert": prop("boolean", "反转", False),
        "round_corner": prop("number", "圆角 0~1", 0.0),
        "reopen": prop("boolean", "写完是否打开剪映", True),
    }, ["name", "mask_type"]),
    lambda a: _edit_draft(a["name"], lambda c: fx.add_mask(
        c, a.get("segment_index", 0), a["mask_type"], a.get("center_x", 0.0),
        a.get("center_y", 0.0), a.get("size", 0.5), a.get("rect_width"),
        a.get("rotation", 0.0), a.get("feather", 0.0), a.get("invert", False),
        a.get("round_corner", 0.0)), a.get("reopen", True)),
)

server.tool(
    "jy_add_keyframes",
    "给片段加关键帧动画。prop: position_x / position_y / rotation / scale_x / "
    "scale_y / uniform_scale / alpha / saturation / contrast / brightness / volume。"
    "points 的 t 是相对片段起点的秒数。",
    schema({
        "name": prop("string", "草稿名称"),
        "segment_index": prop("number", "第几个片段", 0),
        "prop": prop("string", "属性", "alpha", list(fx.KEYFRAME_PROPS.keys())),
        "points": {"type": "array", "description": "[{'t':秒,'v':值}]",
                   "items": {"type": "object"}},
        "track_type": prop("string", "轨道类型", "video", ["video", "text", "audio"]),
        "reopen": prop("boolean", "写完是否打开剪映", True),
    }, ["name", "prop", "points"]),
    lambda a: _edit_draft(a["name"], lambda c: fx.add_keyframes(
        c, a.get("segment_index", 0), a["prop"], a["points"],
        a.get("track_type", "video")), a.get("reopen", True)),
)

server.tool(
    "jy_add_effect",
    "在独立特效轨加一段全局特效。params 为 0~100 的参数数组，按顺序对应效果参数。",
    schema({
        "name": prop("string", "草稿名称"),
        "effect": prop("string", "特效名称"),
        "kind": prop("string", "特效类别", "video_effect",
                     ["video_effect", "character_effect"]),
        "start": prop("number", "开始秒", 0.0),
        "duration": prop("number", "持续秒", 5.0),
        "params": {"type": "array", "description": "参数数组，0~100",
                   "items": {"type": "number"}},
        "reopen": prop("boolean", "写完是否打开剪映", True),
    }, ["name", "effect"]),
    lambda a: _edit_draft(a["name"], lambda c: fx.add_effect(
        c, a["effect"], a.get("start", 0.0), a.get("duration", 5.0),
        a.get("params"), a.get("kind", "video_effect")), a.get("reopen", True)),
)

server.tool(
    "jy_add_filter",
    "在独立滤镜轨加一段滤镜。intensity 0~1。",
    schema({
        "name": prop("string", "草稿名称"),
        "filter": prop("string", "滤镜名称"),
        "start": prop("number", "开始秒", 0.0),
        "duration": prop("number", "持续秒", 5.0),
        "intensity": prop("number", "强度 0~1", 0.5),
        "reopen": prop("boolean", "写完是否打开剪映", True),
    }, ["name", "filter"]),
    lambda a: _edit_draft(a["name"], lambda c: fx.add_filter(
        c, a["filter"], a.get("start", 0.0), a.get("duration", 5.0),
        a.get("intensity", 0.5)), a.get("reopen", True)),
)

server.tool(
    "jy_add_animation",
    "给片段加入场/出场/组合/循环动画。"
    "kind: intro / outro / group_animation（视频片段）、"
    "text_intro / text_outro / text_loop（文字片段）。",
    schema({
        "name": prop("string", "草稿名称"),
        "segment_index": prop("number", "第几个片段", 0),
        "kind": prop("string", "动画类别", "intro",
                     ["intro", "outro", "group_animation",
                      "text_intro", "text_outro", "text_loop"]),
        "animation": prop("string", "动画名称"),
        "duration": prop("number", "时长（秒），省略用默认"),
        "track_type": prop("string", "轨道类型", "video", ["video", "text"]),
        "reopen": prop("boolean", "写完是否打开剪映", True),
    }, ["name", "kind", "animation"]),
    lambda a: _edit_draft(a["name"], lambda c: fx.add_animation(
        c, a.get("segment_index", 0), a["kind"], a["animation"],
        a.get("duration"), a.get("track_type", "video")), a.get("reopen", True)),
)


# ================================================================ 包装：音效 / 花字

server.tool(
    "jy_add_audio_effect",
    "给音频或视频片段加音效/音色处理（如回音、水下、环绕音）。"
    "kind: audio_effect（场景音）/ tone_effect（音色）/ speech_to_song（声音成曲）。"
    "注意：这是对已有声音做处理，不是插入音效素材；"
    "要插入音效素材请用 jy_add_media(kind='audio')。",
    schema({
        "name": prop("string", "草稿名称"),
        "segment_index": prop("number", "第几个片段", 0),
        "effect": prop("string", "音效名称"),
        "kind": prop("string", "类别", "audio_effect",
                     ["audio_effect", "tone_effect", "speech_to_song"]),
        "params": {"type": "array", "description": "参数数组，0~100",
                   "items": {"type": "number"}},
        "track_type": prop("string", "轨道类型", "audio", ["audio", "video"]),
        "reopen": prop("boolean", "写完是否打开剪映", True),
    }, ["name", "effect"]),
    lambda a: _edit_draft(a["name"], lambda c: fx.add_audio_effect(
        c, a.get("segment_index", 0), a["effect"], a.get("params"),
        a.get("kind", "audio_effect"), a.get("track_type", "audio")),
        a.get("reopen", True)),
)

server.tool(
    "jy_add_text_effect",
    "给文字片段加花字或气泡。花字没有公开目录，必须提供剪映资源库里的 "
    "effect_id 与 resource_id（可从任意用过花字的工程里读出来）。"
    "style: text_effect（花字）/ text_shape（气泡）。",
    schema({
        "name": prop("string", "草稿名称"),
        "segment_index": prop("number", "第几个文字片段", 0),
        "effect_id": prop("string", "花字 effect_id"),
        "resource_id": prop("string", "花字 resource_id"),
        "style": prop("string", "类型", "text_effect", ["text_effect", "text_shape"]),
        "reopen": prop("boolean", "写完是否打开剪映", True),
    }, ["name", "effect_id", "resource_id"]),
    lambda a: _edit_draft(a["name"], lambda c: fx.add_text_effect(
        c, a.get("segment_index", 0), a["effect_id"], a["resource_id"],
        a.get("style", "text_effect")), a.get("reopen", True)),
)


# ================================================================ 包装：配乐

server.tool(
    "jy_add_music",
    "给草稿铺背景音乐（本地路线）。默认音量压低、加淡入淡出、循环铺满。",
    schema({
        "name": prop("string", "草稿名称"),
        "audio_path": prop("string", "音频绝对路径"),
        "start": prop("number", "开始秒", 0.0),
        "duration": prop("number", "持续秒，省略则铺到工程结束"),
        "volume": prop("number", "音量 0~1，口播 BGM 建议 0.15~0.25", 0.2),
        "fade_in": prop("number", "淡入秒", 1.2),
        "fade_out": prop("number", "淡出秒", 2.4),
        "loop": prop("boolean", "循环铺满", True),
        "reopen": prop("boolean", "写完是否打开剪映", True),
    }, ["name", "audio_path"]),
    lambda a: draftops.add_music(a["name"], a["audio_path"], a.get("start", 0.0),
                                 a.get("duration"), a.get("volume", 0.2),
                                 a.get("fade_in", 1.2), a.get("fade_out", 2.4),
                                 a.get("loop", True), a.get("reopen", True)),
)


# ================================================================ 官方路线桥接

server.tool(
    "jy_official_tools",
    "列出官方连接器当前可用的工具（实时通道）。这些工具走剪映自己的桥接，"
    "多数免费；只有提交任务给剪映 Agent 与 Hub 生成素材可能消耗积分。",
    schema({"refresh": prop("boolean", "强制刷新", False)}, []),
    lambda a: {"tools": [{"name": t["name"],
                          "description": (t.get("description") or "")[:400],
                          "required": (t.get("inputSchema") or {}).get("required", [])}
                         for t in BRIDGE.tools(a.get("refresh", False))]},
)

server.tool(
    "jy_official_call",
    "调用官方连接器的任意工具（实时通道）。"
    "⚠️ 涉及积分的工具：submit_task / create_and_submit_task / open_and_submit_task / "
    "resume_open_and_submit_task（交剪映 Agent 干活）以及 Hub 生成类。"
    "其余工具（列工程、打开、预览、导出、查状态）免费。"
    "调用前建议先 jy_official_tools 看参数。",
    schema({
        "tool": prop("string", "官方工具名"),
        "arguments": {"type": "object", "description": "参数对象"},
        "timeout": prop("number", "超时秒数", 600),
    }, ["tool"]),
    lambda a: BRIDGE.call(a["tool"], a.get("arguments") or {}, a.get("timeout", 600)),
)

server.tool(
    "jy_official_list_projects",
    "【免费】列出剪映本地工程（实时通道，不启动剪映）。",
    schema({
        "query": prop("string", "按名称包含匹配"),
        "kind": prop("string", "过滤类型", None, ["editor", "hub"]),
        "pageSize": prop("number", "每页条数", 20),
    }, []),
    lambda a: BRIDGE.call("list_projects", {k: v for k, v in a.items() if v is not None}),
)

server.tool(
    "jy_official_open_project",
    "【免费】在剪映里打开指定工程（实时通道，会真的拉起剪映）。",
    schema({
        "kind": prop("string", "工程类型", "editor", ["editor", "hub"]),
        "projectId": prop("string", "工程 id，来自 jy_official_list_projects"),
        "workspaceId": prop("string", "Hub 工作区 id"),
    }, ["kind"]),
    lambda a: BRIDGE.call("open_project", {k: v for k, v in a.items() if v is not None}),
)

server.tool(
    "jy_official_create_project",
    "【免费】新建空白草稿（只建不打开）。之后可以用本地 jy_* 工具往里写内容。",
    schema({
        "kind": prop("string", "工程类型", "editor", ["editor", "hub"]),
        "name": prop("string", "草稿名称"),
        "requestId": prop("string", "本次操作编号，重试沿用同一个"),
    }, ["kind", "requestId"]),
    lambda a: BRIDGE.call("create_project", {k: v for k, v in a.items() if v is not None}),
)

server.tool(
    "jy_official_state",
    "【免费】查剪映客户端与工作区状态（未启动会唤起）。",
    schema({"kind": prop("string", "类型", "editor", ["editor", "hub"])}, ["kind"]),
    lambda a: BRIDGE.call("get_jianying_state", {"kind": a["kind"]}),
)

server.tool(
    "jy_official_preview",
    "【免费】生成工程预览卡片（不导出）。",
    schema({
        "projectId": prop("string", "多轨工程 id"),
        "taskId": prop("string", "Hub 任务 id"),
        "workspaceId": prop("string", "Hub 工作区 id"),
        "title": prop("string", "卡片标题"),
    }, []),
    lambda a: BRIDGE.call("preview_video", {k: v for k, v in a.items() if v is not None}),
)

server.tool(
    "jy_official_export",
    "【免费】把剪映草稿导出成视频文件（会真的写文件）。",
    schema({
        "projectId": prop("string", "多轨工程 id"),
        "taskId": prop("string", "Hub 任务 id"),
        "workspaceId": prop("string", "Hub 工作区 id"),
        "requestId": prop("string", "本次操作编号"),
        "confirmed": prop("boolean", "多轨导出需为 true", True),
        "directory": prop("string", "导出目录"),
        "resolution": prop("string", "分辨率，如 1080P"),
        "format": prop("string", "格式，如 mp4"),
        "frameRate": prop("number", "帧率"),
    }, ["requestId"]),
    lambda a: BRIDGE.call("export_video", {k: v for k, v in a.items() if v is not None},
                          timeout=1800),
)


# ================================================================ 入口

def main():
    server.serve()


if __name__ == "__main__":
    main()
