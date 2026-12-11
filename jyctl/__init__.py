# -*- coding: utf-8 -*-
"""jyctl —— 剪映本地草稿编辑接口

不经过任何官方 AI 服务，直接读写剪映工程文件，无积分消耗、无次数限制。
实测环境：剪映专业版 11.9.1.14912 / Windows。
"""
from .draft import (Draft, DraftNotFound, DraftEncrypted, list_drafts,
                    draft_root, close_jianying, jianying_pids, US)
from .segments import set_canvas, set_fps

__version__ = "1.1.0"

__all__ = [
    "Draft", "DraftNotFound", "DraftEncrypted", "list_drafts", "draft_root",
    "close_jianying", "jianying_pids", "set_canvas", "set_fps", "US",
    "__version__",
]