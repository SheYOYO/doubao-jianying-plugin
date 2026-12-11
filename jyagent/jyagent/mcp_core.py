# -*- coding: utf-8 -*-
"""极简 MCP stdio 服务端框架（零第三方依赖）。

为什么不用官方 `mcp` SDK：用户机器内存紧张，少一个 import 就少几十 MB 常驻，
且手写协议层能保证 stdout 只吐 JSON-RPC、行为完全可控。

协议：newline-delimited JSON-RPC 2.0 over stdin/stdout。
"""
import json
import sys
import threading
import traceback

PROTOCOL_VERSION = "2024-11-05"


def _log(*args):
    """日志一律走 stderr，绝不污染 stdout。"""
    try:
        sys.stderr.write("[jyagent] " + " ".join(str(a) for a in args) + "\n")
        sys.stderr.flush()
    except Exception:
        pass


class ToolError(Exception):
    """工具内部的可预期错误，会被转成 isError=true 的文本内容返回给模型。"""


class MCPServer:
    def __init__(self, name, version, instructions=""):
        self.name = name
        self.version = version
        self.instructions = instructions
        self._tools = {}          # name -> (schema_dict, handler)
        self._lock = threading.Lock()

    # ------------------------------------------------------------ 注册
    def tool(self, name, description, input_schema, handler):
        """handler(params: dict) -> str | dict | list（内容块）"""
        self._tools[name] = {
            "name": name,
            "description": description,
            "inputSchema": input_schema,
            "handler": handler,
        }

    def list_tools(self):
        return [
            {k: v for k, v in t.items() if k != "handler"}
            for t in self._tools.values()
        ]

    # ------------------------------------------------------------ 协议
    def _result(self, rid, result):
        return {"jsonrpc": "2.0", "id": rid, "result": result}

    def _error(self, rid, code, message, data=None):
        err = {"code": code, "message": message}
        if data is not None:
            err["data"] = data
        return {"jsonrpc": "2.0", "id": rid, "error": err}

    def _handle(self, msg):
        method = msg.get("method")
        rid = msg.get("id")
        params = msg.get("params") or {}

        # 通知（无 id）：直接忽略
        if rid is None:
            return None

        if method == "initialize":
            return self._result(rid, {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": self.name, "version": self.version},
                "instructions": self.instructions,
            })

        if method == "ping":
            return self._result(rid, {})

        if method == "tools/list":
            return self._result(rid, {"tools": self.list_tools()})

        if method == "tools/call":
            tname = params.get("name")
            args = params.get("arguments") or {}
            entry = self._tools.get(tname)
            if entry is None:
                return self._error(rid, -32602, f"未知工具: {tname}")
            try:
                out = entry["handler"](args)
                content = self._to_content(out)
                return self._result(rid, {"content": content, "isError": False})
            except ToolError as e:
                return self._result(rid, {
                    "content": [{"type": "text", "text": f"错误：{e}"}],
                    "isError": True,
                })
            except Exception as e:
                _log("工具异常", tname, traceback.format_exc())
                return self._result(rid, {
                    "content": [{"type": "text",
                                 "text": f"工具 {tname} 执行失败：{e}"}],
                    "isError": True,
                })

        if method in ("shutdown", "exit"):
            return self._result(rid, {})

        if method in ("resources/list", "prompts/list"):
            key = method.split("/")[0]
            return self._result(rid, {key: []})

        return self._error(rid, -32601, f"未实现的方法: {method}")

    @staticmethod
    def _to_content(out):
        if isinstance(out, str):
            return [{"type": "text", "text": out}]
        if isinstance(out, dict):
            # 已是内容块
            if "type" in out:
                return [out]
            return [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}]
        if isinstance(out, list):
            blocks = []
            for item in out:
                blocks.extend(MCPServer._to_content(item))
            return blocks
        return [{"type": "text", "text": str(out)}]

    # ------------------------------------------------------------ 主循环
    def serve(self):
        _log(f"{self.name} {self.version} 启动，工具数 {len(self._tools)}")
        stdin = sys.stdin
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                _log("收到非法 JSON:", line[:200])
                continue
            try:
                resp = self._handle(msg)
            except Exception as e:
                _log("协议层异常:", traceback.format_exc())
                resp = self._error(msg.get("id"), -32603, f"内部错误: {e}")
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
        _log("stdin 关闭，退出")


# ---------------------------------------------------------------- schema 小工具

def schema(props=None, required=None, additional=False):
    return {
        "type": "object",
        "properties": props or {},
        "required": required or [],
        "additionalProperties": additional,
    }


def prop(t, desc, default=None, enum=None):
    d = {"type": t, "description": desc}
    if enum:
        d["enum"] = enum
    if default is not None:
        d["default"] = default
    return d
