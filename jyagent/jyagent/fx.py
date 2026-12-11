# -*- coding: utf-8 -*-
"""转场 / 特效 / 滤镜 / 蒙版 / 关键帧 / 动画。

结构与素材目录（几千个效果的 id、md5、是否 VIP）来自开源项目
pyJianYingDraft（Apache-2.0），这里只做「查目录 + 注入 jyctl 草稿」的编排。

剪映素材容器键名对应关系：
    transitions        -> materials["transitions"]
    video_effects      -> materials["video_effects"]
    filters/mix_modes  -> materials["effects"]
    masks              -> materials["masks"] + materials["common_mask"]
    animations         -> materials["material_animations"]
    audio_effects      -> materials["audio_effects"]
"""
import os
import sys

from .mcp_core import ToolError

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(os.path.dirname(HERE))   # .../Desktop/剪映
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

US = 1_000_000


def _meta():
    try:
        import pyJianYingDraft as J
    except ImportError:
        raise ToolError(
            "未安装 pyJianYingDraft（特效/转场/蒙版的素材目录来自它）。"
            "请先调用 jy_setup 安装依赖。")
    return J


def _impl():
    """实现类（Transition / Mask / VideoEffect / Filter）在子模块里，不在顶层。"""
    _meta()
    from pyJianYingDraft import video_segment as VS
    return VS


def _ensure(content, key):
    return content.setdefault("materials", {}).setdefault(key, [])


# ---------------------------------------------------------------- 目录查询

CATALOGS = {
    "transition": ("TransitionType", "转场"),
    "video_effect": ("VideoSceneEffectType", "画面特效"),
    "character_effect": ("VideoCharacterEffectType", "人物特效"),
    "filter": ("FilterType", "滤镜"),
    "mask": ("MaskType", "蒙版"),
    "intro": ("IntroType", "视频入场动画"),
    "outro": ("OutroType", "视频出场动画"),
    "group_animation": ("GroupAnimationType", "组合动画"),
    "text_intro": ("TextIntro", "文字入场动画"),
    "text_outro": ("TextOutro", "文字出场动画"),
    "text_loop": ("TextLoopAnim", "文字循环动画"),
    "audio_effect": ("AudioSceneEffectType", "音频特效"),
    "tone_effect": ("ToneEffectType", "音色"),
}


def list_catalog(kind, keyword=None, free_only=True, limit=60):
    """列出可用效果目录。free_only=True 只列不耗 VIP 的。"""
    J = _meta()
    attr, label = CATALOGS.get(kind, (None, None))
    if attr is None:
        raise ToolError(f"未知目录类型 {kind}，可选：{', '.join(CATALOGS)}")
    enum = getattr(J, attr, None)
    if enum is None:
        raise ToolError(f"当前 pyJianYingDraft 版本没有 {attr}")

    out = []
    for member in enum:
        meta = member.value
        is_vip = bool(getattr(meta, "is_vip", False))
        if free_only and is_vip:
            continue
        # EffectMeta 用 name，AnimationMeta 用 title
        name = getattr(meta, "name", None) or getattr(meta, "title", "") or member.name
        if keyword and keyword not in name:
            continue
        item = {"name": name, "vip": is_vip}
        # EffectMeta.default_duration 与 AnimationMeta.duration 都是微秒
        dur = getattr(meta, "default_duration", None)
        if dur is None:
            dur = getattr(meta, "duration", None)
        if dur is not None:
            item["default_duration_s"] = round(float(dur) / US, 3)
        out.append(item)
        if len(out) >= limit:
            break
    return {"kind": kind, "label": label, "count": len(out),
            "free_only": free_only, "items": out}


def _find_meta(kind, name):
    J = _meta()
    attr, _ = CATALOGS[kind]
    enum = getattr(J, attr)
    for member in enum:
        meta = member.value
        cur = getattr(meta, "name", None) or getattr(meta, "title", "")
        if cur == name or member.name == name:
            return member
    raise ToolError(f"在 {kind} 目录里找不到「{name}」，可用 jy_list_effects 查询。")


# ---------------------------------------------------------------- 片段定位

def _tracks(content, track_type):
    return [t for t in content.get("tracks", []) if t.get("type") == track_type]


