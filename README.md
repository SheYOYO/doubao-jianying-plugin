# jyagent —— 豆包剪映插件（零积分版）

用**本地免费 AI** 替代豆包官方剪映插件里「要积分」的那一层。
口播去水词、智能字幕、多轨剪辑、转场/特效/滤镜/蒙版/关键帧、配乐音效、批量切片、多版本——全部零积分、零次数限制。

换设备后跑一条命令即可完成全部配置，仓库里**没有任何本机路径**。

---

## 一、它和官方插件到底差在哪

### 先说结论

| | 官方插件 | jyagent（本项目） |
|---|---|---|
| **剪辑动作收费** | 提交任务给剪映内 Agent 要积分 | 全部本地实现，**零积分** |
| **AI 决策在哪** | 剪映云端 Agent + Hub | 本机 SenseVoice ASR + 本地算法 |
| **实时性** | 实时，边说边改 | 批量离线，写盘 10~15 秒 |
| **AI 生成素材** | 文生图 / 视频生成 / 角色资产 | **没有**（云端算力，零成本做不到等价替代） |
| **工具数** | 27 | 33（本地 25 + 桥接官方免费 8） |
| **导出 / 预览** | 原生实时 | 直接复用官方那 8 个免费工具，体验相同 |

### 积分到底卡在哪（这是关键）

官方插件其实分三层：

```
MCP 工具层（27 个工具，npm 公开包 @capcut/jianying-mcp）
        ↓ 本机 native bridge
剪映内 Agent（AI 剪辑决策：去水词 / 字幕 / 包装）
        ↓
剪映 Hub（AI 生成素材：文生图 / 视频生成 / 角色资产）
```

**积分只挂在最底下那层。** 官方文档原话：「多轨、口播、字幕、包装这类剪辑不强制消耗积分；Hub 的生成类任务才可能消耗」。

豆包那条链路之所以要你积分，是因为它把「提交任务给剪映内 Agent」也算进去了——
具体卡在 `submit_task` / `create_and_submit_task` / `open_and_submit_task` / `resume_open_and_submit_task` 这四个工具上。

jyagent 的做法：**用本地算法替换掉这层收费决策，其余 22 个免费工具原样桥接。**

### 什么情况下你还是该用官方的

- 需要 **AI 生成画面素材**（文生图 / 视频生成）——这是云端算力，本地免费做不到
- 需要 **边聊边实时改同一个工程**——本地路线每次改动要重开剪映
- 已经充值了 VIP，要用那 2600+ 个 VIP 特效

---

## 二、已知缺点（如实列出）

1. **没有 AI 生成素材**。文生图、视频生成、角色资产全部不支持。
   可选：用自己的素材，或按需调官方 Hub（会消耗积分）。
2. **写盘前会强杀剪映**。正常退出会把内存里的旧工程回写，覆盖掉刚写的内容。
   所以不要在手动编辑的同时用它。写完会自动重开，约 10~15 秒。
3. **两条路线不能混用**。官方工具一操作就触发剪映自动保存并**加密草稿**，
   之后本地路线就写不进去了。推荐顺序：本地批量写 → 官方打开看 → 官方导出。
4. **花字要自备 ID**。剪映没有公开花字目录，`effect_id` / `resource_id`
   得从用过花字的工程里读出来。拿不到就只能不用。
5. **画面观感未验证**。只验证了「剪映能无错加载、时长与结构正确」。
   视觉效果好不好看，要打开工程自己扫一眼。
6. **ASR 模型 239 MB 需要下载**。不下载也能用零模型的静音检测去停顿，
   但删语气词 / 逐字字幕必须有它。
7. **内存门禁**。可用内存低于 1.6 GB 时，ASR 类工具会拒绝执行（防止把机器拖死）。
   这是刻意设计，不是 bug。

---

## 三、能力清单

### 本地路线（`jy_*`，零积分）

