# -*- coding: utf-8 -*-
"""媒体探测：不依赖第三方库，直接解析文件头获取尺寸与时长。

支持：JPEG / PNG / BMP / GIF 尺寸；MP4 / MOV 时长与尺寸；WAV 时长。
其它格式请在调用时显式传入 width / height / duration。
"""
import os
import struct

US = 1_000_000  # 剪映内部时间单位：微秒


def _jpeg_size(f):
    f.seek(2)
    while True:
        b = f.read(1)
        if not b:
            return None
        if b != b"\xff":
            continue
        marker = f.read(1)
        while marker == b"\xff":
            marker = f.read(1)
        if not marker:
            return None
        m = marker[0]
        if m in (0xD8, 0xD9) or 0xD0 <= m <= 0xD7 or m == 0x01:
            continue
        ln = f.read(2)
        if len(ln) < 2:
            return None
        seglen = struct.unpack(">H", ln)[0]
        if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            data = f.read(5)
            if len(data) < 5:
                return None
            h, w = struct.unpack(">HH", data[1:5])
            return w, h
        f.seek(seglen - 2, os.SEEK_CUR)


def _png_size(f):
    f.seek(16)
    d = f.read(8)
    if len(d) < 8:
        return None
    return struct.unpack(">II", d)


def _bmp_size(f):
    f.seek(18)
    d = f.read(8)
    if len(d) < 8:
        return None
    w, h = struct.unpack("<ii", d)
    return abs(w), abs(h)


def _gif_size(f):
    f.seek(6)
    d = f.read(4)
    if len(d) < 4:
        return None
    return struct.unpack("<HH", d)


def image_size(path):
    """返回 (width, height)，失败返回 None。"""
    with open(path, "rb") as f:
        head = f.read(12)
        f.seek(0)
        if head[:2] == b"\xff\xd8":
            return _jpeg_size(f)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            return _png_size(f)
        if head[:2] == b"BM":
            return _bmp_size(f)
        if head[:3] == b"GIF":
            return _gif_size(f)
    return None


def _iter_boxes(f, end):
    """遍历 MP4 box，产出 (type, payload_start, payload_size)。"""
    while f.tell() < end:
        start = f.tell()
        hdr = f.read(8)
        if len(hdr) < 8:
            return
        size, typ = struct.unpack(">I4s", hdr)
        hsize = 8
        if size == 1:
            ext = f.read(8)
            if len(ext) < 8:
                return
            size = struct.unpack(">Q", ext)[0]
            hsize = 16
        elif size == 0:
            size = end - start
        if size < hsize:
            return
        yield typ, start + hsize, size - hsize
        f.seek(start + size)


def mp4_info(path):
    """返回 {'duration_us': int, 'width': int, 'height': int}，缺失项为 None。"""
    out = {"duration_us": None, "width": None, "height": None}
    total = os.path.getsize(path)
    with open(path, "rb") as f:
        def walk(end, depth=0):
            if depth > 6:
                return
            for typ, pos, size in _iter_boxes(f, end):
                if typ in (b"moov", b"trak", b"mdia"):
                    f.seek(pos)
                    walk(pos + size, depth + 1)
                elif typ == b"mvhd":
                    f.seek(pos)
                    d = f.read(size)
                    if len(d) >= 20:
                        ver = d[0]
                        if ver == 1 and len(d) >= 32:
                            ts, dur = struct.unpack(">IQ", d[20:32])
                        else:
                            ts, dur = struct.unpack(">II", d[12:20])
                        if ts:
                            out["duration_us"] = int(dur * US / ts)
                elif typ == b"tkhd":
                    f.seek(pos)
                    d = f.read(size)
                    if len(d) >= 84:
                        ver = d[0]
                        # tkhd: ver/flags(4) + 时间戳与ID + reserved(8)
                        #       + layer/alt_group(4) + volume/reserved(4) + matrix(36)
                        off = 88 if ver == 1 else 76
                        if len(d) >= off + 8:
                            w, h = struct.unpack(">II", d[off:off + 8])
                            w, h = w >> 16, h >> 16
                            if w and h and (out["width"] is None or w > out["width"]):
                                out["width"], out["height"] = w, h
                f.seek(pos + size)
        walk(total)
    return out


def wav_duration(path):
    """返回 WAV 时长（微秒），失败返回 None。"""
    with open(path, "rb") as f:
        head = f.read(12)
        if head[:4] != b"RIFF" or head[8:12] != b"WAVE":
            return None
        total = os.path.getsize(path)
        byte_rate = None
        data_size = None
        f.seek(12)
        while f.tell() < total:
            hdr = f.read(8)
            if len(hdr) < 8:
                break
            cid, csize = struct.unpack("<4sI", hdr)
            if cid == b"fmt ":
                d = f.read(csize)
                if len(d) >= 16:
                    byte_rate = struct.unpack("<I", d[8:12])[0]
            elif cid == b"data":
                data_size = csize
                break
            else:
                f.seek(csize + (csize & 1), os.SEEK_CUR)
        if byte_rate and data_size:
            return int(data_size * US / byte_rate)
    return None


def probe(path):
    """统一探测入口，返回 dict(kind, width, height, duration_us)。"""
    ext = os.path.splitext(path)[1].lower()
    info = {"kind": None, "width": None, "height": None, "duration_us": None}
    if ext in (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"):
        info["kind"] = "photo"
        wh = image_size(path)
        if wh:
            info["width"], info["height"] = wh
    elif ext in (".mp4", ".mov", ".m4v"):
        info["kind"] = "video"
        info.update({k: v for k, v in mp4_info(path).items() if v is not None})
    elif ext in (".wav",):
        info["kind"] = "audio"
        info["duration_us"] = wav_duration(path)
    elif ext in (".mp3", ".m4a", ".aac", ".flac", ".ogg"):
        info["kind"] = "audio"
    else:
        info["kind"] = "video"
    return info