def _segments(content, track_type="video", track_index=0):
    trs = _tracks(content, track_type)
    if not trs:
        raise ToolError(f"工程里没有 {track_type} 轨道。")
    if track_index >= len(trs):
        raise ToolError(f"{track_type} 轨道只有 {len(trs)} 条，索引 {track_index} 越界。")
    return trs[track_index].get("segments", [])


def _pick_segment(content, track_type, segment_index):
    segs = _segments(content, track_type)
    if not segs:
        raise ToolError(f"{track_type} 轨道上没有片段。")
    if segment_index < 0 or segment_index >= len(segs):
        raise ToolError(f"片段索引 {segment_index} 越界，该轨道共 {len(segs)} 段。")
    return segs[segment_index]


# ---------------------------------------------------------------- 转场

def add_transition(content, segment_index=0, name="叠化", duration=None,
                   track_index=0):
    """给第 N 个视频片段的**尾部**加转场（剪映转场挂在片段结尾）。"""
    VS = _impl()
    seg = _pick_segment(content, "video", segment_index)
    member = _find_meta("transition", name)
    tr = VS.Transition(member, None if duration is None else int(duration * US))
    _ensure(content, "transitions").append(tr.export_json())
    seg.setdefault("extra_material_refs", []).append(tr.global_id)
    return {"transition": name, "duration_us": tr.duration,
            "segment_index": segment_index, "material_id": tr.global_id}


# ---------------------------------------------------------------- 蒙版

def add_mask(content, segment_index=0, mask_type="矩形", center_x=0.0, center_y=0.0,
             size=0.5, rect_width=None, rotation=0.0, feather=0.0, invert=False,
             round_corner=0.0, track_index=0):
    """给视频片段加蒙版。center_x/center_y 为像素偏移（相对素材中心）。"""
    VS = _impl()
    seg = _pick_segment(content, "video", segment_index)

    mat = None
    for m in content.get("materials", {}).get("videos", []):
        if m.get("id") == seg.get("material_id"):
            mat = m
            break
    mw = (mat or {}).get("width") or 1920
    mh = (mat or {}).get("height") or 1080

    member = _find_meta("mask", mask_type)
    mmeta = member.value
    w = rect_width if rect_width is not None else \
        size * mh * mmeta.default_aspect_ratio / mw
    mask = VS.Mask(mmeta,
                  center_x / (mw / 2), center_y / (mh / 2),
                  w=w, h=size, ratio=mmeta.default_aspect_ratio,
                  rot=rotation, inv=invert, feather=feather, round_corner=round_corner)
    _ensure(content, "masks").append(mask.export_json())
    _ensure(content, "common_mask").append(mask.export_common_json())
    seg.setdefault("extra_material_refs", []).append(mask.global_id)
    return {"mask": mask_type, "segment_index": segment_index,
            "material_id": mask.global_id}


# ---------------------------------------------------------------- 关键帧

KEYFRAME_PROPS = {
    "position_x": "KFTypePositionX",
    "position_y": "KFTypePositionY",
    "rotation": "KFTypeRotation",
    "scale_x": "KFTypeScaleX",
    "scale_y": "KFTypeScaleY",
    "uniform_scale": "UNIFORM_SCALE",
    "alpha": "KFTypeAlpha",
    "saturation": "KFTypeSaturation",
    "contrast": "KFTypeContrast",
    "brightness": "KFTypeBrightness",
    "volume": "KFTypeVolume",
}


def add_keyframes(content, segment_index=0, prop="alpha", points=None,
                  track_type="video", track_index=0):
    """给片段加关键帧。points=[{'t':秒(相对片段起点),'v':值}]"""
    if not points:
        raise ToolError("points 不能为空。")
    if prop not in KEYFRAME_PROPS:
        raise ToolError(f"未知属性 {prop}，可选：{', '.join(KEYFRAME_PROPS)}")

    seg = _pick_segment(content, track_type, segment_index)
    kfs = seg.setdefault("common_keyframes", [])
    prop_type = KEYFRAME_PROPS[prop]

    lst = None
    for k in kfs:
        if k.get("property_type") == prop_type:
            lst = k
            break
    if lst is None:
        import uuid as _uuid
        lst = {"id": _uuid.uuid4().hex, "keyframe_list": [],
               "material_id": "", "property_type": prop_type}
        kfs.append(lst)

    import uuid as _uuid
    for p in points:
        lst["keyframe_list"].append({
            "curveType": "Line", "graphID": "",
            "left_control": {"x": 0.0, "y": 0.0},
            "right_control": {"x": 0.0, "y": 0.0},
            "id": _uuid.uuid4().hex,
            "time_offset": int(float(p["t"]) * US),
            "values": [float(p["v"])],
        })
    lst["keyframe_list"].sort(key=lambda k: k["time_offset"])
    return {"prop": prop, "keyframes": len(lst["keyframe_list"]),
            "segment_index": segment_index}


