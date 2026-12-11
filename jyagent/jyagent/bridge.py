# -*- coding: utf-8 -*-
"""官方连接器（@capcut/jianying-mcp）子进程桥接。

设计目标只有一个：**不占后台**。

- 懒启动：第一次真的要用官方能力时才拉起 node 子进程（约 150 MB）。
- 空闲自杀：默认 90 秒没人用就杀掉子进程，内存立刻还回去。
- 禁用 WMI 探测：官方连接器在 Windows 上每次启动都会枚举全部 Win32_Process，
  在 400+ 进程的机器上足以把 WmiPrvSE 压到十几个核、整机 WMI 超时。
  设 JIANYING_MCP_WMI_PROBE=0 关掉它（对非豆包宿主本来就无意义）。
- 串行调用：官方连接器不是并发安全的，所有请求排队。
- 内存门禁：可用内存不足时不拉起。
"""
import json
import os
import subprocess
import threading
import time

from . import guard
from .mcp_core import ToolError

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR_SERVER = os.path.normpath(os.path.join(
    HERE, "..", "vendor", "node_modules", "@capcut", "jianying-mcp", "runtime", "server.mjs"))

PROTOCOL_VERSION = "2024-11-05"


class BridgeError(ToolError):
    pass


class OfficialBridge:
    def __init__(self, server_path=VENDOR_SERVER, idle_seconds=90, node=None):
        self.server_path = server_path
        self.idle_seconds = idle_seconds
        self.node = node or self._find_node()
        self._proc = None
        self._rl_thread = None
        self._pending = {}
        self._next_id = 1
        self._lock = threading.Lock()       # 串行化 tools/call
        self._io_lock = threading.Lock()    # 保护 stdin 写与 pending 表
        self._last_use = 0.0
        self._initialized = False
        self._tools_cache = None
        self._reaper = None
        self._stop = threading.Event()

    # ------------------------------------------------------------ 环境
    @staticmethod
    def _find_node():
        for cand in ("node", "node.exe"):
            try:
                r = subprocess.run([cand, "--version"], capture_output=True, timeout=10)
                if r.returncode == 0:
                    return cand
            except Exception:
                continue
        return None

    def available(self):
        return bool(self.node) and os.path.exists(self.server_path)

    def status(self):
        running = self._proc is not None and self._proc.poll() is None
        return {
            "available": self.available(),
            "node": self.node,
            "server_path": self.server_path,
            "server_exists": os.path.exists(self.server_path),
            "running": running,
            "pid": self._proc.pid if running else None,
            "idle_seconds": self.idle_seconds,
            "tools_cached": len(self._tools_cache) if self._tools_cache else 0,
        }

    # ------------------------------------------------------------ 生命周期
    def _spawn(self):
        if not self.available():
            raise BridgeError(
                "官方连接器不可用："
                f"node={'有' if self.node else '无'}，"
                f"server.mjs={'有' if os.path.exists(self.server_path) else '无'}。"
                "请先在 jyagent/vendor 下执行 npm install @capcut/jianying-mcp"
            )
        guard.check("bridge")

        env = dict(os.environ)
        env["JIANYING_MCP_WMI_PROBE"] = "0"   # 关键：不做 WMI 进程枚举

        self._proc = subprocess.Popen(
            [self.node, self.server_path, "--standalone"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=env, bufsize=1, universal_newlines=True, encoding="utf-8",
        )
        self._initialized = False
        self._tools_cache = None
        self._stop.clear()
        self._rl_thread = threading.Thread(target=self._reader, daemon=True)
        self._rl_thread.start()
        threading.Thread(target=self._stderr_drain, daemon=True).start()
        self._start_reaper()

    def _reader(self):
        proc = self._proc
        try:
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                rid = msg.get("id")
                with self._io_lock:
                    slot = self._pending.pop(rid, None)
                if slot:
                    slot["msg"] = msg
                    slot["event"].set()
        except Exception:
            pass

    def _stderr_drain(self):
        proc = self._proc
        try:
            for _ in proc.stderr:
                pass
        except Exception:
            pass

    def _start_reaper(self):
        if self._reaper and self._reaper.is_alive():
            return

        def loop():
            while not self._stop.wait(5.0):
                if self._proc is None or self._proc.poll() is not None:
                    return
                idle = time.time() - self._last_use
                if idle > self.idle_seconds:
                    self.kill("空闲超时，释放内存")
                    return

        self._reaper = threading.Thread(target=loop, daemon=True)
        self._reaper.start()

    def kill(self, reason=""):
        proc = self._proc
        self._stop.set()
        self._proc = None
        self._initialized = False
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
            except Exception:
                pass
        with self._io_lock:
            for slot in self._pending.values():
                slot["msg"] = {"error": {"message": f"连接器已关闭：{reason}"}}
                slot["event"].set()
            self._pending.clear()

    # ------------------------------------------------------------ RPC
    def _send(self, method, params, timeout=120):
        if self._proc is None or self._proc.poll() is not None:
            self._spawn()
        with self._io_lock:
            rid = self._next_id
            self._next_id += 1
            slot = {"event": threading.Event(), "msg": None}
            self._pending[rid] = slot
            payload = json.dumps({"jsonrpc": "2.0", "id": rid,
                                  "method": method, "params": params},
                                 ensure_ascii=False)
            try:
                self._proc.stdin.write(payload + "\n")
                self._proc.stdin.flush()
            except Exception as e:
                self._pending.pop(rid, None)
                raise BridgeError(f"写入官方连接器失败：{e}")
        self._last_use = time.time()
        if not slot["event"].wait(timeout):
            with self._io_lock:
                self._pending.pop(rid, None)
            raise BridgeError(f"官方连接器超时（{timeout}s）：{method}")
        msg = slot["msg"]
        if "error" in msg:
            raise BridgeError(f"官方连接器报错：{json.dumps(msg['error'], ensure_ascii=False)}")
        return msg.get("result", {})

    def _notify(self, method, params):
        if self._proc is None:
            return
        try:
            self._proc.stdin.write(json.dumps(
                {"jsonrpc": "2.0", "method": method, "params": params},
                ensure_ascii=False) + "\n")
            self._proc.stdin.flush()
        except Exception:
            pass

    def _ensure_init(self):
        if self._initialized:
            return
        self._send("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"roots": {"listChanged": False}, "sampling": {}},
            "clientInfo": {"name": "jyagent", "version": "1.0.0"},
        }, timeout=60)
        self._notify("notifications/initialized", {})
        self._initialized = True

    # ------------------------------------------------------------ 对外
    def tools(self, refresh=False):
        if self._tools_cache is not None and not refresh:
            return self._tools_cache
        with self._lock:
            self._ensure_init()
            res = self._send("tools/list", {}, timeout=90)
            self._tools_cache = res.get("tools", [])
            return self._tools_cache

    def call(self, name, arguments, timeout=600):
        """调用官方工具。官方长任务（提交/导出）可能几分钟，所以默认 600s。"""
        with self._lock:
            self._ensure_init()
            self._last_use = time.time()
            res = self._send("tools/call", {"name": name, "arguments": arguments},
                             timeout=timeout)
            self._last_use = time.time()
            return res
