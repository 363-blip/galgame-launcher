# V4.0 后端接口与前端接入指南

默认同源地址为 `http://127.0.0.1:19845`，下文均使用相对路径。POST 使用 UTF-8 JSON 和 `Content-Type: application/json`。有 Origin 时必须严格匹配实际的 127.0.0.1 地址和端口。先检查 HTTP 状态和响应类型，再检查 JSON 的 `ok`。

## 前端接入顺序

| 界面动作 | 请求 | 成功后 |
| --- | --- | --- |
| 初始化 | `GET /api/games`、`GET /api/tools/config` | 空库显示引导，工具按四个键分别显示可用性 |
| 设置工具 | `POST /api/pick_file`、`POST /api/tools/config` | 使用返回的完整工具状态刷新设置页 |
| 同步或批量添加 | `GET /api/scan_megulit`、`POST /api/import_games` | 显示 added、bound、skipped，再读游戏列表 |
| 编辑关联 | `POST /api/update_game` | 区分启动器 id 与 megulit_game_id，解除绑定传 null |
| 启动与阅读 | `POST /api/launch`、`GET /api/tools/megulit/status` | 以 game_pid 核对阅读层。退出后重新获取 seconds、backup_status |
| 存档、学习 | `POST /api/saves`、`POST /api/study`、`/api/study/config`、`POST /api/study/import` | 见下方逐项说明 |

错误通常为 `{"ok":false,"message":"错误说明"}`。启动、工具快捷入口和阅读层未连接等业务失败也可能返回 HTTP 200。参数无效通常为 400，部分未知游戏为 404，403、415 可能是 HTML。不要自动重试启动或写入。冷启动与全盘扫描可能耗时超过一分钟，按钮应防止重复提交，不要用短超时判定游戏已退出。

## 工具配置

`GET /api/tools/config` 与 `POST /api/tools/config` 均返回 `{ok:true,tools}`。tools 固定有 `magpie`、`megulit`、`locale_emulator`、`ppsspp` 四个键。每项如下。

```json
{"configured":"../Tools/Magpie/Magpie.exe","path":"D:/Games/Tools/Magpie/Magpie.exe","available":true,"source":"configured"}
```

- `configured` 是保存的相对或绝对程序路径，自动模式为 null。`path` 是本次解析的绝对位置，不可用时也可能有候选路径。source 为 `configured` 或 `auto`。
- POST 外层只接受 tools，内部提交要修改的非空子集。值为本地目录、正确名称的 EXE 或 null。相对路径以项目目录为基准。整批校验后原子替换 `launcher-tools.json`。不可识别的键、文件名错误或目标不存在返回 400。切换正在运行的 MeguLit 路径前请退出旧实例。
- 自动探测的程序名为 `Magpie.exe`、`MeguLit.exe`、`LEProc.exe`、`PPSSPPWindows64.exe` 或 `PPSSPPWindows.exe`。文件存在不能保证版本、配套 DLL 和阅读权限可用。

```json
{"tools":{"megulit":"../Tools/MeguLit","ppsspp":"D:/Emulators/PPSSPP","magpie":null}}
```

`GET /api/tools` 是简版健康检查，返回 `{ok:true,magpie:{available},megulit:{available},locale_emulator:{available},ppsspp:{available}}`，其中 LE 额外检查两个 DLL。 `POST /api/tools/megulit` 只接受 `{}`，返回 `{ok,message}`，仅打开或复用桌面程序。联动直接调用 launch，无需先打开工具。

## MeguLit 预览与批量导入

### GET /api/scan_megulit

| 查询参数 | 含义 |
| --- | --- |
| `source` | `auto` 默认优先 MeguLit，缺失、不可读或空库时回退目录及 Steam。 `megulit` 强制该来源，失败返回 400。 `native` 只扫目录及 Steam |
| `dir` | 可选，URL 编码的现有绝对目录。仅影响原生目录扫描，默认项目父目录 |
| `rescan` | 字符串 `true` 或 `false`，默认 false。true 额外调用 MeguLit 自带的离线扫描器，使用其已配置的文件夹及 Steam 范围。auto 模式扫盘失败时优先保留可读的现有库 |

