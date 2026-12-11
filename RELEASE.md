# 发布 / 更新 / 回溯手册

这份手册说明：改完代码怎么发新版本、怎么回滚、误传了怎么办。

---

## 一、推什么、不推什么

| 内容 | 是否进仓库 | 原因 |
|---|---|---|
| `jyagent/*.py`、`jyagent/jyagent/*.py` | ✅ 推 | 插件本体 |
| `jyctl/*.py` | ✅ 推 | 草稿读写底层，必须一起 |
| `scripts/bootstrap.py` | ✅ 推 | 一键初始化 |
| `README.md` / `CHANGELOG.md` / `RELEASE.md` / `requirements.txt` / `LICENSE` | ✅ 推 | 文档 |
| `jyagent/scripts/*.py` | ✅ 推 | 自检测试（不碰真实工程） |
| `jyagent/models/`（229 MB） | ❌ 不推 | 超 GitHub 单文件 100 MB 上限，bootstrap 下载 |
| `jyagent/vendor/node_modules/`（3.7 MB） | ❌ 不推 | bootstrap 用 npm 装 |
| `.workbuddy/` | ❌ 不推 | 本地记忆，含本机信息 |
| `tests/assets/` 音频素材 | ❌ 不推 | 开源测试样本，无需打包 |
| 任何 `.exe` / `.onnx` / `.bak` | ❌ 不推 | 二进制或备份 |

**第一道防线**：仓库根设在独立的 `release/doubao-jianying-plugin` 目录，
被排除的东西物理上在仓库之外，`.gitignore` 只是第二道保险。

---

## 二、发布新版本清单

按顺序做，一步不能跳：

1. **功能做完，验收全绿**
   ```bash
   cd jyagent
   python scripts/selftest.py
   python scripts/test_fx.py
   python scripts/test_cuts.py
   ```
2. **更新两份版本记录**
   - 仓库里的 `CHANGELOG.md`：加一段新版本，写清改了什么、验收数据
   - 本文件：如果发布流程有变化，同步更新
3. **跑一遍干净环境检查**
   ```bash
   python scripts/bootstrap.py --check
   ```
   确认没有把本机路径写进代码或技能模板。
4. **核对待提交清单**
   ```bash
   git add -A --dry-run
   ```
   看有没有混进 `models/` / `vendor/node_modules/` / `.bak` / 图片。
5. **提交 + 推送**
   ```bash
   python scripts/sync_to_github.py . -m "v1.x 说明"
   ```
   或手工 `git commit` 后 `python scripts/sync_to_github.py .`
6. **核验远端**
   ```bash
   python scripts/sync_to_github.py . --check
   ```
   本地 HEAD 必须等于远端 main 的 SHA。
7. **打 tag**（正式版本才打）
   ```bash
   git tag -a v1.x.0 -m "v1.x.0 说明"
   python scripts/sync_to_github.py . --tags
   ```
8. **更新会话 / 过程日志**（如果是在 WorkBuddy 里做的）

---

## 三、更新推送

`sync_to_github.py` 封装了本机所有 git 坑（见文末「环境坑」），日常只用三条命令：

```bash
# 只核验，不推送
python scripts/sync_to_github.py . --check

# 提交并推送（有改动时先 git add + git commit，再跑这条）
python scripts/sync_to_github.py .

# 带 tag 一起推
python scripts/sync_to_github.py . --tags
```

脚本自己会：
- 读 Windows 凭据管理器里已存的 GitHub 令牌（**不落盘、不打印**）
- 隔离全局 git 配置（避免 `url.insteadOf` 把 github.com 改写成只读镜像）
- 顶掉系统级 `helper-selector`（否则非交互环境会永久卡住）
- 保留环境代理（内嵌令牌场景下代理是唯一出路）
- 推完核对远端 SHA

---

## 四、回溯 / 回滚

git 本身就是版本库，任何一次提交都能回去。

### 看历史

```bash
git log --oneline --decorate -20
git tag -l
```

