# V3 学习后端对接

启动器同源相对路径，默认 http://127.0.0.1:19845 。POST 使用 UTF-8 JSON，Content-Type 为 application/json。传 Origin 时须与本地服务的 127.0.0.1 地址和实际端口一致。game_id 取自 GET /api/games 中的 id。学习配置不支持 PSP。下方对白仅作测试，实际导入应使用来源已核实的双语原文。

## 游戏配置

| 请求 | HTTP 200 返回 |
| --- | --- |
| GET /api/study/config | {"ok":true,"config":{"游戏ID":完整配置}}，含在库预设和已保存的配置 |
| GET /api/study/config?game_id=amakano_1 | {"ok":true,"config":完整配置}，新增游戏尚未保存时返回默认值 |
| POST /api/study/config | {"ok":true,"config":合并后完整配置,"restart_study":true} |

POST 请求上限 64 KiB，只接受 game_id 和非空 config。按字段合并，数组整体替换。不认识的字段会报错。例如只改部分字段：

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

两份 .txt 必须分别声明 lang 为 ja 和 zh，可用可选字符串 scene 指定初始场景。每行一条，忽略空行及以 #、// 或分号开头的注释。单行最多 4096 字符。按以下优先级匹配：

1. 语音前缀如 vo_00123、[vo_00123]、voice=xxx、voice_id=xxx、xxx.ogg、xxx.wav。取文件名，去音频扩展名，统一全半角和大小写。任一侧重复或缺失时跳过该标识，禁止再按行号配对。
2. 无语音时匹配场景和显式行号，如 scene=school line=4 对白、school|4|对白，或 [school] 分段后写 4|对白。行号最多十位数字。
3. 同场景缺显式行号时，仅在两边场景记录数、语音及行号序列一致且无缺文或错误标记时按场景内序号配对。场景也可从同名文件的语言后缀推断，例如 story_ja.txt 和 story_zh.txt。单独 ja.txt / zh.txt 无此推断。无共同依据就跳过。等长同结构仍可能有语义错位，建议界面单列 scene_order 供核对。

两栏每栏 1–1000 字，须通过语言检查，规范化后不能相同。程序只比对输入，不验证版权、版本或语义，不翻译、不补句。

## 返回值及出错处理

上方脚本示例预检的 HTTP 200 返回：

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

## 通用本地启动配置

`POST /api/add_game` 和 `POST /api/update_game` 均接受下列字段。更新时省略字段会保留原值。两个写接口返回的 `game` 和 `GET /api/games` 的每一项均包含这两个字段。旧条目按默认值返回，读取列表不会重写游戏库。

| 字段 | 新增时默认值 | 作用 |
|---|---|---|
| `use_locale_emulator` | `false` | 仅接受 JSON 布尔值。true 让普通本地启动经过 Locale Emulator。Steam 和 PPSSPP 保存该值但忽略它。 |
| `native_bilingual` | `null` | true 表示游戏或已装补丁支持中日切换，false 表示确认不支持。null 清除人工标记，按内置资料判断，未知游戏仍为 null。 |

传字符串、数字或给 `use_locale_emulator` 传 null 均返回 HTTP 400 和 `{"ok":false,"message":"…"}`，不保存修改。只读字段 `has_native_bilingual` 为最终判定，只有它严格等于 false 且启动类型不是 PPSSPP 时，`needs_external_study_tool` 才为 true。转区开关与语言能力彼此独立。

新增游戏示例（`POST /api/add_game`）

```json
{
  "title": "示例游戏",
  "launch_type": "exe",
  "launch_target": "E:/Games/Example/Game.exe",
  "save_dir": "E:/Games/Example/save",
  "launch_args": ["-window"],
  "use_locale_emulator": true,
  "native_bilingual": false
}
```

使用返回的 `game.id` 调用 `POST /api/launch`，例如 `{"id":"custom_…","scaling":"lite","auto_backup":true}`。若要关闭转区并清除双语标记，向 `POST /api/update_game` 发送 `{"id":"custom_…","use_locale_emulator":false,"native_bilingual":null}`。

