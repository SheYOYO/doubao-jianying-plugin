# -*- coding: utf-8 -*-
"""草稿读写与重载。

剪映 11.9.1 的真实存储结构（本机实测）：

    <草稿目录>/
        draft_content.json                     ← 兼容镜像（不是真源）
        draft_meta_info.json                   ← 工程元信息、时长
        timeline_layout.json                   ← 当前激活的时间线
        Timelines/
            project.json                       ← 时间线索引
            <时间线ID>/draft_content.json      ← 真正的时间线内容
"""
import json
import os
import shutil
import subprocess
import time
from contextlib import contextmanager

from .segments import set_canvas, set_fps, _touch_duration

US = 1_000_000
APP_VERSION_TARGET = "195.0.0"


def draft_root():
    base = os.environ.get("LOCALAPPDATA", "")
    return os.path.join(base, "JianyingPro", "User Data", "Projects", "com.lveditor.draft")


def _read_json(path):
    """读 JSON；文件不存在或已加密时返回 None。"""
    if not os.path.isfile(path):
        return None
    try:
        return json.loads(open(path, "r", encoding="utf-8").read())
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def list_drafts():
    """列出本机所有草稿。

    encrypted 表示剪映已把文件加密；editable 表示本接口能否编辑
    （加密但存在 jyctl 明文状态副本时，仍可编辑）。
    """
    root = draft_root()
    out = []
    if not os.path.isdir(root):
        return out
    for name in sorted(os.listdir(root)):
        p = os.path.join(root, name)
        if not os.path.isfile(os.path.join(p, "draft_meta_info.json")):
            continue
        m = _read_json(os.path.join(p, "draft_meta_info.json"))
        shadow = _read_json(os.path.join(p, ".jyctl_meta.json"))
        state = _read_json(os.path.join(p, ".jyctl_state.json"))
        eff = m or shadow
        out.append({
            "name": name,
            "id": (eff or {}).get("draft_id"),
            "path": p,
            "duration_us": (eff or {}).get("tm_duration"),
            "encrypted": m is None,
            "editable": eff is not None and (m is not None or state is not None),
        })
    return out


def jianying_pids():
    r = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "(Get-Process JianyingPro -ErrorAction SilentlyContinue).Id"],
        capture_output=True, text=True)
    return [int(x) for x in r.stdout.split() if x.strip().isdigit()]


def close_jianying(wait=3.0):
    """强制结束剪映。

    必须强杀而非正常退出：正常退出会把内存中的工程回写磁盘，
    覆盖掉外部刚写入的内容。
    """
    pids = jianying_pids()
    if not pids:
        return False
    subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Get-Process JianyingPro -ErrorAction SilentlyContinue | Stop-Process -Force"],
        capture_output=True)
    deadline = time.time() + wait + 5
    while time.time() < deadline and jianying_pids():
        time.sleep(0.4)
    time.sleep(1.0)
    return True


class DraftNotFound(Exception):
    pass


class DraftEncrypted(Exception):
    pass


