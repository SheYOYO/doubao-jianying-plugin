# -*- coding: utf-8 -*-
"""素材与片段构造器：生成剪映 11.9.1 可识别的 material / segment / track 结构。

所有时间单位为微秒（1 秒 = 1_000_000）。
"""
import json
import os
import uuid

from .media import probe, US

PHOTO_DURATION = 10800_000_000  # 图片素材在剪映中的"无限"时长


def uid():
    return str(uuid.uuid4()).upper()


def _p(path):
    return os.path.abspath(path).replace("\\", "/")


def _crop():
    return {"upper_left_x": 0.0, "upper_left_y": 0.0,
            "upper_right_x": 1.0, "upper_right_y": 0.0,
            "lower_left_x": 0.0, "lower_left_y": 1.0,
            "lower_right_x": 1.0, "lower_right_y": 1.0}


def _clip(x=0.0, y=0.0, sx=1.0, sy=1.0, alpha=1.0, rotation=0.0):
    return {"alpha": alpha, "flip": {"horizontal": False, "vertical": False},
            "rotation": rotation, "scale": {"x": sx, "y": sy},
            "transform": {"x": x, "y": y}}


def _speed(speed=1.0):
    return {"id": uid(), "type": "speed", "mode": 0, "speed": speed, "curve_speed": None}


def _canvas(color="#000000", blur=0.0):
    return {"id": uid(), "type": "canvas_color", "album_image": "", "blur": blur,
            "color": color, "image": "", "image_id": "", "image_name": "",
            "source_platform": 0, "team_id": "", "image_url": ""}


def _scmap():
    return {"id": uid(), "type": "none", "audio_channel_mapping": 0, "is_config_open": False}


def _video_algorithm():
    return {"algorithms": [], "deflicker": None, "motion_blur_config": None,
            "noise_reduction": None, "path": "", "quality_enhance": None,
            "time_range": None, "ai_expression_driven": None,
            "ai_motion_driven": None, "complement_frame_config": None}


def _base_segment(mat_id, start, dur, src_start=0, refs=None, render_index=0):
    return {
        "id": uid(), "material_id": mat_id,
        "source_timerange": {"start": src_start, "duration": dur},
        "target_timerange": {"start": start, "duration": dur},
        "extra_material_refs": list(refs or []),
        "visible": True, "volume": 1.0, "speed": 1.0, "is_loop": False,
        "is_tone_modify": False, "reverse": False, "intensifies_audio": False,
        "clip": _clip(), "common_keyframes": [], "keyframe_refs": [],
        "render_index": render_index, "track_render_index": 0, "track_attribute": 0,
        "enable_adjust": True, "enable_color_curves": True, "enable_hsl": True,
        "enable_color_wheels": True, "enable_lut": True,
        "enable_smart_color_adjust": False, "last_nonzero_volume": 1.0,
        "hdr_settings": None, "group_container": None, "raw_segment_id": "",
        "template_id": "", "template_scene": "default", "uniform_scale": None,
        "extra_info": "", "caption_info": None, "cartoon": False,
        "clip_settings": None, "desc": "", "digital_human_template_group_id": "",
        "enable_color_match_adjust": False, "enable_color_correct_adjust": False,
        "enable_adjust_mask": True, "enable_video_mask": True,
        "is_placeholder": False, "is_text_animation": False, "lyrics_keyframes": [],
        "responsive_layout": None, "source": "segmentsourcenormal", "state": 0,
    }


def _visual_material(path, kind, width, height, duration_us, has_audio):
    return {
        "id": uid(), "type": kind, "path": _p(path),
        "material_name": os.path.basename(path),
        "duration": duration_us, "width": width, "height": height,
        "has_audio": has_audio, "category_name": "local", "source_platform": 0,
        "extra_type_option": 0, "crop": _crop(), "crop_ratio": "free",
        "crop_scale": 1.0, "matte_path": "", "reverse_path": "",
        "intensifies_audio_path": "", "intensifies_path": "",
        "is_unified_beauty_mode": False, "local_id": "", "local_material_id": "",
        "material_id": "", "material_url": "", "media_path": "",
        "object_locked": None, "origin_material_id": "", "picture_from": "none",
        "picture_set_category_id": "", "picture_set_category_name": "",
        "request_id": "", "reverse_intensifies_path": "", "smart_motion": None,
        "source": 0, "team_id": "", "is_ai_generate_content": False,
        "cartoon_path": "",
        "stable": {"matrix_path": "", "stable_level": 0,
                   "time_range": {"duration": 0, "start": 0}},
        "video_algorithm": _video_algorithm(),
    }


def _register(content, key, mat):
    content.setdefault("materials", {}).setdefault(key, []).append(mat)
    return mat


