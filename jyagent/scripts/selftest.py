# -*- coding: utf-8 -*-
"""本地自检：握手 + tools/list + 调用 jy_status。不启动剪映，不改任何工程。

用法: python scripts/selftest.py
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.normpath(os.path.join(HERE, "..", "server.py"))


def rpc(proc, method, params, rid):
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": rid,
                                 "method": method, "params": params},
                                ensure_ascii=False) + "\n")
    proc.stdin.flush()


def read_result(proc):
    while True:
        line = proc.stdout.readline()
        if not line:
            raise RuntimeError("服务端关闭了 stdout")
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "id" in msg:
            return msg


def main():
    proc = subprocess.Popen([sys.executable, SERVER],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        rpc(proc, "initialize", {"protocolVersion": "2024-11-05",
                                 "capabilities": {},
                                 "clientInfo": {"name": "selftest", "version": "1"}}, 1)
        r = read_result(proc)
        if "error" in r:
            print("initialize 失败:", r["error"])
            return 1
        print("握手 OK:", json.dumps(r["result"]["serverInfo"], ensure_ascii=False))

        proc.stdin.write(json.dumps({"jsonrpc": "2.0",
                                     "method": "notifications/initialized",
                                     "params": {}}) + "\n")
        proc.stdin.flush()

        rpc(proc, "tools/list", {}, 2)
        r = read_result(proc)
        tools = r["result"]["tools"]
        print(f"\n工具总数: {len(tools)}")
        for t in tools:
            req = t["inputSchema"].get("required", [])
            print(f"  - {t['name']:<28} 必填: {', '.join(req) or '(无)'}")

        rpc(proc, "tools/call", {"name": "jy_status", "arguments": {}}, 3)
        r = read_result(proc)
        print("\n=== jy_status ===")
        for block in r["result"]["content"]:
            print(block["text"])
        return 0
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        err = proc.stderr.read()
        if err.strip():
            print("\n--- server stderr ---")
            print(err[-3000:])
        proc.wait(timeout=10)


if __name__ == "__main__":
    sys.exit(main())
