# -*- coding: utf-8 -*-
"""jyagent 命令行入口 —— 给没有 MCP 通道的宿主用。

用法：
    python cli.py <工具名> '<JSON 参数>'
    python cli.py <工具名> @参数文件.json
    python cli.py --list

豆包 agent 的 exec 工具直接调这个脚本即可，不需要 MCP 握手。
退出码：0 成功，1 工具报错，2 参数错误。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# 输出强制 UTF-8：宿主（cmd / PowerShell）默认代码页是 GBK，中文会乱码。
# 豆包 agent 读的是 stdout 字节流，UTF-8 才是它能正确解码的编码。
# 用 buffer 直写，不依赖 reconfigure（PowerShell 管道下它不生效）。
_stdout_buf = getattr(sys.stdout, "buffer", None)
_stderr_buf = getattr(sys.stderr, "buffer", None)


def _emit(text, err=False):
    buf = _stderr_buf if err else _stdout_buf
    if buf is None:
        (sys.stderr if err else sys.stdout).write(text)
        return
    buf.write(text.encode("utf-8", "replace"))
    buf.flush()

import server  # noqa: E402  复用同一份工具注册表


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        _emit(__doc__)
        return 0

    if argv[0] == "--list":
        tools = server.server.list_tools()
        for t in tools:
            _emit(f"{t['name']:<28} {t.get('description', '').splitlines()[0][:90]}\n")
        _emit(f"\n共 {len(tools)} 个工具\n")
        return 0

    name = argv[0]
    if len(argv) < 2:
        _emit(f"缺少参数。用法：python cli.py {name} '<JSON>'，"
              f"或 python cli.py {name} - 从 stdin 读 JSON\n", err=True)
        return 2

    raw = argv[1]
    if raw == "-":
        # 宿主剥掉引号时最稳的传法：JSON 走 stdin
        raw = sys.stdin.read()
    elif raw.startswith("@"):
        with open(raw[1:], "r", encoding="utf-8") as f:
            raw = f.read()

    try:
        args = json.loads(raw)
    except Exception as e:
        _emit(f"参数不是合法 JSON：{e}\n", err=True)
        return 2

    if not isinstance(args, dict):
        _emit("参数必须是 JSON 对象\n", err=True)
        return 2

    try:
        resp = server.server._handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": args},
        })
    except Exception as e:
        _emit(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"},
                         ensure_ascii=False, indent=2) + "\n")
        return 1

    if resp is None:
        _emit(json.dumps({"ok": False, "error": f"没有这个工具：{name}，用 --list 查看"},
                         ensure_ascii=False, indent=2) + "\n")
        return 2

    if "error" in resp:
        msg = resp["error"].get("message", "未知错误")
        _emit(json.dumps({"ok": False, "error": msg}, ensure_ascii=False, indent=2) + "\n")
        return 2 if "未知工具" in msg else 1

    result = resp["result"]
    blocks = result.get("content", [])
    text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    _emit(json.dumps({
        "ok": not result.get("isError"),
        "text": text,
        "content": blocks,
    }, ensure_ascii=False, indent=2) + "\n")
    return 1 if result.get("isError") else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