HTTP 200 示例中的路径和键仅用于展示，客户端必须原样使用真实返回的 key。

```json
{
  "ok": true,
  "source": "megulit",
  "warning": "",
  "candidates": [{
    "key": "opaque-key",
    "title": "Example",
    "workdir": "D:/Games/Example",
    "executable": "D:/Games/Example/game.exe",
    "engine": "KiriKiri",
    "platform": "PC 独立",
    "launch_type": "exe",
    "launch_target": "D:/Games/Example/game.exe",
    "source": "megulit",
    "megulit_game_id": "game-example",
    "available": true,
    "already_added": false,
    "game_id": null,
    "conflict": false
  }]
}
```

顶层 source 为最终使用的 `megulit` 或 `native`，warning 为空或降级原因。候选 source 为 `megulit`、`megulit_scan`、`directory`、`steam`。engine 未知时为空串。executable 仅 MeguLit 来源提供，原生目录候选还可能有 series、iso。Steam 的 launch_target 为数字字符串 AppID，PSP 为镜像路径。available 描述本地目标是否存在，模拟器或阅读环境还需另查。

读取 MeguLit 的 `data/megulit.sqlite` 时使用只读连接，排除已移除和隐藏记录。离线扫描结果不会提交给 MeguLit。仅扫到但尚未登记的候选没有可绑定的 ID，megulit_game_id 为 null，可在 MeguLit 建库后再次同步。匹配依次考虑绑定、Steam AppID、程序和目录，不按标题合并。already_added 表示存在匹配，game_id 仅唯一匹配时有值。应禁选 conflict 或不可用项。已收录但未绑定的唯一匹配允许勾选补绑。

### POST /api/import_games

提交与预览一致的 source、dir、rescan，POST 的 rescan 为布尔值。选择方式二选一，`keys` 为非空字符串数组，`all:true` 为一次导入本次扫描全部可用候选。确认范围时建议使用预览实际返回的 source。仅提交选中项时优先用 keys。

```json
{"source":"megulit","rescan":false,"keys":["opaque-key"]}
```

```json
{"ok":true,"source":"megulit","warning":"","added":["custom_example"],"bound":[],"skipped":[{"key":"stale-key","reason":"unavailable"}]}
```

服务端重新扫描，不接受客户端传入的任意候选对象。去重后在库锁内复核，整批最多保存一次。added、bound 返回启动器 ID。跳过原因包括 `unavailable`、`conflict`、`existing_or_busy`。只有空绑定会被补齐，已绑定、运行中的条目和其他元数据保持原样。新条目只在发现专用的 save 子目录时自动填入存档位置。重复同步不会重复建库。旧接口 `GET /api/scan_new?dir=...` 仍返回 `{ok,candidates,elapsed_ms,root}`，仅扫描目录，未提供批量接口所需的 key。

## 游戏库与绑定

`GET /api/games` 返回 `{ok:true,games:[]}`。缺少 games.json 会创建空库，已有文件不会因列举条目被改写。 `POST /api/add_game` 必填 title，可附 cover_url。 `POST /api/update_game` 必填 id，按字段合并。两者成功均返回 `{ok:true,game}`，可能带 message。 `POST /api/delete_game` 接收 `{"id":"custom_example"}`，只移除启动器记录。

| 字段 | 写入规则 |
| --- | --- |
| `launch_type`、`launch_target` | exe 默认，folder_auto 可指定优先程序，steam 需数字 AppID 字符串，ppsspp 支持 ISO/CSO 或旧式模拟器路径加 launch_args[0] 镜像 |
| `workdir`、`save_dir`、`launch_args` | 本地目录、专用存档目录、字符串数组。自动备份以 can_backup 判断 |
| `megulit_game_id` | 非空 ID 字符串，最长 160 字符，可含字母、数字、下划线、点、冒号、连字符。null 清空。解除后再次请求联动仍会尝试自动匹配 |
| `native_bilingual` | true 已支持，false 需要外部辅助，null 使用兼容资料，未知仍为 null |
| `use_locale_emulator` | 布尔值，默认 false。只影响普通 exe 或 folder_auto 启动。联动由 MeguLit 控制转区 |
| `steam_exe` | 可选，Steam 安装目录内的游戏 EXE，相对安装目录或完整路径。联动无现成条目时优先用于核对程序 |
| `psp_resolution`、`psp_id` | 分辨率为整数 0–10，0 沿用模拟器配置，缺省以 4 倍为起点并保留更高的原设置。可选游戏编号最长 32 个字母、数字、下划线或连字符 |
| 其他资料 | title、subtitle、studio、series、platform、cover、status、favorite、notes。更新还接受 hero、routes |

