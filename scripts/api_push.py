# -*- coding: utf-8 -*-
"""用 GitHub Git Data API 复刻一次 push（github.com:443 不通时的兜底）。

只用 api.github.com，不碰 git 的 HTTPS 通道。
令牌从凭据管理器读，不落盘、不打印。

用法：
    python scripts/api_push.py .                 # 用本地 HEAD 的文件树建提交
    python scripts/api_push.py . --verify         # 只核验远端
    python scripts/api_push.py . --tag v1.0.0     # 推送后建/更新 tag
"""
import argparse
import base64
import ctypes
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from ctypes import wintypes

OWNER = "SheYOYO"
REPO = "doubao-jianying-plugin"
BRANCH = "main"
API = "https://api.github.com"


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
    if not adv.CredReadW("git:https://github.com", 1, 0, ctypes.byref(out)):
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


TOK = read_token()
if not TOK:
    print("NO TOKEN")
    raise SystemExit(1)

HDR = {"Authorization": "Bearer " + TOK, "User-Agent": "jyagent-api-push",
       "Accept": "application/vnd.github+json"}
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(path, method="GET", body=None, expect=(200, 201)):
    """发 API 请求，手动跟随 307/308 跳转（urllib 对 POST 跳转不自动跟随）。"""
    data = None
    hdr = dict(HDR)
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdr["Content-Type"] = "application/json; charset=utf-8"
        hdr["Content-Length"] = str(len(data))
    url = API + path
    for _ in range(5):
        req = urllib.request.Request(url, data=data, headers=hdr, method=method)
        try:
            r = OPENER.open(req, timeout=90)
            raw = r.read()
            return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code in (307, 308) and e.headers.get("Location"):
                url = e.headers["Location"]
                continue
            if e.code == 409 and method == "GET":
                return None
            print("  API ERROR %s %s -> %s" % (method, path, e.code))
            print("  " + e.read().decode("utf-8", "ignore")[:400])
            raise
    raise RuntimeError("too many redirects")