def _add_track(content, track_type, segment, attribute=0, flag=0):
    """把片段放进同类型轨道。

    优先复用时间上不冲突的已有轨道，避免每段各建一轨；
    只有真正重叠（如画中画、同时显示的多行文字）才新建轨道。
    """
    tracks = content.setdefault("tracks", [])
    tr = segment["target_timerange"]
    new_start, new_end = tr["start"], tr["start"] + tr["duration"]

    def overlaps(track):
        for s in track.get("segments", []):
            t = s["target_timerange"]
            if new_start < t["start"] + t["duration"] and t["start"] < new_end:
                return True
        return False

    target = None
    for t in tracks:
        if (t.get("type") == track_type
                and t.get("attribute", 0) == attribute
                and not overlaps(t)):
            target = t
            break
    if target is None:
        target = {"id": uid(), "type": track_type, "attribute": attribute,
                  "flag": flag, "segments": []}
        tracks.append(target)
    target["segments"].append(segment)
    target["segments"].sort(key=lambda s: s["target_timerange"]["start"])
    return target


def _touch_duration(content):
    end = 0
    for t in content.get("tracks", []):
        for s in t.get("segments", []):
            tr = s["target_timerange"]
            end = max(end, tr["start"] + tr["duration"])
    content["duration"] = end


# ---------------------------------------------------------------- 图片 / 视频

def add_visual(content, path, start=0, duration=None, width=None, height=None,
               x=0.0, y=0.0, scale=1.0, alpha=1.0, volume=1.0,
               source_start=0, overlay=False):
    """向主视频轨（或画中画轨）添加图片 / 视频。

    start / duration / source_start 单位为秒或微秒由调用方统一（此处用微秒）。
    overlay=True 时新建画中画轨，不占用主轨。
    """
    info = probe(path)
    kind = "photo" if info["kind"] == "photo" else "video"
    w = width or info["width"] or 1920
    h = height or info["height"] or 1080
    if kind == "photo":
        mat_dur = PHOTO_DURATION
        dur = duration if duration is not None else 3 * US
    else:
        mat_dur = info["duration_us"] or (duration if duration else 5 * US)
        avail = max(mat_dur - source_start, 0)
        if duration is None:
            dur = avail or 5 * US
        else:
            dur = min(duration, avail) if avail else duration

    mat = _visual_material(path, kind, w, h, mat_dur,
                           has_audio=(kind == "video"))
    _register(content, "videos", mat)
    sp = _register(content, "speeds", _speed())
    cv = _register(content, "canvases", _canvas())
    sc = _register(content, "sound_channel_mappings", _scmap())

    seg = _base_segment(mat["id"], start, dur, source_start,
                        refs=[sp["id"], cv["id"], sc["id"]],
                        render_index=1 if overlay else 0)
    seg["clip"] = _clip(x=x, y=y, sx=scale, sy=scale, alpha=alpha)
    seg["volume"] = volume
    seg["last_nonzero_volume"] = volume
    _add_track(content, "video", seg, attribute=1 if overlay else 0)
    _touch_duration(content)
    return seg


# ---------------------------------------------------------------- 音频

def add_audio(content, path, start=0, duration=None, volume=1.0,
              source_start=0, fade_in=0, fade_out=0, loop=False):
    info = probe(path)
    mat_dur = info["duration_us"] or (duration if duration else 5 * US)
    avail = max(mat_dur - source_start, 0)
    if duration is None:
        dur = avail or 5 * US
    else:
        dur = duration
        if not loop and avail and dur > avail:
            dur = avail  # 源不够长时夹紧，避免产生无素材的空响区间
    mat = {
        "id": uid(), "type": "extract_music", "path": _p(path),
        "material_name": os.path.basename(path), "duration": mat_dur,
        "category_name": "local", "source_platform": 0, "wave_points": [],
        "music_id": "", "effect_id": "", "request_id": "", "team_id": "",
        "video_id": "", "app_id": 0, "extra_type_option": 0, "has_audio": True,
        "is_ai_generate_content": False, "is_text_read": False,
        "check_flag": 1, "intensifies_path": "", "local_material_id": "",
        "name": os.path.basename(path), "sound_separate_type": "",
        "type": "extract_music", "unique_id": "", "video_algorithm": None,
    }
    _register(content, "audios", mat)
    sp = _register(content, "speeds", _speed())
    sc = _register(content, "sound_channel_mappings", _scmap())
    seg = _base_segment(mat["id"], start, dur, source_start,
                        refs=[sp["id"], sc["id"]])
    seg["volume"] = volume
    seg["last_nonzero_volume"] = volume
    seg["is_tone_modify"] = False
    seg["is_loop"] = bool(loop)
    if fade_in or fade_out:
        fade = {"id": uid(), "type": "audio_fade",
                "fade_in_duration": int(fade_in), "fade_out_duration": int(fade_out),
                "fade_type": 0}
        _register(content, "audio_fades", fade)
        seg["extra_material_refs"].append(fade["id"])
    _add_track(content, "audio", seg)
    _touch_duration(content)
    return seg