游戏运行时禁止删除或更改启动目标、类型、绑定、工作及存档目录。返回的只读字段包括 `ready`、`ready_label`、`resolved_target`、`workdir_exists`、`save_exists`、`can_backup`、`running`、`japanese_launch`、`has_native_bilingual`、`needs_external_study_tool`、`megulit_available` 和可选 `study_hint`。普通入口就绪与 MeguLit 绑定有效性分别判断。只有明确不支持原生双语且非 PSP 时才提示 needs_external_study_tool，用户仍可主动请求联动。

## POST /api/launch

```json
{"id":"custom_example","variant":"default","with_megulit":true,"scaling":"quality","auto_backup":true,"minimize_launcher":true}
```

- id 为启动器 ID。variant 默认 `default`。with_megulit 默认 false，minimize_launcher 默认 true。联动时 auto_backup 默认 true、scaling 默认 `quality`，普通启动默认关闭两项。scaling 可选 `quality`、`lite`、`simple`，传 null 可关闭。布尔字段不能传字符串。
- `default` 联动支持 exe、folder_auto、steam，排除 PPSSPP。已关联时使用 MeguLit 原条目和已保存的学习语言，过期 ID 或多候选冲突时阻止启动。无绑定且无匹配时会尝试登记可验证的程序，Steam 需由 MeguLit 确认归属。普通联动成功后将 ID 保存在启动器。不要再另发 Steam、LE 或 EXE 启动请求。
- `ja` 只适用于已配置的独立副本。检查 `japanese_launch.ready`，失败展示 reason。成功时此对象还含 exe、notice、save_dir、study_preset。可在本机有合规资源时执行 `python original_jp.py --help` 查看受支持的副本。联动按经过校验的副本程序匹配，不会用普通版的绑定替换该副本。保留资源、版本和正版授权检查，不自动改用其他版本。
- 返回 `{ok,message,game}`，业务失败时 game 为 null。成功返回的 game 含 launched_variant。联动还包括本次真实的 resolved_target、game_pid、megulit_game_id。不要将这些运行时值回填覆盖原启动配置。相同 ID 运行中或冷却期内不能重复启动。
- 超分异步等待目标窗口。联动按 PID 和真实映像核对，进程退出后更新 seconds，在可备份且已启用时更新 backup_status。play_count 和 last_played 在成功启动时更新。普通 Steam URI 启动不承诺时长或退出备份。日文独立副本使用独立存档和快照命名空间。

### GET /api/tools/megulit/status

连接成功返回 `{ok:true,reader}`。未连接返回 `{ok:false,message}`。仅在启动器托管的 MeguLit 会话中可读。不要将工具可用、进程已启动和译文已呈现合并成同一个状态。

| reader 字段 | 含义 |
| --- | --- |
| phase、ready、pid、bound、attached | 服务阶段、阅读层就绪、游戏 PID、绑定状态、MeguLit 条目 ID。pid 为 0 时未绑定游戏 |
| sequence、translationState、translationSource、translatedChars | 当前句序号、翻译状态、来源、译文长度。可按 PID 和序号检测换句，script 表示脚本来源 |
| paired、renderMode、cs2Plane、dialogueArea | 当前兼容索引条数、idle / embed / read、CS2 绘制面、对话区域标志。普通游戏 paired 为 0 属正常情况 |
| permission、overlay | hook 权限标志、阅读层窗口句柄字符串。状态不能证明画面无重影 |

## 其他接口

