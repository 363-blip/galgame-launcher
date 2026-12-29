# Summer Pockets REFLECTION BLUE 双语补丁核验记录

2026-12-30 只读核验结论为 **当前 1.04 汉化版不满足 v1 注音版的安装和回滚条件**。保留 `summer_pockets_rb` 现有入口和存档路径。本次未启动程序、执行批处理、解压到游戏目录或替换文件。

## 备份和核验范围

- 来源为 `E:\Galgame\Summer Pockets REFLECTION BLUE\`。先完整复制到 `E:\Galgame\_补丁与压缩包备份\SPRB_backup_before_bilingual_v1\`，再核验压缩包。
- 9,366 个文件共 8,800,682,675 字节，包含 `save_chs` 的 8 个文件（2,819,520 字节）。目录清单相同，逐文件 SHA-256 一致，副本与原件不共用文件标识。核验后再查原目录，全部路径与大小一致，根目录与存档的 25 个文件摘要未变。
- 同级 `SPRB_backup_before_bilingual_v1.sha256.json` 为相对路径到 SHA-256 的映射。清单自身 SHA-256 为 `6a7779c2d6c8e8f94c1b656632535af75091ae2cc83504c67f70be8ee30e927f`。
- `Summer Pockets Reflection Blue 中日双语补丁\SPRB_中日双语补丁_v1_注音版.zip` 的 SHA-256 为 `ce06f4da561efe7f0b166d2d439d084998b7655186b2bad762eb1dbef015ac84`。4 项 CRC 均通过。

## 缺失的前置条件

| 检查项 | 当前安装 | 注音补丁要求 |
|---|---|---|
| 版本 | 根目录说明更新至 1.04，附带 sprbcn100.rar 和 sprbcn104.rar | 外部 readme.txt 及包内使用说明指定夏日纯臻汉化组 2.0 最终版 |
| 程序 | SummerPocketsRB_cn.exe，另有 SiglusEngine.exe 与 SiglusEngine.exe.org | SiglusEngineGBK.exe，现有目录和压缩包内均缺失 |
| 资源 | Scene.chs、Gameexe.chs，另有 Gameexe.dat | 覆盖已有 Scene.gbk、Gameexe.gbk。当前目录没有这两份基线文件 |
| 回滚 | 当前汉化存档为 save_chs | 还原.bat 需预先存在 Scene.gbk.orig.bak 和 Gameexe.gbk.orig.bak，脚本仅复制备份，未生成备份 |

ZIP 仅含两份替换资源、使用说明.txt 和还原.bat。改扩展名无法补齐启动程序和原始资源。不能用现有卸载脚本测试回滚，该脚本含删除 save_chs 的命令。

后续应先取得合法完整的 2.0 最终版，在独立目录核实 GBK 启动器、两份原始 GBK 文件、配套资源和存档位置。保留未改动的 2.0 基线，独立备份原始 GBK 文件并校验可恢复性后再评估接入。不要用 1.04 的手动存档试验跨版本兼容性。