### 回到某个版本（保留历史，推荐）

```bash
git revert <坏提交的 sha>
python scripts/sync_to_github.py .
```

这样会生成一个「撤销」提交，历史完整，别人拉取不会冲突。

### 彻底回到某个 tag（会改写历史，慎用）

```bash
git reset --hard v1.0.0
python scripts/sync_to_github.py . --force
```

⚠ 只在**只有你一个人用**的仓库上这么做。有人克隆过就别用，改用 `git revert`。

### 只恢复某个文件

```bash
git checkout v1.0.0 -- jyagent/jyagent/fx.py
python scripts/sync_to_github.py .
```

### 本地改坏了但还没提交

```bash
git status --short          # 先看改了哪些
git checkout -- <文件路径>   # 丢弃该文件改动
```

---

## 五、传错了怎么办

### 情况 A：文件误 add 但还没 push

```bash
git rm --cached <误传路径>     # 本地文件保留，只是不进仓库
git commit -m "remove accidental file"
python scripts/sync_to_github.py .
```
然后补 `.gitignore` 防止再犯。

### 情况 B：已经 push 到公开仓库

1. **立刻**执行上面的 `git rm --cached` + commit + push（从当前版本移除）
2. 但内容**曾经真的上传过**，可能已被爬虫抓取 → 需要 `git filter-repo` 清历史
3. **清历史会改写所有提交号**，先单独确认再做，并通知所有克隆过的人重新克隆

⚠ 如果误传的是令牌 / 密码：**先去 GitHub 撤销那个令牌**，再处理仓库。
撤销令牌比清 git 历史更快也更彻底。

---

## 六、环境坑（本机实测，别重复踩）

1. **`github.com` 在 Bash 沙箱里被单独屏蔽**，`api.github.com` 等一切正常。
   所以推送走 `sync_to_github.py` 里的令牌 + 代理路径，别去改 hosts / 换 SSH。
2. **GitHub 账号从 API `/user` 的 `login` 取**。本机 `git config user.name` 是
   `pengyaohui0`，真实账号是 `SheYOYO`，建仓库必须用后者。
3. **全局 `url.insteadOf` 会把 github.com 改成只读镜像**，`ls-remote` 能通但 push 必败。
   脚本用 `GIT_CONFIG_GLOBAL=<空文件>` 隔离，不要用 `-c ...insteadOf=` 空值法（无效）。
4. **系统级 `helper-selector` 会让 push 永久挂起**（非交互环境等编辑器）。
   脚本用 `GIT_CONFIG_SYSTEM=<空文件>` 顶掉。
5. **判成功只看 ref**：本地 `rev-parse HEAD` == GitHub API 返回的 `main` SHA。
   push 输出里的 `error: failed to push some refs` 可能是收尾时连接被掐，
   服务端其实已经更新了。
6. **`git ls-tree` 默认把中文文件名转义成八进制**，比对前加 `-c core.quotepath=false`。
7. **令牌长期有效，别用完删凭据管理器里的那一条**，否则下次要重新走浏览器授权。
8. **`github.com:443` 可能沙箱内外都不通**（`api.github.com` 却正常）。
   此时 `sync_to_github.py` 会自动降级到 `api_push.py`（Git Data API）。
   ⚠ 完全空的仓库用 Git Data API 建 tree 会报 409 "Git Repository is empty"，
   必须先用 Contents API PUT 一个文件产生首个 commit（脚本已内置这一步）。
9. **CRLF/LF 会让远端 blob sha 与本地对不上**。`.gitattributes` 用 `* -text`
   彻底关闭行尾转换，`core.autocrlf=false`，保证两端逐字节一致。
10. **API 建的提交与本地 git commit 的 SHA 天然不同**（树相同但元数据不同）。
    判成功不要比 SHA，要比「远端文件树 blob sha == 本地工作区文件 sha」。
    脚本已用逐字节对账，别被 `git rev-parse HEAD` 的不同误导。
