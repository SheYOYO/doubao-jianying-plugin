# -*- coding: utf-8 -*-
"""特效层功能测试：在内存里造一个草稿内容，逐个施加效果，校验产出 JSON。

不碰任何真实工程。用法: python scripts/test_fx.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..")))

from jyagent import fx  # noqa: E402

US = 1_000_000


def make_content():
    from jyctl.segments import add_visual, add_text
    c = {"id": "TL_TEST", "tracks": [], "materials": {},
         "canvas_config": {"ratio": "16:9", "width": 1920, "height": 1080},
         "fps": 30.0, "duration": 0}
    # 测试只校验结构，不依赖本机素材路径（换设备也能跑）
    # 用一个不存在的路径也行，这里只要结构；probe 会失败所以直接造素材
    seg = {
        "id": "SEG1", "material_id": "MAT1",
        "source_timerange": {"start": 0, "duration": 5 * US},
        "target_timerange": {"start": 0, "duration": 5 * US},
        "extra_material_refs": [], "visible": True, "volume": 1.0,
        "speed": 1.0, "is_loop": False, "common_keyframes": [],
        "clip": {"alpha": 1.0, "flip": {"horizontal": False, "vertical": False},
                 "rotation": 0.0, "scale": {"x": 1.0, "y": 1.0},
                 "transform": {"x": 0.0, "y": 0.0}},
        "render_index": 0, "track_render_index": 0, "track_attribute": 0,
        "source": "segmentsourcenormal", "state": 0,
    }
    c["materials"]["videos"] = [{"id": "MAT1", "type": "video", "path": "x.mp4",
                                 "duration": 10 * US, "width": 1920, "height": 1080}]
    c["tracks"].append({"id": "TR1", "type": "video", "attribute": 0,
                        "flag": 0, "segments": [seg]})
    c["tracks"].append({"id": "TR2", "type": "text", "attribute": 0, "flag": 0,
                        "segments": []})
    add_text(c, "测试字幕", start=0, duration=3 * US)
    return c


def main():
    c = make_content()
    results = []

    def step(label, fn):
        try:
            r = fn()
            results.append((label, "OK", r))
        except Exception as e:
            results.append((label, "FAIL", f"{type(e).__name__}: {e}"))

    step("转场 叠化", lambda: fx.add_transition(c, 0, "叠化", 0.5))
    step("转场 中心旋转", lambda: fx.add_transition(c, 0, "中心旋转"))
    step("蒙版 圆形", lambda: fx.add_mask(c, 0, "圆形", 0, 0, 0.4))
    step("关键帧 alpha", lambda: fx.add_keyframes(
        c, 0, "alpha", [{"t": 0, "v": 0.0}, {"t": 1.0, "v": 1.0}]))
    step("关键帧 uniform_scale", lambda: fx.add_keyframes(
        c, 0, "uniform_scale", [{"t": 0, "v": 1.0}, {"t": 2.0, "v": 1.5}]))
    step("全局特效", lambda: fx.add_effect(c, _first_free("video_effect"),
                                        0.0, 5.0))
    step("滤镜", lambda: fx.add_filter(c, _first_free("filter"), 0.0, 5.0, 0.6))
    step("入场动画", lambda: fx.add_animation(c, 0, "intro",
                                            _first_free("intro"), None, "video"))
    step("出场动画", lambda: fx.add_animation(c, 0, "outro",
                                            _first_free("outro"), None, "video"))
    step("文字入场动画", lambda: fx.add_animation(c, 0, "text_intro",
                                              _first_free("text_intro"), None, "text"))

    print("=" * 70)
    for label, status, r in results:
        print(f"[{status}] {label:<20} {r}")
    print("=" * 70)

    # 结构校验
    print("\n=== 产出结构 ===")
    for k in sorted(c["materials"].keys()):
        v = c["materials"][k]
        if isinstance(v, list) and v:
            print(f"  materials.{k}: {len(v)} 项")
    print(f"  tracks: {[(t['type'], len(t['segments'])) for t in c['tracks']]}")

    seg = c["tracks"][0]["segments"][0]
    print(f"\n  视频片段 extra_material_refs: {len(seg['extra_material_refs'])}")
    print(f"  视频片段 common_keyframes: {len(seg['common_keyframes'])}")
    for k in seg["common_keyframes"]:
        print(f"    - {k['property_type']}: {len(k['keyframe_list'])} 帧")

    # 关键：能被 json 序列化（剪映要读）
    try:
        s = json.dumps(c, ensure_ascii=False)
        print(f"\n  JSON 序列化 OK，{len(s)} 字节")
    except Exception as e:
        print(f"\n  JSON 序列化失败: {e}")
        return 1

    # 检查没有把临时属性写进片段
    leaked = [k for k in seg if k.startswith("_jy")]
    print(f"  片段临时属性泄漏: {leaked or '无'}")

    fails = [r for r in results if r[1] == "FAIL"]
    print(f"\n失败 {len(fails)} / {len(results)}")
    return 1 if fails else 0


def _first_free(kind):
    return fx.list_catalog(kind, free_only=True, limit=1)["items"][0]["name"]


if __name__ == "__main__":
    sys.exit(main())
