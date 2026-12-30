# Galgame 启动器 · V4.1

Windows 本地游戏库，支持本地程序、Steam 和 PPSSPP。启动器用 Python 管理游戏信息、游玩记录和存档快照，在本机浏览器中显示界面。需要阅读辅助、转区或超分时，可以接入自己安装的工具。

V4.1 已集成工具体检与官方直链、MeguLit 批量扫盘/生词成长统计、单游戏超分覆盖、安全 NTFS 硬链接去重，以及启动器关闭时防止孤儿 MeguLit 残留和 `launch_target` / `workdir` 自动同步修复（150/150 单元测试通过）。接口详情见 [STUDY_API.md](STUDY_API.md)。

> **说明**：本项目为纯 AI Coding 实践开源项目，个人精力与额度有限，后续可能难以持续更新。欢迎提 Issue 报 Bug、Fork 或 PR 一起完善。

## 界面预览

![启动器首页（樱夜星梦主题与游戏书架）](docs/preview_home.jpg)

![偏好设置（主题 / 樱花特效 / Magpie 超分 / 四大工具一键体检）](docs/preview_settings.jpg)

## 快速开始

1. 安装 [Windows 版 Python](https://www.python.org/downloads/windows/) 3.11 或更高版本，保留 Tcl/Tk。推荐使用 Edge 或 Chrome。
2. 将项目解压到可写目录。可以将项目文件夹与 `Tools` 文件夹并排放在同一游戏根目录下。
3. 在项目目录双击 `launch.pyw`，或在 PowerShell 中执行下列命令。

```powershell
python .\launch.pyw
```

服务仅监听本机，默认地址为 `http://127.0.0.1:19845/`。首次启动时自动创建内容为 `[]` 的 `games.json`，无需示例库。已有库读取失败时先保留文件并检查 JSON，可从 `backups/library/` 找回旧版本。只调试后端可执行 `python server.py`。

基础启动和扫描仅需 Python 标准库。联网搜索 VNDB 和处理封面可另装依赖。

```powershell
python -m pip install requests Pillow
```

## 可选工具

| 用途 | 官方下载 | 自动探测的相对位置 |
| --- | --- | --- |
| 全屏超分 | [Magpie Releases](https://github.com/Blinue/Magpie/releases) | `Tools/Magpie/Magpie.exe` |
| 游戏库和阅读层 | [MeguLit Releases](https://github.com/ilynthn/MeguLit/releases) | `Tools/MeguLit/MeguLit.exe` |
| 日文区域模拟 | [Locale Emulator Releases](https://github.com/xupefei/Locale-Emulator/releases) | `Tools/LocaleEmulator/LEProc.exe` |
| PSP 模拟 | [PPSSPP Releases](https://github.com/hrydgard/ppsspp/releases) | `Tools/PPSSPP/PPSSPPWindows64.exe` 或 `PPSSPPWindows.exe` |

请完整解压工具并先单独启动一次，完成工具自己的初始化。启动器也会检查项目内的 `Tools`、常用安装目录和 PATH。可用 `GET /api/tools/config` 查看探测结果，或用 `POST /api/tools/config` 指定程序或所在文件夹。传 `null` 可恢复自动探测。游戏根目录内的自定义工具路径尽量以相对路径保存。移动游戏文件后仍需核对游戏库中的工作目录、启动目标和存档位置。

用 `POST /api/tools/rescan` 提交空对象可重新体检。工具状态包含当前路径、自动探测到的候选路径、来源、状态文字和官方 Release 地址。自定义路径失效时保留原设置。

### 建库与同步

- 已在 MeguLit 建库时，先调用 `GET /api/scan_megulit` 读取可见、未移除的游戏。加 `?rescan=true` 可使用 MeguLit 自己配置的扫描范围做一次离线扫描。扫描结果不写回 MeguLit。
- 使用 `POST /api/import_games` 提交预览返回的候选键。新条目自动关联现有的 MeguLit ID，已收录条目只补空绑定。标题、封面、路径、备注和游玩记录由原库保留。同名游戏按 ID、AppID 或文件位置区分。冲突时可以手动指定 ID。
- 没有可读的 MeguLit 库时，默认扫描游戏根目录和 Steam 本机库。可指定 `source=native` 与 `dir`。目录扫描采用浅层启发式规则，导入前请确认候选程序和镜像。批量导入只登记信息，不会启动游戏。

### 启动、阅读与超分

普通本地或 Steam 游戏可通过一个 `POST /api/launch` 请求联动。用游戏库中的实际 ID 替换示例值。

```json
{
  "id": "custom_example",
  "variant": "default",
  "with_megulit": true,
  "scaling": "quality",
  "auto_backup": true
}
```

1. 先在 MeguLit 里验证游戏能启动，并启用学习模式。首次联动前退出独立运行的 MeguLit。启动器会在普通权限下启动一个带本地通信通道的桌面实例，避免接管另一个会话。
2. 有绑定时按 MeguLit 条目启动，沿用原启动路径、转区配置和已保存的学习语言。无绑定时先匹配现有条目。仅在完全未匹配且目标可验证时，联动才会请求 MeguLit 新建条目。过期绑定、版本冲突和授权问题会返回错误。
3. 收到真实游戏 PID 并核对进程映像后，启动器跟踪同一进程的窗口、时长和退出事件。联动默认请求高画质超分和退出备份。只通过 Steam URI 普通启动时只记录启动时间和次数。
4. Magpie 需要可写的便携配置 `config/config.json`，请先退出手动启动的实例。窗口捕获最长等待约 60 秒。可选 `quality`、`lite` 或 `simple`，缺少对应效果时尝试 Lanczos。启动请求成功后可在 `scaling.log` 检查实际缩放结果。PPSSPP 通过单独配置调整内部分辨率。
5. 普通本地启动若启用 Locale Emulator，会优先使用已有的同名 `.exe.le.config`，否则查找全局普通权限、无附加参数的日区配置。请用 LE 自己的管理器维护配置。

`variant: "ja"` 是已配置独立日文副本的兼容入口。兼容信息位于 `compatibility.json`。版本、资源和授权检查通过后才会启动。特定引擎的嵌入、假名和本地译文匹配依赖对应游戏版本和用户拥有的资源，其他作品的表现需要分别验证。

每款游戏的 `scaling_mode` 默认 inherit，跟随全局工具栏。可单独指定 quality、lite、simple 或 off。临时覆盖时在启动请求中传 scaling_mode，保存在游戏库里的设置不会改变。

## 可选的 NTFS 资源去重

`POST /api/tools/dedupe_hardlinks` 支持预览与执行。仅处理已登记 OriginalJP 副本中，位于同一 NTFS 卷、双方都设置 Windows 只读位、大小至少 1 MiB、SHA-256 完全相同的指定媒体资源。普通可写文件即使内容相同也会跳过。先退出游戏，再使用 `{"preview":true}` 核对范围，确认后才传 `{"preview":false}`。硬链接共享底层文件。日后更新游戏或安装补丁前先恢复为独立文件，避免原地写入同时影响两份路径。完整约束和返回值见 [接口文档](STUDY_API.md)。

## 存档与隐私

- 每款游戏请设置专用的存档子目录。程序目录、共享的 PSP SAVEDATA 根目录、包含链接或可执行程序的目录不能用于备份。单次上限为 256 MiB、5000 个文件。
- `backups/saves/` 按游戏保存最近 5 份自动快照，手动快照不轮换。独立日文副本使用单独的 `_ja` 目录。恢复前关闭游戏，恢复会先备份当前非空目录，再覆盖同名文件并保留其他文件。请保留独立的异盘备份。
- `backups/library/` 保留最近 30 个写入前的库版本。游戏库、个人工具配置、封面、横幅、备份、模拟器配置、学习库和浏览器数据均由 Git 忽略。发布源码时使用 Git 跟踪的文件，避免直接打包整个工作目录。
- VNDB 搜索、在线词典及第三方阅读工具可能联网。请按各工具的隐私设置决定是否启用。仅向本机服务提交可信的游戏路径和程序。

## 中日学习助手

`POST /api/study` 可启动独立助手。Windows OCR 需要对应的日语和简体中文语言组件。仓库中的 `Dialogue.exe` 是本项目的识别助手，可通过 `build-ocr.ps1` 从 `Dialogue.cs` 重新构建。

| 快捷键 | 功能 |
| --- | --- |
| Alt + F7 / F8 | 读取当前游戏窗口的中文 / 日文 |
| Alt + F6 | 用本地已确认的对照切换或重查上一句 |
| Alt + F9 | 收藏当前词 |

游戏自身提供的语言切换键仍由玩家操作。剪贴板输入须显式启用并配置对应进程。导入对照时先预览，再确认写入。接口、范围与错误格式见 [学习配置与对照导入](STUDY_API.md#游戏配置)。

`GET /api/study/progress` 只读统计 MeguLit 词本的累计收词、今日新增、最近七天趋势和各作品词数。单纯查词不会计入收藏。工具缺失、空库或暂时无法读取时返回零值，原数据库保持不变。

## 开发与分发

```powershell
python -B -m unittest discover -q
```

测试在 Windows 上运行。缺少本地游戏样本、词典、Node 或 MeguLit 时，相应集成用例会标记为跳过。正式发布前建议另做一次联动实测。MeguLit 的内部服务和数据结构可能随版本变化，升级后请核对扫描结果与真实进程跟踪。

感谢 Magpie、MeguLit、Locale Emulator、PPSSPP 和 VNDB 的维护者。本仓库不分发第三方工具二进制、游戏、授权文件、翻译补丁或用户存档。请从官方渠道获取依赖，遵守各自许可并使用合法获得的内容。
