# -*- coding: utf-8 -*-
"""内存水位门禁。

用户机器 16 GB 物理内存（系统可见约 12.8 GB），豆包常驻 2 GB、剪映 1 GB+。
所有重活（ASR、批量分析、官方连接器子进程）启动前必须过这里。

零第三方依赖：直接用 ctypes 读 GlobalMemoryStatusEx。
"""
import ctypes
from ctypes import wintypes


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def mem_info():
    """返回 (总量 GB, 可用 GB, 负载百分比)。"""
    stat = _MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
    gb = 1024.0 ** 3
    return (stat.ullTotalPhys / gb,
            stat.ullAvailPhys / gb,
            stat.dwMemoryLoad)


# 各档操作需要的最低可用内存（GB）
NEED = {
    "light": 0.6,      # 读写草稿 JSON、探测媒体
    "bridge": 0.8,     # 拉起官方连接器 node 子进程
    "asr": 1.6,        # 加载轻量 ASR 模型（子进程隔离）
    "heavy": 2.2,      # 批量切片 / 长素材分析
}


class MemoryGuardError(RuntimeError):
    pass


def check(level="light"):
    """水位不够就抛 MemoryGuardError，调用方应降级或如实报错。"""
    need = NEED.get(level, NEED["light"])
    total, avail, load = mem_info()
    if avail < need:
        raise MemoryGuardError(
            f"可用内存不足：当前 {avail:.2f} GB，{level} 档需要 {need:.2f} GB"
            f"（总 {total:.2f} GB，负载 {load}%）。"
            f"请先关闭占内存的程序后重试。"
        )
    return {"total_gb": round(total, 2), "avail_gb": round(avail, 2), "load_pct": load}


def snapshot():
    total, avail, load = mem_info()
    return {"total_gb": round(total, 2), "avail_gb": round(avail, 2), "load_pct": load}