| 方法与路径 | 请求与响应 |
| --- | --- |
| GET /api/ping | 返回 `{ok,app:"GalgameLauncher"}` |
| POST /api/heartbeat、POST /api/shutdown | 传 `{}`，返回 `{ok}`。关闭提示不会立即终止运行中的跟踪 |
| POST /api/study | 传 `{}`，启动独立助手，返回 `{ok,message}` |
| POST /api/saves | id、action 为 list / save / restore。恢复还需 version，返回 `{ok,versions}`。运行中只允许 list |
| POST /api/pick_file | mode 为 dir / file_exe / file_iso / file_image，可选 initial_dir、game_id。返回 `{ok,path}`，取消时 ok 为 false 且 cancelled 为 true。图片会复制到封面目录 |
| POST /api/open_dir | 传 path，文件路径取其父目录。返回 `{ok,message}` |
| POST /api/vndb_search | 传 query，返回 `{ok,results}`，条目有 vndb_id、title、alttitle、released、studio、image_url |
| POST /api/download_cover | 传 url、可选 game_id，返回 `{ok,path}` |

## 学习助手与对照库

以下 game_id 指启动器 ID。学习配置不支持 PSP。示例对白用于测试，导入前请核实来源。

## 游戏配置

| 请求 | HTTP 200 返回 |
| --- | --- |
| GET /api/study/config | {"ok":true,"config":{"游戏ID":完整配置}}，含在库预设和已保存的配置 |
| GET /api/study/config?game_id=amakano_1 | {"ok":true,"config":完整配置}，新增游戏尚未保存时返回默认值 |
| POST /api/study/config | {"ok":true,"config":合并后完整配置,"restart_study":true} |

POST 请求上限 64 KiB，只接受 game_id 和非空 config。按字段合并，数组整体替换。不认识的字段会报错。下例只修改四个配置项。

~~~json
{"game_id":"amakano_1","config":{"mode":"pairs","source":"clipboard","clipboard_lang":"zh","debounce_ms":250}}
~~~

| config 字段 | 约束及含义 |
| --- | --- |
| mode | off 停用、native 提示游戏原生语言键、pairs 在助手内用本地对照。助手不代按游戏键 |
| jp_key、zh_key | null 或 A–Z、0–9、F1–F24，可加 CTRL、ALT、SHIFT，如 CTRL+J。最多 24 字符，修饰键不可重复，两键不可相同 |
| source | 默认 ocr，显式选择 clipboard 启用剪贴板输入 |
| clipboard_lang | ja 日文（默认）或 zh 中文，按取字工具实际输出选择 |
| debounce_ms | 100–3000 的整数，默认 250。连续更新只取稳定后的最后一条 |
| processes | 最多 16 个 .exe 文件名，不能含路径。启用剪贴板时至少一个，按游戏工作目录拼成完整路径匹配，冲突路径不接入 |

前端应以单游戏 GET 的返回值填表，保存后重新读 GET /api/games 刷新 study_hint，提示重启学习助手。运行中检测到配置变化会停用旧监听。落盘为 study-config.json，格式见 [study-config.schema.json](study-config.schema.json)，无需前端直接改文件。

使用 Textractor 或 LunaTranslator 时，先在取字工具中开启复制原文到剪贴板。助手不注入游戏。监听只对已配置的目标前台进程生效，首次和切窗时忽略已有内容，防抖后复核窗口、进程和序号，过滤噪声及连续重复。系统剪贴板不保证写入方身份，游戏在前台时其他应用写入的文本也可能被接收。输入进入已有双语匹配与查词管道。中文缺少日文对照时不会生成日文。短句、歧义项需人工确认。Alt+F6 在助手内切换已匹配的同句。

## POST /api/study/import

请求体上限 64 MiB，含 JSON 转义开销。只接受 game_id、files 和可选布尔 preview（默认 false）。先传 true 预检，确认后原样重发并改为 false。只发送文件名和无损解码后的字符串，允许 BOM，不发送路径或 Base64。每文件最多 250000 条，对照表计入表头。一次选以下一种输入。

### 一份双语表

~~~json
{"game_id":"amakano_1","preview":true,"files":[{"name":"story.tsv","content":"ja\tzh\n今日は図書館へ行く\t今天去图书馆"}]}
~~~