| 类别 | 工具 |
|---|---|
| 环境 | `jy_status` `jy_setup` |
| 草稿 | `jy_list_drafts` `jy_draft_info` `jy_apply_ops` `jy_add_text` `jy_add_media` |
| 去水词 | `jy_detect_pauses` `jy_transcribe` `jy_plan_cuts` `jy_apply_cuts` |
| 字幕 | `jy_subtitles_from_words` `jy_add_subtitles`（支持重点词高亮） |
| 切片 | `jy_plan_slices` `jy_multi_versions` |
| 效果 | `jy_list_effects` `jy_add_transition` `jy_add_mask` `jy_add_keyframes` `jy_add_effect` `jy_add_filter` `jy_add_animation` `jy_add_audio_effect` `jy_add_text_effect` `jy_add_music` |

免费效果目录：**转场 60 个**、**画面特效 635 个**、**滤镜 250 个**，另有蒙版、入场出场动画、音效、音色。
VIP 效果在目录里标 `vip: true`，没开 VIP 就别用。

### 官方路线（`jy_official_*`，桥接免费工具）

`jy_official_tools` `jy_official_call` `jy_official_list_projects` `jy_official_open_project`
`jy_official_create_project` `jy_official_state` `jy_official_preview` `jy_official_export`

---

## 四、安装（换设备只需这一步）

前提：**Windows + 已安装剪映专业版 + 已安装 Python 3.9+**。

```bash
git clone https://github.com/SheYOYO/doubao-jianying-plugin.git
cd doubao-jianying-plugin
python scripts/bootstrap.py
```

`bootstrap.py` 会自动完成：

1. 装 Python 依赖（`pyJianYingDraft`、`sherpa-onnx`）
2. 下载 ASR 模型（239 MB，可加 `--no-model` 跳过）
3. 装官方连接器到 `vendor/`（需要 Node.js，可加 `--no-npm` 跳过）
4. 探测本机 Python 与仓库路径，**自动生成豆包全局技能**（无硬编码）

**安装后重启豆包**，技能才会生效。之后直接对豆包说：

> 用 jyagent 列出我的剪映草稿

只想看看环境是否齐全：

```bash
python scripts/bootstrap.py --check
```

### 单独接 MCP 连接器（可选）

如果想在别的 MCP 宿主（Claude Desktop 等）里用，传输类型选 **STDIO**：

| 字段 | 值 |
|---|---|
| 命令 | 你的 `python.exe` 绝对路径 |
| 参数 | 仓库里的 `jyagent/server.py` 绝对路径 |

`bootstrap.py` 生成的技能走命令行，不需要 MCP 通道。

### 内存优化（可选）

仓库里已设 `JIANYING_MCP_WMI_PROBE=0`：官方连接器在 Windows 上默认枚举全部进程，
400+ 进程的机器能把 WmiPrvSE 压到十几个核。本项目关掉了这个探测。

---

## 五、目录结构

```
doubao-jianying-plugin/
├── jyagent/                 # 插件本体
│   ├── server.py            # MCP stdio 服务端
│   ├── cli.py               # 命令行入口（豆包技能走这条）
│   ├── jyagent/             # 核心模块
│   ├── scripts/             # 自检与测试
│   ├── models/              # ASR 模型（不进仓库，bootstrap 下载）
│   └── vendor/              # 官方连接器（不进仓库，bootstrap 安装）
├── jyctl/                   # 草稿读写底层（依赖，必须一起）
├── scripts/bootstrap.py     # 一键初始化
├── CHANGELOG.md             # 版本记录
├── RELEASE.md               # 更新 / 回溯手册
└── requirements.txt         # Python 依赖
```

---

## 六、测试

```bash
cd jyagent
python scripts/selftest.py    # 协议握手 + 33 工具注册
python scripts/test_fx.py     # 特效层（10 项）
python scripts/test_cuts.py   # 去水词 / 字幕 / 切片（21 项）
```

全部不碰真实工程，可放心跑。

---

## 七、致谢与许可

- 官方连接器协议参考：`@capcut/jianying-mcp`
- 效果目录来源：`pyJianYingDraft`（Apache-2.0）
- ASR 模型：SenseVoice（sherpa-onnx）
- 本项目代码：MIT License