# ---------------------------------------------------------------- 特效 / 滤镜轨

def _effect_segment(material_id, start_us, dur_us):
    import uuid as _uuid
    return {
        "id": _uuid.uuid4().hex, "material_id": material_id,
        "source_timerange": None,
        "target_timerange": {"start": start_us, "duration": dur_us},
        "extra_material_refs": [], "visible": True, "volume": 1.0,
        "speed": 1.0, "is_loop": False, "is_tone_modify": False,
        "reverse": False, "intensifies_audio": False,
        "clip": {"alpha": 1.0, "flip": {"horizontal": False, "vertical": False},
                 "rotation": 0.0, "scale": {"x": 1.0, "y": 1.0},
                 "transform": {"x": 0.0, "y": 0.0}},
        "common_keyframes": [], "keyframe_refs": [],
        "render_index": 0, "track_render_index": 0, "track_attribute": 0,
        "enable_adjust": True, "enable_color_curves": True, "enable_color_wheels": True,
        "enable_color_match_adjust": False, "enable_color_correct_adjust": False,
        "enable_adjust_mask": True, "enable_video_mask": True,
        "is_placeholder": False, "is_text_animation": False, "lyrics_keyframes": [],
        "source": "segmentsourcenormal", "state": 0, "extra_info": "",
        "template_id": "", "template_scene": "default", "desc": "",
        "group_container": None, "raw_segment_id": "", "cartoon": False,
    }


def _append_track_segment(content, track_type, segment):
    import uuid as _uuid
    tracks = content.setdefault("tracks", [])
    tr = None
    for t in tracks:
        if t.get("type") == track_type:
            tr = t
            break
    if tr is None:
        tr = {"id": _uuid.uuid4().hex, "type": track_type,
              "attribute": 0, "flag": 0, "segments": []}
        tracks.append(tr)
    tr["segments"].append(segment)
    tr["segments"].sort(key=lambda s: s["target_timerange"]["start"])
    return tr


def add_effect(content, name, start=0.0, duration=5.0, params=None, kind="video_effect"):
    """在独立特效轨上加一段全局特效。"""
    VS = _impl()
    member = _find_meta(kind, name)
    eff = VS.VideoEffect(member, params, apply_target_type=2)
    _ensure(content, "video_effects").append(eff.export_json())
    seg = _effect_segment(eff.global_id, int(start * US), int(duration * US))
    _append_track_segment(content, "effect", seg)
    return {"effect": name, "start": start, "duration": duration,
            "material_id": eff.global_id}


def add_filter(content, name, start=0.0, duration=5.0, intensity=0.5):
    """在独立滤镜轨上加一段滤镜。intensity 0~1。"""
    VS = _impl()
    member = _find_meta("filter", name)
    flt = VS.Filter(member.value, intensity, apply_target_type=2)
    _ensure(content, "effects").append(flt.export_json())
    seg = _effect_segment(flt.global_id, int(start * US), int(duration * US))
    _append_track_segment(content, "filter", seg)
    return {"filter": name, "intensity": intensity, "start": start,
            "duration": duration, "material_id": flt.global_id}


# ---------------------------------------------------------------- 片段动画