- 省略 variant 或传 `default` 时适用。exe 与 folder_auto 先解析实际 EXE，再通过 `E:\Galgame\Tools\LocaleEmulator\LEProc.exe -run "<完整 EXE 路径>"` 启动，launch_args 使用字符串数组。程序缺失时列表显示未就绪，启动返回 HTTP 200、`ok:false`、含 LEProc.exe 路径的 message 和 `game:null`，不回退直启。
- [LEProc 的 -run 规则](https://github.com/xupefei/Locale-Emulator/blob/master/LEProc/Program.cs)要求 EXE 旁存在独立配置。仅在实际转区启动时，若缺少 `Game.exe.le.config`，启动器以独占新建方式写入日区配置（ja-JP）。无法创建则返回失败。已有配置保持不变，其地区与非空 Parameter 优先。关闭转区不删除配置。
- `ok:true` 代表已提交启动请求。Magpie 跟踪实际 EXE 所在目录。计时和自动备份等待对应游戏窗口与进程退出，忽略启动前已有窗口的进程。60 秒未匹配到窗口则释放运行锁并跳过计时和备份。普通转区使用原游戏 ID 和已配置的 save_dir，沿用原备份条件。
- 通用转区不提供原文资源，不改变 `japanese_launch.ready` 或启用 MeguLit 联动。`variant:"ja"` 仍专用于已配置的独立日文副本，选择联动时由 MeguLit 管理转区，未联动时由启动器调用 LE。

## 甜蜜女友双启动

- `GET /api/games` 每个游戏增加 `japanese_launch`。禁用时返回 `{"ready":false,"reason":"…"}`。可用时附带 `exe` 文件名、独立 `save_dir`、`study_preset`。ready 表示静态条件满足，启动前还会核对清单、程序摘要、存档位置以及日区配置。
- `POST /api/launch` 示例 `{"id":"amakano_ss","variant":"ja","scaling":"lite","auto_backup":true}`。省略 variant 或传 `default` 保留原启动流程。仅 `ja` 使用独立日文副本，不继承中文参数。未知版本、缺件、重复启动均返回 `{"ok":false,"message":"…","game":null}`，不回退中文。成功表示启动请求已提交，`game.launched_variant` 和 `game.resolved_target` 说明实际入口。原条目的 workdir、launch_target、save_dir 保持不变。
- `scaling` 仍可用 lite、simple、quality。Magpie 仅跟踪独立目录。计时与自动备份等待日文 EXE 的窗口及进程退出，普通 LE 启动在 60 秒内没发现窗口则跳过，联动时等待已校验 PID 的进程句柄。两版共用运行锁，日文快照单独保存在 `backups/saves/<id>_ja`，中文存档恢复接口不读取它。
- 如用户选择剪贴板预设，向 `POST /api/study/config` 传 `{"game_id":"amakano_ss","config":{"mode":"pairs","jp_key":"J","zh_key":"C","source":"clipboard","clipboard_lang":"ja"}}`，再重启学习助手。此 config 即 study_preset。共用同一游戏学习配置，启动不会自动改写。自定义 processes 须包含日文 exe。J/C 为预设字段，pairs 模式下用 Alt+F6 切换已确认的本地对照，不向游戏发送语言键。需自行配置文本源输出到剪贴板，切回中文可改回 OCR 或 zh。

### 本地准备与移除

在 Launcher 目录执行 `python original_jp.py amakano_1_plus amakano_ss amakano_ss_plus`，仅对尚未准备的 ID 执行。工具将筛选的资源复制到 `E:\Galgame\Tools\OriginalJP\<id>`，不复制存档、汉化更新、翻译代理 DLL 或破解程序。仅检查 KIF 公开头。副本采用本地 save 目录和 [LE 独立配置](https://github.com/xupefei/Locale-Emulator/blob/master/LEProc/Program.cs)，由 LEProc.exe -run 调用。拒绝覆盖已有副本。要停用时关闭游戏后将副本连同 save 整体归档到别处。1 PE 缺原文脚本，2 缺独立 cs2.exe，不能以 BootMenu 或汉化程序替代。

## MeguLit 快捷启动与联动

| 接口 | 约定 |
|---|---|
| `GET /api/tools` | `{"ok":true,"megulit":{"available":true},"locale_emulator":{"available":true}}`。按固定文件路径实时检测，不执行程序。 |
| `GET /api/games` | 每项新增 `has_native_bilingual`（true / false / null 未核实）、`needs_external_study_tool` 和 `megulit_available`。仅已确认没有内置或补丁切换的非 PSP 游戏标记为需要外部工具。 |
| `POST /api/add_game`、`POST /api/update_game` | 用 `native_bilingual` 标记已确认的官方或补丁能力，详见通用本地启动配置。学习配置中的 mode 不改变此能力。 |
| `POST /api/tools/megulit` | 只接受 `{}`，固定调用 `E:\Galgame\Tools\MeguLit\MeguLit.exe`，以所在目录为 cwd。返回 `{"ok":true,"message":"…"}`。已运行时复用，缺失或启动失败时 ok 为 false。传路径或参数返回 HTTP 400。 |
| `POST /api/launch` | `{"id":"amakano_ss","variant":"ja","with_megulit":true,"scaling":"quality","auto_backup":true}`。沿用现有字段。学习入口只接受日文版且 `needs_external_study_tool=true`。成功时 `game` 新增 `game_pid`、`megulit_game_id`，可用来核实绑定目标。 |
| `GET /api/tools/megulit/status` | 已连接时返回 `{"ok":true,"reader":{"phase":"ready","ready":true,"pid":123,"bound":true,"attached":"game-…","permission":false,"overlay":"123456"}}`。未连接时 `ok=false` 并有 `message`。 |

### 给前端的状态判断

- 入口读取 `japanese_launch.ready`。2+ 日文入口在启动前返回 `ready:false`，`reason` 说明需要正版 SoftDenchi 运行库及有效授权。中文入口保持可用。夏日口袋 RB 使用独立双语注音版，保留 1.04 中文版及其存档。
- 单击学习启动后等待响应，冷启动可能需要数十秒。失败时显示 `message`，不要二次发送普通启动。服务端已识别的 SdWrap 授权窗口不计游玩、不触发超分。静态就绪不代表正版授权已通过。
- 返回成功后可每秒获取一次阅读状态，直到 `reader.pid === game.game_pid`、`reader.ready`、`reader.bound` 和 `reader.attached === game.megulit_game_id` 同时成立。此时可显示“阅读层已挂钩”。`permission` 表示存在权限提示，`overlay` 是窗口句柄字符串。挂钩状态不能证明已有正文或译文。
- 联动启动省略 `scaling` 时使用 `quality`，传 `off` 可关闭。临时配置按比例全屏缩放，禁用 DirectFlip，让桌面继续合成阅读层。用户已有同程序同窗口类配置时保留原配置。自动备份须传 `auto_backup:true`。
- 状态接口的 `reader.sequence` 是当前学习句序号，`translationState` 只有当前辅助文本非空才返回 `ready`，其余为 `idle` 或阅读器返回的 `pending`、`unverified`、`failed`。`translationSource`、`translatedChars`、`paired`、`renderMode` 分别表示来源、译文长度、已配对记录数和阅读模式。标题页开始预建索引，脚本就绪前配对数为零。`cs2Plane` 与 `dialogueArea` 表示当前配置是否启用 CS2 文本平面及对话区域。接口不返回台词内容，也不保证屏幕已完成绘制。

### 本机实现及边界

《甜蜜女友 SS》只对已核验的日文程序启用固定对话区域。CS2 可写文本平面没有逐字坐标时，保留内嵌模式，避免第三句后自动退回阅读模式。优先使用已校准的区域。只读取指定版本的本地明文汉化补丁 `UPDATE09.int`，按整场记录号和语音标识匹配 MeguLit 当前剧本。场景签名重复、控制码无法解析或原句不符时不填入中文，由阅读器沿用已有翻译设置。

MeguLit 1.4.48 的桌面宿主通过内置 Node 运行 `services/server.cjs`。启动器为自己启动的实例临时使用普通权限选项和进程级预加载，复用桌面的 Runtime 及服务分发。以一次性令牌核验回环连接后立即关闭监听端口，不对前端暴露任意脚本或路径。不会改写 MeguLit 安装源码。用户另行打开的实例没有该通道，需先关闭一次。版本升级后应重新验证内部接口。

联动按路径查库，缺失才调用 `save_game`，为该日文条目启用日区，执行 `launch_prepare`、请求阅读窗口、`launch`。不同版本的合并、重定向或替代启动器会被拒绝。桌面实例可跨游戏复用，服务正常结束时关闭空闲的自有实例。阅读语言按日文、中文排列。实际翻译依赖本机的翻译源与游戏捕获。

`python library_audit.py` 只读核对游戏清单，逐条报告图片尺寸、路径、转区、双语能力、未配置的存档及运行限制。图片解码需要 Pillow。`games.json`、存档、运行时及本机审计结果均不纳入 Git。