# ---------------------------------------------------------------- 文字

def _hex_to_rgb(c):
    c = c.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return [int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]


def add_text(content, text, start=0, duration=3 * US, size=8.0,
             color="#FFFFFF", x=0.0, y=-0.6, align=1,
             font_path=r"C:\Windows\Fonts\msyh.ttc",
             stroke_color="#000000", stroke_width=0.08,
             bold=False, alpha=1.0, render_index=14000):
    """添加一段文字。x / y 为归一化坐标，范围约 -1 ~ 1，原点在画面中心。"""
    rgb = _hex_to_rgb(color)
    srgb = _hex_to_rgb(stroke_color)
    style = {
        "fill": {"alpha": 1.0, "content": {"render_type": "solid",
                                           "solid": {"alpha": 1.0, "color": rgb}}},
        "font": {"id": "", "path": _p(font_path) if os.path.exists(font_path) else ""},
        "size": size, "bold": bold, "italic": False, "underline": False,
        "strokes": [{"alpha": 1.0,
                     "content": {"render_type": "solid",
                                 "solid": {"alpha": 1.0, "color": srgb}},
                     "width": stroke_width}],
        "range": [0, len(text)], "useLetterColor": False,
        "effectStyle": {"id": "", "path": ""}, "shadows": [],
    }
    inner = {"text": text, "styles": [style]}
    mat = {
        "id": uid(), "type": "text",
        "content": json.dumps(inner, ensure_ascii=False),
        "typesetting": 0, "alignment": align, "letter_spacing": 0.0,
        "line_spacing": 0.02, "font_size": size, "scale_x": 1.0, "scale_y": 1.0,
        "text_color": color, "text_alpha": alpha, "global_alpha": alpha,
        "bold_width": 0.0, "border_alpha": 1.0, "border_color": stroke_color,
        "border_width": stroke_width, "background_alpha": 1.0,
        "background_color": "", "background_height": 0.14,
        "background_horizontal_offset": 0.0, "background_round_radius": 0.0,
        "background_style": 0, "background_vertical_offset": 0.0,
        "background_width": 0.14, "check_flag": 7,
        "combo_info": {"text_templates": []},
        "fixed_height": -1.0, "fixed_width": -1.0,
        "font_category_id": "", "font_category_name": "", "font_id": "",
        "font_name": "", "font_path": _p(font_path) if os.path.exists(font_path) else "",
        "font_resource_id": "", "font_source_platform": 0, "font_team_id": "",
        "font_title": "none", "font_url": "", "fonts": [],
        "force_apply_line_max_width": False, "group_id": "", "has_shadow": False,
        "initial_scale": 1.0, "inner_padding": -1.0, "is_rich_text": False,
        "italic_degree": 0, "ktv_color": "", "language": "", "layer_weight": 1,
        "line_feed": 1, "line_max_width": 0.82, "multi_language_current": "none",
        "name": "", "original_size": [], "preset_category": "",
        "preset_category_id": "", "preset_has_set_alignment": False,
        "preset_id": "", "preset_index": 0, "preset_name": "",
        "recognize_task_id": "", "recognize_type": 0, "relevance_segment": [],
        "shadow_alpha": 0.9, "shadow_angle": -45.0, "shadow_color": "",
        "shadow_distance": 5.0, "shadow_point": {"x": 0.636, "y": -0.636},
        "shadow_smoothing": 0.45, "shape_clip_x": False, "shape_clip_y": False,
        "style_name": "", "sub_type": 0, "subtitle_keywords": None,
        "subtitle_template_original_fontsize": 0.0, "text_curve": None,
        "text_preset_resource_id": "", "text_size": size, "text_to_audio_ids": [],
        "tts_auto_update": False, "underline": False, "underline_offset": 0.22,
        "underline_width": 0.05, "use_effect_default_color": True,
        "words": {"end_time": [], "start_time": [], "text": []},
        "add_type": 0, "base_content": "", "apply_text_to": "",
    }
    _register(content, "texts", mat)
    seg = _base_segment(mat["id"], start, duration, 0, refs=[],
                        render_index=render_index)
    seg["clip"] = _clip(x=x, y=y, alpha=alpha)
    seg["extra_info"] = text
    _add_track(content, "text", seg)
    _touch_duration(content)
    return seg


def set_canvas(content, width=1920, height=1080, ratio="16:9", background="#000000"):
    content["canvas_config"] = {
        "ratio": ratio, "width": width, "height": height,
        "background": {"color": background, "alpha": 1.0, "blur": 0.0, "type": "color"},
    }


def set_fps(content, fps=30.0):
    content["fps"] = float(fps)