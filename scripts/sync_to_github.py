# -*- coding: utf-8 -*-
"""一键推送到 GitHub —— 本机所有 git 坑都封装在这里。

用法：
    python scripts/sync_to_github.py . --check          # 只核验
    python scripts/sync_to_github.py .                  # 推送当前分支
    python scripts/sync_to_github.py . -m "说明"        # 先 commit 再推
    python scripts/sync_to_github.py . --tags           # 连 tag 一起推
    python scripts/sync_to_github.py . --force          # 强推（慎用）

凭据从 Windows 凭据管理器读，不落盘、不打印。
"""
import argparse
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from ctypes import wintypes

OWNER = "SheYOYO"
REPO = "doubao-jianying-plugin"
BRANCH = "main"
CRED_TARGET = "git:https://github.com"


# ---------------------------------------------------------------- 凭据
class CREDENTIALW(ctypes.Structure):
    _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_byte)),
                ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]


def read_token():
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    adv.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                              wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
    adv.CredReadW.restype = wintypes.BOOL
    out = ctypes.POINTER(CREDENTIALW)()
    if not adv.CredReadW(CRED_TARGET, 1, 0, ctypes.byref(out)):
        return None
    c = out.contents
    blob = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize)
    adv.CredFree(out)
    for enc in ("utf-8", "utf-16-le", "latin-1"):
        try:
            t = blob.decode(enc).strip().strip("\x00").strip()
        except Exception:
            continue
        if len(t) > 20 and t.isascii() and t.isprintable():
            return t
    return None


# ---------------------------------------------------------------- git
def find_git():
    for base in (os.path.expanduser("~"), "C:/Program Files/Git"):
        for rel in (
            ".workbuddy/binaries/PortableGit/versions/1.2.0/cmd/git.exe",
            ".workbuddy/binaries/PortableGit/versions/1.3.0/cmd/git.exe",
            "cmd/git.exe", "bin/git.exe",
        ):
            p = os.path.join(base, rel)
            if os.path.exists(p):
                return p
    return shutil.which("git")


def make_env():
    env = dict(os.environ)
    empty = os.path.join(tempfile.mkdtemp(prefix="jygit_"), "empty.gitconfig")
    with open(empty, "w", encoding="utf-8") as f:
        f.write("# intentionally empty\n")
    env["GIT_CONFIG_GLOBAL"] = empty
    env["GIT_CONFIG_SYSTEM"] = empty
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    env["JIANYING_MCP_WMI_PROBE"] = "0"
    # 内嵌令牌场景：保留环境代理（清代理反而推不出去）
    return env


def git(args, repo, env=None, capture=True):
    G = find_git()
    if not G:
        print("找不到 git.exe")
        sys.exit(1)
    cmd = [G, "-C", repo] + args
    r = subprocess.run(cmd, env=env or make_env(),
                       capture_output=capture, text=True,
                       encoding="utf-8", errors="replace", timeout=300)
    return r


def remote_sha(token):
    url = "https://api.github.com/repos/%s/%s/git/ref/heads/%s" % (OWNER, REPO, BRANCH)
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token, "User-Agent": "jyagent-sync"})
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        d = json.loads(op.open(req, timeout=30).read())
        return d["object"]["sha"]
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def tree_files(token, sha):
    url = "https://api.github.com/repos/%s/%s/git/trees/%s?recursive=1" % (OWNER, REPO, sha)
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token, "User-Agent": "jyagent-sync"})
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    d = json.loads(op.open(req, timeout=60).read())
    return [x["path"] for x in d.get("tree", []) if x.get("type") == "blob"]


def check(repo, token):
    # 本地 HEAD 在 API 推送场景下可能与远端不同（提交元数据不同），
    # 以远端为准做逐字节对账更可靠。
    r = git(["rev-parse", "HEAD"], repo)
    local = r.stdout.strip() if r.returncode == 0 else None
    remote = remote_sha(token)
    print("本地 HEAD : " + str(local))
    print("远端 main : " + str(remote))
    if not remote:
        print("远端仓库还不存在或分支为空")
        return 1
    if local != remote:
        print("不一致 —— 需要推送")
        return 1
    print("一致 ✅")
    files = tree_files(token, remote)
    print("远端文件数: %d" % len(files))
    danger = [p for p in files if p.endswith((".onnx", ".exe", ".bak")) or
              "node_modules" in p or ".workbuddy" in p or
              p.endswith((".png", ".jpg"))]
    print("危险文件: " + (", ".join(danger) if danger else "无 ✅"))
    return 0


def main():
    ap = argparse.ArgumentParser(description="推送 jyagent 到 GitHub")
    ap.add_argument("repo", help="仓库本地路径")
    ap.add_argument("--check", action="store_true", help="只核验")
    ap.add_argument("-m", "--message", help="先 commit，指定提交信息")
    ap.add_argument("--tags", action="store_true", help="连 tag 一起推")
    ap.add_argument("--tag-name", default="v1.0.0", help="tag 名称")
    ap.add_argument("--force", action="store_true", help="强推（慎用）")
    args = ap.parse_args()

    repo = os.path.abspath(args.repo)
    env = make_env()

    print("仓库: " + repo)
    print("目标: https://github.com/%s/%s" % (OWNER, REPO))
    token = read_token()
    if not token:
        print("读不到 GitHub 凭据 —— 请先在 Git Credential Manager 里登录")
        return 1
    print("凭据: OK (%s...)" % token[:4])

    if args.check:
        return check(repo, token)

    if args.message:
        r = git(["add", "-A"], repo, env, capture=False)
        if r.returncode != 0:
            return 1
        r = git(["commit", "-m", args.message], repo, env, capture=False)
        if r.returncode != 0 and "nothing to commit" not in (r.stdout or ""):
            return 1

    push_url = "https://x-access-token:%s@github.com/%s/%s.git" % (token, OWNER, REPO)
    cmdargs = ["push", push_url, "%s:%s" % (BRANCH, BRANCH)]
    if args.force:
        cmdargs.append("--force")
    r = git(cmdargs, repo, env, capture=False)
    print("\ngit push 退出码: %d" % r.returncode)

    if r.returncode != 0:
        # 兜底：github.com:443 不通时，改用 Git Data API（只走 api.github.com）
        print("git HTTPS 通道不通，降级到 GitHub Git Data API ...", flush=True)
        api_script = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "api_push.py")
        if not os.path.exists(api_script):
            print("找不到 api_push.py，无法降级")
            return 1
        cmd = [sys.executable, api_script, repo]
        if args.tags:
            cmd += ["--tag", args.tag_name]
        r2 = subprocess.run(cmd)
        if r2.returncode != 0:
            return 1
    elif args.tags:
        r2 = git(["push", push_url, "--tags"], repo, env, capture=False)
        print("tags 退出码: %d" % r2.returncode)

    # 判成功只看远端 ref
    try:
        sha = remote_sha(token)
        print("远端 main: " + str(sha))
        return 0 if sha else 1
    except Exception as e:
        print("远端核验失败: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
