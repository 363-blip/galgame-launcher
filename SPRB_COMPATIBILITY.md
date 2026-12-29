# Summer Pockets REFLECTION BLUE 双语补丁核验记录

2026-12-30 已取得并核验夏日纯臻 2.0 最终版，已在独立目录搭建 v1 注音版。1.04 仍使用原入口与原存档。全程只做文件核验与模拟启动测试，未运行游戏或补丁脚本。

## 启动器入口

| 版本 | 游戏 ID | 入口与存档 |
|---|---|---|
| 1.04 汉化 | `summer_pockets_rb` | 原目录的 `SummerPocketsRB_cn.exe` 和 `save_chs` |
| Summer Pockets RB · 中日双语注音版 | `summer_pockets_rb_bilingual_v2` | `E:\Galgame\Tools\SPRB_Bilingual_v2\SiglusEngineGBK.exe` 和同目录 `savedata` |

双语版使用普通 EXE 启动，`native_bilingual=true`、`use_locale_emulator=false`。补丁将带注音的日文和中文同时显示。后端启动前核验专用路径、引擎、注音文件和回滚副本，核验失败会阻止启动。两个条目的游戏时长、存档目录与快照 ID 独立。

本机 `games.json` 由 Git 忽略。登记前游戏库已备份到 `E:\Galgame\_补丁与压缩包备份\SPRB_library_before_v2_9882baf0d424.json`，原有 19 条记录保持一致。在 Launcher 目录可用 `python sprb_bilingual.py verify` 核验关键文件，入口丢失时可运行 `python sprb_bilingual.py register` 重新登记。仅在目标不存在且保留相同来源与清单时使用 `python sprb_bilingual.py build` 重建，已有目录不会被覆盖。

## 2.0 基线与独立目录

- 2.0 完整包在 `E:\Galgame\夏日纯臻汉化组V2.0最终版汉化补丁\夏日纯臻汉化组V2.0最终版汉化补丁`。362 个文件全部复制并核对，其中两份原始 GBK 改用 .orig.bak 文件名。ZIP 只读取两份注音资源，未安装还原脚本。
- GBK 引擎为 32 位 PE，16 项直接导入的 DLL 均在本机可找到。程序中有 `Scene.gbk`、`Gameexe.gbk` 和 `savedata` 文件名。独立存档目录已建空，首次运行时应核实实际落盘位置。补丁自带说明建议出现字体提示时选择 QingYuanSP 或 KaiGenSP。
- 2.0 附带的日文引擎引用 `Scene.pck`，现有来源中没有该文件。仅登记使用独立 `Scene.gbk` 的双语入口，不提供日文引擎入口。
- 与 1.00、1.04 RAR 文件清单对照，排除旧汉化的 433 张图片、7 份中文数据表及 spfont.otf。未带入旧引擎、DLL、.chs 或存档。通过 NTFS 硬链接共享 8,891 个原版资源共 8,190,823,705 字节。新目录共 9,257 个文件，独立文件共 941,301,858 字节。搭建后再次核对原目录全部文件摘要，均与备份一致。
- **硬链接共享内容。** 后续不得直接覆盖或原地编辑双语版中共享的音频、图片、影片及资源表。如需改动，应先在独立目录中用新的文件副本替换对应链接，再编辑副本。不要向任一目录直接解压未知更新包。

## 回滚

回到 1.04 只需选择原条目。若需恢复纯臻 2.0 单语资源，先退出游戏并另存独立目录的 savedata 与当前两份注音文件，仅在独立目录内将 `Scene.gbk.orig.bak` 和 `Gameexe.gbk.orig.bak` 复制为对应的 `Scene.gbk` 和 `Gameexe.gbk`，保留备份。此时注音入口会拒绝版本不符的文件。重新放回两份注音文件并运行 verify 后可再次使用。不要将两个版本的存档互相覆盖。

| 文件 | 2.0 原始 SHA-256 | v1 注音 SHA-256 |
|---|---|---|
| Scene.gbk | `ecd0c207034bce42fe52b50a9be4c4105816e0d4617e8e0040985c5556ca2316` | `cd47bb6466392c45f640dcab35db2a66ebb57bc29702481f362106e2c5913c4c` |
| Gameexe.gbk | `ae6e379a62b863f0f0651c3988f10f971788e979fe05d2a4dd5df304530a2619` | `aeb9058227c407a513ec6570ffa9be870e4b96c48cff8e77438b95941fc84743` |

## 备份和核验范围

- 来源为 `E:\Galgame\Summer Pockets REFLECTION BLUE\`。先完整复制到 `E:\Galgame\_补丁与压缩包备份\SPRB_backup_before_bilingual_v1\`，再核验压缩包。
- 9,366 个文件共 8,800,682,675 字节，包含 `save_chs` 的 8 个文件（2,819,520 字节）。目录清单相同，逐文件 SHA-256 一致，副本与原件不共用文件标识。核验后再查原目录，全部路径与大小一致，根目录与存档的 25 个文件摘要未变。
- 同级 `SPRB_backup_before_bilingual_v1.sha256.json` 为相对路径到 SHA-256 的映射。清单自身 SHA-256 为 `6a7779c2d6c8e8f94c1b656632535af75091ae2cc83504c67f70be8ee30e927f`。
- `Summer Pockets Reflection Blue 中日双语补丁\SPRB_中日双语补丁_v1_注音版.zip` 的 SHA-256 为 `ce06f4da561efe7f0b166d2d439d084998b7655186b2bad762eb1dbef015ac84`。4 项 CRC 均通过。

## 早期核验记录：1.04 不能直接套用注音补丁

| 检查项 | 当前安装 | 注音补丁要求 |
|---|---|---|
| 版本 | 根目录说明更新至 1.04，附带 sprbcn100.rar 和 sprbcn104.rar | 外部 readme.txt 及包内使用说明指定夏日纯臻汉化组 2.0 最终版 |
| 程序 | SummerPocketsRB_cn.exe，另有 SiglusEngine.exe 与 SiglusEngine.exe.org | SiglusEngineGBK.exe，现有目录和压缩包内均缺失 |
| 资源 | Scene.chs、Gameexe.chs，另有 Gameexe.dat | 覆盖已有 Scene.gbk、Gameexe.gbk。当前目录没有这两份基线文件 |
| 回滚 | 当前汉化存档为 save_chs | 还原.bat 需预先存在 Scene.gbk.orig.bak 和 Gameexe.gbk.orig.bak，脚本仅复制备份，未生成备份 |

ZIP 仅含两份替换资源、使用说明.txt 和还原.bat。改扩展名无法补齐启动程序和原始资源。不能用现有卸载脚本测试回滚，该脚本含删除 save_chs 的命令。

以上差异由单独安装的 2.0 包解决。原始 1.04 继续保持现状。
