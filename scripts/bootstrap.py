# -*- coding: utf-8 -*-
"""一键初始化 —— 换设备后只需运行一次。

它会做四件事（全部可跳过、可重复运行）：
  1. 装 Python 依赖（pyJianYingDraft、sherpa-onnx）
  2. 下载本地 ASR 模型（约 239 MB，可跳过）
  3. 装官方连接器到 vendor/（npm install，可跳过）
  4. 生成豆包技能文件（自动探测本机 Python 与仓库路径，无硬编码）

用法：
    python scripts/bootstrap.py              # 全部做
    python scripts/bootstrap.py --no-model   # 跳过 239 MB 模型
    python scripts/bootstrap.py --no-npm     # 跳过官方连接器
    python scripts/bootstrap.py --check      # 只检查，不改动

设计原则：仓库里没有任何本机路径，所有路径都在运行时探测。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JYAGENT = os.path.join(ROOT, "jyagent")
PY = sys.executable


def run(cmd, **kw):
    print("  $ " + " ".join(cmd), flush=True)
    return subprocess.run(cmd, **kw)


def sep(t):
    print("\n" + "=" * 68 + "\n" + t + "\n" + "=" * 68, flush=True)


def check():
    sep("环境检查")
    print("  仓库根        : " + ROOT)
    print("  Python        : " + PY)
    print("  Python 版本   : " + sys.version.split()[0])

    jy = os.path.join(ROOT, "jyctl")
    print("  jyctl 依赖    : " + ("OK" if os.path.isdir(jy) else "缺失!"))
    print("  剪映草稿目录  : " + os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "JianyingPro", "User Data",
        "Projects", "com.lveditor.draft"))

    # ffmpeg：环境变量 > 剪映自带 > PATH
    ff = os.environ.get("JYAGENT_FFMPEG")
    if not ff:
        import glob
        base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "JianyingPro", "Apps")
        cands = sorted(glob.glob(os.path.join(base, "*", "ffmpeg.exe")), reverse=True)
        ff = cands[0] if cands else shutil.which("ffmpeg")
    print("  ffmpeg        : " + (ff or "未找到（去水词/静音检测不可用）"))

    for mod in ("pyJianYingDraft", "sherpa_onnx"):
        r = subprocess.run([PY, "-c", "import " + mod],
                           capture_output=True, timeout=60)
        print("  %-18s: %s" % (mod, "OK" if r.returncode == 0 else "未安装"))

    model = os.path.join(JYAGENT, "models", "sense-voice")
    need = ("model.int8.onnx", "tokens.txt")
    ok = all(os.path.exists(os.path.join(model, f)) for f in need)
    print("  ASR 模型      : " + ("OK" if ok else "未下载（约 239 MB）"))

    node = shutil.which("node") or shutil.which("node.exe")
    print("  Node.js       : " + (node or "未找到（官方实时通道不可用）"))
    vendor = os.path.join(JYAGENT, "vendor", "node_modules",
                          "@capcut", "jianying-mcp", "runtime", "server.mjs")
    print("  官方连接器    : " + ("OK" if os.path.exists(vendor) else "未安装"))


def step_pip():
    sep("1/4 安装 Python 依赖")
    r = run([PY, "-m", "pip", "install", "pyJianYingDraft", "sherpa-onnx",
             "--disable-pip-version-check"])
    if r.returncode != 0:
        print("  [警告] pip 安装失败，后续特效/ASR 功能不可用", flush=True)
    return r.returncode == 0


def step_model():
    sep("2/4 下载本地 ASR 模型（约 239 MB）")
    sys.path.insert(0, JYAGENT)
    os.chdir(JYAGENT)
    try:
        from jyagent import speech
        if speech.model_ready():
            print("  模型已就绪，跳过")
            return True
        print("  开始下载，进度会在 jy_setup 工具里显示")
        report = speech.setup_model()
        for k, v in report.items():
            print("  %s: %s" % (k, json.dumps(v, ensure_ascii=False)))
        return speech.model_ready()
    except Exception as e:
        print("  [警告] 模型下载失败: %s" % e, flush=True)
        return False
    finally:
        os.chdir(ROOT)


def step_npm():
    sep("3/4 安装官方连接器（可选，用于实时预览/导出）")
    node = shutil.which("node") or shutil.which("node.exe")
    if not node:
        print("  未找到 Node.js，跳过（本地剪辑能力不受影响）")
        return True
    vendor = os.path.join(JYAGENT, "vendor")
    os.makedirs(vendor, exist_ok=True)
    r = run(["npm", "install", "@capcut/jianying-mcp@0.8.96",
             "--no-audit", "--no-fund"], cwd=vendor)
    if r.returncode != 0:
        print("  [警告] npm 安装失败，官方实时通道不可用", flush=True)
    return r.returncode == 0


def skill_template(py, repo):
    """生成豆包技能文档。所有路径运行时注入，仓库里不留本机路径。"""
    cli = os.path.join(repo, "jyagent", "cli.py").replace("\\", "/")
    py = py.replace("\\", "/")

    # JSON 里的花括号全部写成带空格的形式，避开格式化冲突
    body = """---
name: jyagent
description: 用本地免费能力操作本机剪映专业版：口播去水词、智能字幕、多轨剪辑、转场/特效/滤镜/蒙版/关键帧/动画、配乐音效、批量切片与多版本、预览导出。当用户说「剪映」「剪辑」「剪视频」「去水词」「加字幕」「粗剪」「切片」「加转场」「加特效」「配乐」「导出」等，或要读写本机剪映草稿时使用。全部本地能力零积分、零次数限制。
whenToUse: 用户提到剪映、剪辑视频、去水词、加字幕、粗剪、切片、转场、特效、滤镜、蒙版、关键帧、配乐、导出，或要读写本机剪映草稿时。
user-invocable: true
allowed-tools: "Bash Read Write Edit Glob Grep"
---