- .tsv / .csv 无表头时严格两列，日文在前。带表头时按 ja（或 jp）、zh 定位，可调换列序。
- .json 的 content 仍为字符串。解码后可为二元数组列表、含 ja（或 jp）和 zh 的对象列表，或以 pairs 字段包裹列表。
- 有表头或对象时可加 voice_id、voice、id 或 scene 与 line，按此顺序取第一个可用标识。同一批内重复标识整组跳过。

### 两份单语脚本

~~~json
{
  "game_id":"amakano_1",
  "preview":true,
  "files":[
    {"name":"story.ja.txt","lang":"ja","content":"vo_007.ogg 今日は図書館へ行く\nschool|4|明日も行くよ"},
    {"name":"story.zh.txt","lang":"zh","content":"school|4|明天也去\nvoice=vo_007 今天去图书馆"}
  ]
}
~~~

两份 .txt 必须分别声明 lang 为 ja 和 zh，可用可选字符串 scene 指定初始场景。每行一条，忽略空行及以 #、// 或分号开头的注释。单行最多 4096 字符。匹配按下表顺序进行。

1. 语音前缀如 vo_00123、[vo_00123]、voice=xxx、voice_id=xxx、xxx.ogg、xxx.wav。取文件名，去音频扩展名，统一全半角和大小写。任一侧重复或缺失时跳过该标识，禁止再按行号配对。
2. 无语音时匹配场景和显式行号，如 scene=school line=4 对白、school|4|对白，或 [school] 分段后写 4|对白。行号最多十位数字。
3. 同场景缺显式行号时，仅在两边场景记录数、语音及行号序列一致且无缺文或错误标记时按场景内序号配对。场景也可从同名文件的语言后缀推断，例如 story_ja.txt 和 story_zh.txt。单独 ja.txt / zh.txt 无此推断。无共同依据就跳过。等长同结构仍可能有语义错位，建议界面单列 scene_order 供核对。

两栏每栏 1–1000 字，须通过语言检查，规范化后不能相同。程序只比对输入，不验证版权、版本或语义，不翻译、不补句。

## 返回值及出错处理

预检上方脚本时，HTTP 200 响应包含匹配明细。

~~~json
{"ok":true,"report":{"preview":true,"ja_total":2,"zh_total":2,"matched":2,"coverage":1.0,"by_method":{"voice":1,"scene_line":1},"unmatched_ja":0,"unmatched_zh":0,"conflicts":0,"reasons":{},"issues":[],"inserted":0,"duplicates":0,"ambiguous_insertions":0}}
~~~

- matched 是通过校验的记录数，coverage 为 matched / max(ja_total, zh_total)，保留至多六位小数。unmatched_ja、unmatched_zh 分别为各自总数减 matched。by_method 统计 direct、voice、scene_line、scene_order，缺键按 0 处理。
- conflicts 按冲突标识计数，缺句另看 reasons。issues 最多 30 项，格式为 {"reason":"missing_zh","ja_row":3,"zh_row":null}，从 1 起算，重复组仅示例首条。reasons 按问题计数，不等于未匹配行数。
- 原因包括 duplicate_id、duplicate_voice、duplicate_scene_line、duplicate_scene_order、duplicate_tag、bad_line、bad_anchor、no_anchor、misaligned_scene、missing_ja、missing_zh、missing_ja_text、missing_zh_text、invalid_language_or_text。
- 预检不查库、不写库，写入统计均为 0。正式导入将有效行在同一 SQLite 事务中写入 study-pairs.sqlite3，按游戏隔离。inserted 为新增，duplicates 为已存在的相同对照，ambiguous_insertions 为存在其他译法的新增记录数，属于 inserted 的子集。即使匹配 0 条也可能返回 ok=true，前端须展示报告。

| HTTP | 处理 |
| --- | --- |
| 400 | 请求、游戏、配置或文件结构有误，显示 message。结构错误整批取消 |
| 409 | 对照库损坏或不可写，本批未提交 |
| 413 | 请求为空或超过上限 |
| 403 / 415 | Origin 或 Content-Type 不符，可能返回 HTML，先看状态再解码 |

业务错误格式为 {"ok":false,"message":"错误说明"}。前端不要自动重试写入请求。测试入口为 python -B -m unittest discover -q。