def git(*args, repo="."):
    G = os.path.join(os.path.expanduser("~"),
                     ".workbuddy/binaries/PortableGit/versions/1.2.0/cmd/git.exe")
    if not os.path.exists(G):
        G = "git"
    r = subprocess.run([G, "-C", repo] + list(args), capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0 and args[0] != "ls-tree":
        raise RuntimeError("git %s failed: %s" % (args[0], r.stderr[:300]))
    return r.stdout


def local_files(repo):
    """取本地 HEAD 的文件列表与内容。必须 core.quotepath=false，否则中文名被转义。"""
    out = git("-c", "core.quotepath=false", "ls-tree", "-r", "-z", "HEAD",
              repo=repo)
    files = []
    for rec in out.split("\0"):
        if not rec.strip():
            continue
        meta, _, path = rec.partition("\t")
        parts = meta.split()
        if len(parts) < 3:
            continue
        sha = parts[2]
        blob = git("cat-file", "blob", sha, repo=repo)
        # cat-file 返回文本会丢二进制，本仓库全是文本文件，用 open 重读保证字节准确
        with open(os.path.join(repo, path), "rb") as f:
            raw = f.read()
        files.append((path, raw))
    return files


def sha_of(raw):
    import hashlib
    h = hashlib.sha1()
    h.update(("blob %d\0" % len(raw)).encode("ascii"))
    h.update(raw)
    return h.hexdigest()


def verify(repo):
    ref = api("/repos/%s/%s/git/ref/heads/%s" % (OWNER, REPO, BRANCH))
    if not ref:
        print("远端分支不存在")
        return 1
    sha = ref["object"]["sha"]
    local = git("rev-parse", "HEAD", repo=repo).strip()
    print("远端 main : " + sha)
    print("本地 HEAD : " + local)
    tree = api("/repos/%s/%s/git/trees/%s?recursive=1" % (OWNER, REPO, sha))
    paths = [x["path"] for x in tree.get("tree", []) if x.get("type") == "blob"]
    print("远端文件数: %d" % len(paths))
    danger = [p for p in paths if p.endswith((".onnx", ".exe", ".bak")) or
              "node_modules" in p or ".workbuddy" in p or
              p.endswith((".png", ".jpg"))]
    print("危险文件: " + (", ".join(danger) if danger else "无 ✅"))
    print("SHA 一致: " + ("✅" if sha == local else "❌ 不一致"))
    return 0 if sha == local else 1


def push(repo, tag=None):
    print("读取本地文件树...")
    files = local_files(repo)
    print("  共 %d 个文件" % len(files))

    # 远端现状
    ref = api("/repos/%s/%s/git/ref/heads/%s" % (OWNER, REPO, BRANCH))
    parent = ref["object"]["sha"] if ref else None
    print("远端父提交: " + str(parent))

    # 上传 blob（只传变化的）
    print("上传 blob...")
    tree_entries = []
    for i, (path, raw) in enumerate(files, 1):
        sha = sha_of(raw)
        tree_entries.append({"path": path, "mode": "100644", "type": "blob", "sha": sha})
        # 用 API 判断 blob 是否已存在：尝试 GET，不存在就 POST
        exists = False
        try:
            api("/repos/%s/%s/git/blobs/%s" % (OWNER, REPO, sha))
            exists = True
        except Exception:
            pass
        if not exists:
            api("/repos/%s/%s/git/blobs" % (OWNER, REPO), "POST", {
                "content": base64.b64encode(raw).decode("ascii"),
                "encoding": "base64",
            })
        print("  [%d/%d] %s" % (i, len(files), path))

    # 建 tree
    # ⚠ 完全空的仓库（无任何 commit）用 Git Data API 建 tree 会报 409
    #   "Git Repository is empty"，连建空 tree 都不行。
    #   必须先用 Contents API PUT 一个文件，让仓库产生首个 commit。
    if not parent:
        print("  空仓库：用 Contents API 播种初始提交...")
        seed_path = ".gitignore"
        seed_raw = open(os.path.join(repo, seed_path), "rb").read()
        r = api("/repos/%s/%s/contents/%s" % (OWNER, REPO, seed_path), "PUT", {
            "message": "chore: initialize repository",
            "content": base64.b64encode(seed_raw).decode("ascii"),
        })
        parent = r["commit"]["sha"]
        print("  初始提交: " + parent)

    payload = {"tree": tree_entries, "base_tree":
               api("/repos/%s/%s/git/commits/%s" % (OWNER, REPO, parent))["tree"]["sha"]}
    tree = api("/repos/%s/%s/git/trees" % (OWNER, REPO), "POST", payload)

    # 建 commit
    msg = git("log", "-1", "--format=%B", repo=repo).strip()
    commit_body = {"message": msg, "tree": tree["sha"]}
    if parent:
        commit_body["parents"] = [parent]
    commit = api("/repos/%s/%s/git/commits" % (OWNER, REPO), "POST", commit_body)
    csha = commit["sha"]
    print("新提交: " + csha)

    # 更新 ref
    if parent:
        api("/repos/%s/%s/git/refs/heads/%s" % (OWNER, REPO, BRANCH), "PATCH",
            {"sha": csha, "force": False})
    else:
        api("/repos/%s/%s/git/refs" % (OWNER, REPO), "POST",
            {"ref": "refs/heads/" + BRANCH, "sha": csha})

    # tag
    if tag:
        try:
            api("/repos/%s/%s/git/refs/tags/%s" % (OWNER, REPO, tag), "GET")
            api("/repos/%s/%s/git/refs/tags/%s" % (OWNER, REPO, tag), "PATCH",
                {"sha": csha, "force": True})
            print("tag %s 已更新" % tag)
        except Exception:
            api("/repos/%s/%s/git/refs" % (OWNER, REPO), "POST",
                {"ref": "refs/tags/" + tag, "sha": csha})
            print("tag %s 已创建" % tag)

    # 本地收尾：让本地 HEAD 对齐远端 sha，避免以后重复推
    print("本地收尾...")
    gitdir = os.path.join(repo, ".git")
    subprocess.run(["git", "-C", repo, "update-ref", "refs/heads/" + BRANCH, csha],
                   capture_output=True)
    subprocess.run(["git", "-C", repo, "read-tree", csha], capture_output=True)
    print("完成: https://github.com/%s/%s" % (OWNER, REPO))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--tag")
    args = ap.parse_args()
    if args.verify:
        return verify(args.repo)
    return push(args.repo, args.tag)


if __name__ == "__main__":
    sys.exit(main())