# jyagent —— 本地剪映剪辑能力

官方「剪映 MCP」插件的免费替代。官方把 AI 剪辑决策交给剪映内 Agent，
提交任务要积分；jyagent 把这一层换成本地实现，剪辑能力全部零积分。

## 调用方式

通过 exec 执行命令行，不要找 MCP 工具。参数一律走 stdin（宿主会剥掉引号）：

```bash
echo '{"name":"草稿名","text":"你好"}' | "__PY__" "__CLI__" jy_add_text -
```

`cli.py <工具名> -` 表示从 stdin 读 JSON。返回 UTF-8 JSON：`{"ok": true, "text": "..."}`。
`ok: false` 时照原文告诉用户，不要编造成功。

查看全部工具：`"__PY__" "__CLI__" --list`

## 动手前必做

先调 `jy_status` 看内存水位、剪映是否运行、ASR 模型是否就绪。
可用内存低于 1.6 GB 时 ASR 工具会拒绝，改用零模型的 `jy_detect_pauses`。

## 两条路线，别混用

- 本地路线 `jy_*`：零积分，但写盘前强杀剪映、写完重开（10~15 秒）。
- 官方路线 `jy_official_*`：实时通道，多数免费；`submit_task` /
  `create_and_submit_task` / `open_and_submit_task` / `resume_open_and_submit_task`
  **消耗积分**，调用前必须问用户。

推荐顺序：本地批量写 → 官方打开看 → 官方导出。同一工程不要来回交替
（官方一操作就触发剪映自动保存并加密草稿，之后本地路线写不进去）。

## 常用流程

```bash
# 口播去水词 + 字幕
"__PY__" "__CLI__" jy_detect_pauses -        # stdin: {"path":"素材.mp4"}
"__PY__" "__CLI__" jy_transcribe -           # stdin: {"path":"素材.mp4"}
"__PY__" "__CLI__" jy_plan_cuts -            # stdin: {"path":"...","level":"balanced","words":[...],"silences":[...]}
"__PY__" "__CLI__" jy_apply_cuts -           # stdin: {"name":"草稿名","plan":{...}}
"__PY__" "__CLI__" jy_add_subtitles -        # stdin: {"name":"草稿名","lines":[...]}

# 效果：先查名称，不要猜
"__PY__" "__CLI__" jy_list_effects -         # stdin: {"kind":"transition","free_only":true}
```

`words` / `silences` 要把上一步返回的完整数组原样传进去。

## 硬性约束

1. 不要同时开多个 jyagent 进程（ASR 峰值 300~400 MB）。
2. 本地路线写盘前会强杀剪映，用户正在手动编辑时先提醒。
3. 写盘前自动备份到草稿目录的 `.jyctl_backup/`，不要删备份。
4. 花字需自备 effect_id / resource_id（剪映无公开目录），拿不到就如实说。
5. 涉及积分的官方工具必须先问用户。
6. 只验证了「剪映能无错加载、结构正确」，画面观感要请用户自己扫一眼。
"""
    return body.replace("__PY__", py).replace("__CLI__", cli)


def step_skill():
    sep("4/4 安装豆包 agent 全局技能")
    local = os.environ.get("LOCALAPPDATA", "")
    ws = os.path.join(local, "Doubao", "User Data", "Default",
                      ".doubao", "agent_mode", "workspace")
    if not os.path.isdir(ws):
        print("  未找到豆包 agent workspace，跳过")
        print("  手动安装：把 SKILL.md 放进豆包的 .user_skills/jyagent/")
        return True

    dst = os.path.join(ws, ".user_skills", "jyagent")
    os.makedirs(dst, exist_ok=True)
    target = os.path.join(dst, "SKILL.md")
    content = skill_template(PY, ROOT)

    if os.path.exists(target):
        bak = target + ".jyagent.bak"
        shutil.copy2(target, bak)
        print("  已备份原技能到: " + bak)

    with open(target, "w", encoding="utf-8", newline="") as f:
        f.write(content)
    print("  技能已安装: " + target)
    print("  用 %s 注入的 Python 路径" % PY)
    print("  ⚠ 安装后需重启豆包才会重新读取技能表")

    # 尝试写注册表（失败不影响技能文件本身，豆包会扫描目录）
    try:
        import re
        pref = os.path.join(os.path.dirname(ws), "Preferences")
        if os.path.exists(pref):
            raw = open(pref, "rb").read().decode("utf-8", "ignore")
            if '"name":"jyagent"' not in raw:
                print("  注册表未含 jyagent —— 重启豆包后它会自动扫描 .user_skills")
    except Exception as e:
        print("  [提示] 注册表检查跳过: %s" % e)
    return True


def main():
    ap = argparse.ArgumentParser(description="jyagent 一键初始化")
    ap.add_argument("--check", action="store_true", help="只检查，不改动")
    ap.add_argument("--no-model", action="store_true", help="跳过模型下载")
    ap.add_argument("--no-npm", action="store_true", help="跳过官方连接器")
    ap.add_argument("--no-skill", action="store_true", help="跳过豆包技能安装")
    args = ap.parse_args()

    check()
    if args.check:
        return 0

    ok = True
    ok &= step_pip()
    if not args.no_model:
        ok &= step_model()
    if not args.no_npm:
        ok &= step_npm()
    if not args.no_skill:
        ok &= step_skill()

    sep("完成")
    print("  验证：python \"%s\" --list" % os.path.join(JYAGENT, "cli.py"))
    print("  " + ("全部成功" if ok else "部分步骤失败，见上方警告"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