def add_animation(content, segment_index=0, kind="intro", name=None,
                  duration=None, track_type="video"):
    """给片段加入场/出场/组合/循环动画。

    kind: intro / outro / group_animation（视频片段）
          text_intro / text_outro / text_loop（文字片段）
    """
    _meta()
    from pyJianYingDraft.animation import (SegmentAnimations, VideoAnimation,
                                           Text_animation)

    seg = _pick_segment(content, track_type, segment_index)
    if name is None:
        raise ToolError("必须指定动画名称，可用 jy_list_effects 查询。")
    member = _find_meta(kind, name)
    meta = member.value
    dur = int((duration * US) if duration is not None else meta.duration)

    seg_dur = seg["target_timerange"]["duration"]
    is_text = kind.startswith("text_")
    # 出场动画贴着片段尾部
    start = max(seg_dur - dur, 0) if kind in ("outro", "text_outro") else 0

    anim = Text_animation(member, start, dur) if is_text \
        else VideoAnimation(member, start, dur)

    # 复用该片段已有的动画容器（同一片段的入/出场动画必须放在同一个容器里）
    mats = _ensure(content, "material_animations")
    anims = None
    for ref in seg.get("extra_material_refs", []):
        for m in mats:
            if m.get("id") == ref and m.get("type") == "sticker_animation":
                anims = SegmentAnimations()
                anims.animation_id = ref
                # 从已导出的 JSON 还原已有动画，保留冲突校验能力
                from pyJianYingDraft.animation import Animation
                for a in m.get("animations", []):
                    stub = Animation.__new__(Animation)
                    stub.name = a.get("name", "")
                    stub.effect_id = a.get("id", "")
                    stub.resource_id = a.get("resource_id", "")
                    stub.start = a.get("start", 0)
                    stub.duration = a.get("duration", 0)
                    stub.animation_type = a.get("type", "in")
                    stub.is_video_animation = a.get("material_type") == "video"
                    anims.animations.append(stub)
                break
        if anims:
            break

    if anims is None:
        anims = SegmentAnimations()
        mats.append(anims.export_json())
        seg.setdefault("extra_material_refs", []).append(anims.animation_id)

    try:
        anims.add_animation(anim)
    except ValueError as e:
        raise ToolError(str(e))

    for i, m in enumerate(mats):
        if m.get("id") == anims.animation_id:
            mats[i] = anims.export_json()
            break

    return {"animation": name, "kind": kind, "start_us": start,
            "duration_us": dur, "segment_index": segment_index,
            "material_id": anims.animation_id}


# ---------------------------------------------------------------- 音效 / 音色

def add_audio_effect(content, segment_index=0, name=None, params=None,
                     kind="audio_effect", track_type="audio"):
    """给音频/视频片段加音效或音色。

    kind: audio_effect（场景音）/ tone_effect（音色）/ speech_to_song（声音成曲）
    """
    _meta()
    from pyJianYingDraft.audio_segment import AudioEffect

    seg = _pick_segment(content, track_type, segment_index)
    if name is None:
        raise ToolError("必须指定音效名称，可用 jy_list_effects(kind='audio_effect') 查询。")
    member = _find_meta(kind, name)
    eff = AudioEffect(member, params)
    _ensure(content, "audio_effects").append(eff.export_json())
    seg.setdefault("extra_material_refs", []).append(eff.effect_id)
    return {"audio_effect": name, "kind": kind,
            "segment_index": segment_index, "material_id": eff.effect_id}


# ---------------------------------------------------------------- 花字 / 气泡

def add_text_effect(content, segment_index=0, effect_id=None, resource_id=None,
                    style="text_effect"):
    """给文字片段加花字或气泡。

    花字/气泡没有公开的效果目录，必须由调用方提供剪映资源库里的
    effect_id 与 resource_id（可从任意一个用了花字的工程里读出来）。
    style: text_effect（花字）/ text_shape（气泡）
    """
    _meta()
    from pyJianYingDraft.text_segment import TextBubble, TextEffect

    if not effect_id or not resource_id:
        raise ToolError("花字/气泡必须提供 effect_id 与 resource_id。")
    seg = _pick_segment(content, "text", segment_index)
    obj = TextEffect(effect_id, resource_id) if style == "text_effect" \
        else TextBubble(effect_id, resource_id)
    _ensure(content, "effects").append(obj.export_json())
    seg.setdefault("extra_material_refs", []).append(obj.global_id)
    return {"text_effect": effect_id, "resource_id": resource_id,
            "style": style, "segment_index": segment_index,
            "material_id": obj.global_id}
