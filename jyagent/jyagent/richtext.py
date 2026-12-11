# -*- coding: utf-8 -*-
"""富文本字幕：同一句话里给重点词单独上色。

剪映文本素材的 content 是一段 JSON，里面 styles 数组按字符区间（range）
分别描述样式。只要往 styles 里塞多段不同 fill 颜色的区间，
剪映就会渲染成多色文字——这就是「重点词高亮」的实现原理。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(os.path.dirname(HERE))   # .../Desktop/剪映
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from jyctl.segments import (  # noqa: E402
    _hex_to_rgb, _p, _register, _base_segment, _add_track, _touch_duration, uid,
)


def _style(text_len, start, end, size, color, stroke_color, stroke_width,
           bold, font_path):
    return {
        "fill": {"alpha": 1.0,
                 "content": {"render_type": "solid",
                             "solid": {"alpha": 1.0, "color": _hex_to_rgb(color)}}},
        "font": {"id": "", "path": _p(font_path) if os.path.exists(font_path) else ""},
        "size": size, "bold": bold, "italic": False, "underline": False,
        "strokes": [{"alpha": 1.0,
                     "content": {"render_type": "solid",
                                 "solid": {"alpha": 1.0,
                                           "color": _hex_to_rgb(stroke_color)}},
                     "width": stroke_width}],
        "range": [start, end],
        "useLetterColor": False,
        "effectStyle": {"id": "", "path": ""},
        "shadows": [],
    }


def split_ranges(text, highlights):
    """按高亮词把文本切成 [(start, end, color)] 区间。"""
    marks = [False] * len(text)
    colors = [None] * len(text)
    for h in highlights or []:
        word = h.get("text") or ""
        col = h.get("color") or "#FFD700"
        if not word:
            continue
        pos = text.find(word)
        while pos != -1:
            for i in range(pos, pos + len(word)):
                marks[i] = True
                colors[i] = col
            pos = text.find(word, pos + len(word))

    ranges = []
    i = 0
    n = len(text)
    while i < n:
        key = (marks[i], colors[i])
        j = i
        while j < n and (marks[j], colors[j]) == key:
            j += 1
        ranges.append((i, j, colors[i]))
        i = j
    return ranges


def add_rich_text(content, text, start=0, duration=3_000_000, size=12.0,
                  color="#FFFFFF", stroke_color="#000000", stroke_width=0.08,
                  x=0.0, y=-0.55, align=1, bold=False,
                  font_path=r"C:\Windows\Fonts\msyh.ttc",
                  highlights=None, render_index=14000, alpha=1.0):
    """添加一段可含高亮词的文字。highlights=[{'text':'词','color':'#FFD700'}]"""
    ranges = split_ranges(text, highlights)
    styles = [
        _style(len(text), s, e, size, c or color, stroke_color, stroke_width,
               bold, font_path)
        for (s, e, c) in ranges
    ]
    inner = {"text": text, "styles": styles}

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
        "font_name": "",
        "font_path": _p(font_path) if os.path.exists(font_path) else "",
        "font_resource_id": "", "font_source_platform": 0, "font_team_id": "",
        "font_title": "none", "font_url": "", "fonts": [],
        "force_apply_line_max_width": False, "group_id": "", "has_shadow": False,
        "initial_scale": 1.0, "inner_padding": -1.0, "is_rich_text": True,
        "italic_degree": 0, "ktv_color": "", "language": "", "layer_weight": 1,
        "line_feed": 1, "line_max_width": 0.82,
        "multi_language_current": "none", "name": "", "original_size": [],
        "preset_category": "", "preset_category_id": "",
        "preset_has_set_alignment": False, "preset_id": "", "preset_index": 0,
        "preset_name": "", "recognize_task_id": "", "recognize_type": 0,
        "relevance_segment": [], "shadow_alpha": 0.9, "shadow_angle": -45.0,
        "shadow_color": "", "shadow_distance": 5.0,
        "shadow_point": {"x": 0.636, "y": -0.636}, "shadow_smoothing": 0.45,
        "shape_clip_x": False, "shape_clip_y": False, "style_name": "",
        "sub_type": 0, "subtitle_keywords": None,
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
    seg["clip"] = {"alpha": alpha, "flip": {"horizontal": False, "vertical": False},
                   "rotation": 0.0, "scale": {"x": 1.0, "y": 1.0},
                   "transform": {"x": x, "y": y}}
    seg["extra_info"] = text
    _add_track(content, "text", seg)
    _touch_duration(content)
    return seg