class Draft:
    def __init__(self, name_or_id):
        root = draft_root()
        path = os.path.join(root, name_or_id)
        if not os.path.isdir(path):
            for d in list_drafts():
                if d["id"] == name_or_id:
                    path = d["path"]
                    break
            else:
                raise DraftNotFound(f"找不到草稿：{name_or_id}")
        self.path = path
        self.name = os.path.basename(path)
        self.content = None
        self.meta = None
        self.timeline_id = None
        self.source = None

    # ------------------------------------------------------------ 定位

    def _resolve_timeline(self):
        idx = _read_json(os.path.join(self.path, "Timelines", "project.json"))
        if idx:
            mid = idx.get("main_timeline_id")
            if mid:
                return mid
            tl = idx.get("timelines") or []
            if tl:
                return tl[0]["id"]
        lay = _read_json(os.path.join(self.path, "timeline_layout.json"))
        if lay:
            return lay.get("activeTimeline")
        st = _read_json(self.state_file)
        if st:
            return st.get("id")
        return None

    @property
    def timeline_file(self):
        return os.path.join(self.path, "Timelines", self.timeline_id, "draft_content.json")

    @property
    def root_file(self):
        return os.path.join(self.path, "draft_content.json")

    @property
    def state_file(self):
        """jyctl 自己维护的明文内容副本（剪映会加密它自己的文件）。"""
        return os.path.join(self.path, ".jyctl_state.json")

    @property
    def meta_state_file(self):
        return os.path.join(self.path, ".jyctl_meta.json")

    # ------------------------------------------------------------ 读写

    def load(self):
        # 剪映保存真实内容后会加密 draft_content.json / draft_meta_info.json，
        # 但它留下的 .bak 仍是明文。读取按以下优先级回退，保证多轮编辑可用。
        real_tl = self._resolve_timeline()
        tl_dir = os.path.join(self.path, "Timelines", real_tl or "")
        content_candidates = [
            self.state_file,                                  # jyctl 明文状态
            os.path.join(tl_dir, "draft_content.json"),        # 剪映真源（未保存时明文）
            os.path.join(tl_dir, "draft_content.json.bak"),    # 剪映保存前的明文副本
            self.root_file,
            self.root_file + ".bak",
        ]
        self.content = None
        for p in content_candidates:
            obj = _read_json(p)
            if obj is not None and ("tracks" in obj or "materials" in obj):
                self.content = obj
                self.source = os.path.relpath(p, self.path)
                break
        if self.content is None:
            raise DraftEncrypted(
                f"草稿「{self.name}」的内容与备份均已加密，无法读取。"
                f"本接口只能编辑明文工程或存在明文备份的工程。")

        meta_candidates = [
            os.path.join(self.path, "draft_meta_info.json"),
            self.meta_state_file,
        ]
        bdir = os.path.join(self.path, ".jyctl_backup")
        if os.path.isdir(bdir):
            for stamp in sorted(os.listdir(bdir), reverse=True):
                meta_candidates.append(os.path.join(bdir, stamp, "draft_meta_info.json"))
        self.meta = None
        for p in meta_candidates:
            obj = _read_json(p)
            if obj is not None and "draft_id" in obj:
                self.meta = obj
                break
        if self.meta is None:
            raise DraftEncrypted(f"草稿「{self.name}」的元信息不可读且无明文副本。")

        self.timeline_id = (real_tl or self.content.get("id"))
        self.content["id"] = self.timeline_id
        self.content.setdefault("new_version", APP_VERSION_TARGET)
        self.content.setdefault("tracks", [])
        self.content.setdefault("materials", {})
        return self

    def backup(self):
        stamp = time.strftime("%Y%m%d_%H%M%S")
        dst = os.path.join(self.path, ".jyctl_backup", stamp)
        os.makedirs(dst, exist_ok=True)
        files = ["draft_content.json", "draft_meta_info.json", "timeline_layout.json",
                 ".jyctl_state.json", ".jyctl_meta.json"]
        for fn in files:
            p = os.path.join(self.path, fn)
            if os.path.isfile(p):
                shutil.copy2(p, os.path.join(dst, fn))
        for rel in [os.path.join("Timelines", "project.json"),
                    os.path.join("Timelines", self.timeline_id, "draft_content.json")]:
            p = os.path.join(self.path, rel)
            if os.path.isfile(p):
                sub = os.path.join(dst, os.path.dirname(rel))
                os.makedirs(sub, exist_ok=True)
                shutil.copy2(p, os.path.join(dst, rel))
        return dst

    def save(self, backup=True):
        if self.content is None:
            raise RuntimeError("尚未 load()")
        if backup:
            self.backup()
        _touch_duration(self.content)
        self.content["id"] = self.timeline_id
        data = json.dumps(self.content, ensure_ascii=False, separators=(",", ":"))

        tdir = os.path.join(self.path, "Timelines", self.timeline_id)
        os.makedirs(tdir, exist_ok=True)
        open(os.path.join(tdir, "draft_content.json"), "w", encoding="utf-8").write(data)
        open(self.root_file, "w", encoding="utf-8").write(data)

        # 时间线索引
        pj = os.path.join(self.path, "Timelines", "project.json")
        idx = {"config": {"color_space": -1, "hdr_vivid": False,
                          "mixed_track_mode_on": False,
                          "render_index_track_mode_on": True, "use_float_render": False},
               "create_time": 0, "id": "", "main_timeline_id": self.timeline_id,
               "timelines": [{"create_time": 0, "id": self.timeline_id,
                              "is_marked_delete": False, "name": "时间线01",
                              "update_time": 0}],
               "update_time": 0, "version": 0}
        if os.path.isfile(pj):
            try:
                old = json.load(open(pj, "r", encoding="utf-8"))
                keep = [t for t in old.get("timelines", []) if t["id"] == self.timeline_id]
                if keep:
                    idx["timelines"] = keep
                idx["config"] = old.get("config", idx["config"])
            except Exception:
                pass
        open(pj, "w", encoding="utf-8").write(
            json.dumps(idx, ensure_ascii=False, separators=(",", ":")))

        # 布局
        name = idx["timelines"][0].get("name", "时间线01")
        layout = {"activeTimeline": self.timeline_id,
                  "dockItems": [{"dockIndex": 0, "ratio": 0.5,
                                 "timelineIds": [self.timeline_id],
                                 "timelineNames": [name]}],
                  "layoutOrientation": 1}
        open(os.path.join(self.path, "timeline_layout.json"), "w", encoding="utf-8").write(
            json.dumps(layout, ensure_ascii=False, separators=(",", ":")))

        # 元信息
        self.meta["tm_duration"] = self.content["duration"]
        self.meta["draft_timeline_materials_size_"] = len(data.encode("utf-8"))
        self.meta["tm_draft_modified"] = int(time.time() * US)
        open(os.path.join(self.path, "draft_meta_info.json"), "w", encoding="utf-8").write(
            json.dumps(self.meta, ensure_ascii=False, separators=(",", ":")))

        # jyctl 明文状态副本：剪映下次保存会加密它自己的文件，
        # 这两份副本保证后续轮次仍能读回并继续编辑。
        open(self.state_file, "w", encoding="utf-8").write(data)
        open(self.meta_state_file, "w", encoding="utf-8").write(
            json.dumps(self.meta, ensure_ascii=False, separators=(",", ":")))
        return self

    # ------------------------------------------------------------ 重载

    @property
    def deeplink(self):
        if self.meta is None:
            self.load()
        return f"vega://main/draft/open_local_project?project_id={self.meta['draft_id']}"

    def open_in_jianying(self):
        os.startfile(self.deeplink)
        return self.deeplink

    def reload(self):
        """关闭剪映再打开本草稿，让外部改动生效。"""
        close_jianying()
        return self.open_in_jianying()

    @contextmanager
    def edit(self, reopen=True, backup=True):
        """安全编辑：先关剪映 → 读盘 → 改 → 写盘 → 重开。

            with Draft("工程名").edit() as d:
                d.add_text("你好", start=0, duration=3)
        """
        close_jianying()
        self.load()
        yield self
        self.save(backup=backup)
        if reopen:
            self.open_in_jianying()

    # ------------------------------------------------------------ 高层操作

    def add_image(self, path, start=0, duration=3, **kw):
        from .segments import add_visual
        return add_visual(self.content, path, int(start * US), int(duration * US), **kw)

    def add_video(self, path, start=0, duration=None, source_start=0, **kw):
        from .segments import add_visual
        return add_visual(self.content, path, int(start * US),
                          None if duration is None else int(duration * US),
                          source_start=int(source_start * US), **kw)

    def add_audio(self, path, start=0, duration=None, source_start=0, loop=False, **kw):
        from .segments import add_audio
        return add_audio(self.content, path, int(start * US),
                         None if duration is None else int(duration * US),
                         source_start=int(source_start * US), loop=loop, **kw)

    def add_text(self, text, start=0, duration=3, **kw):
        from .segments import add_text
        return add_text(self.content, text, int(start * US), int(duration * US), **kw)

    def set_canvas(self, width=1920, height=1080, ratio="16:9", background="#000000"):
        set_canvas(self.content, width, height, ratio, background)
        return self

    def set_fps(self, fps=30.0):
        set_fps(self.content, fps)
        return self

    def clear(self):
        self.content["tracks"] = []
        for k in list(self.content.get("materials", {})):
            if isinstance(self.content["materials"][k], list):
                self.content["materials"][k] = []
        self.content["duration"] = 0
        return self

    def summary(self):
        c = self.content or {}
        tracks = c.get("tracks", [])
        return {
            "name": self.name,
            "draft_id": (self.meta or {}).get("draft_id"),
            "timeline_id": self.timeline_id,
            "read_from": self.source,
            "duration_s": round(c.get("duration", 0) / US, 3),
            "canvas": c.get("canvas_config"),
            "tracks": [{"type": t["type"], "segments": len(t["segments"])} for t in tracks],
        }