"""Read-only audit of the local, untracked games.json. Output is one row per game."""
import json
from pathlib import Path
import re

from PIL import Image

import original_jp
import server
import snapshots


def artwork(root, ref):
    path = (root / ref).resolve(strict=True)
    if path.parent not in (root / "covers", root / "heroes"):
        raise ValueError("图片不在封面目录")
    with Image.open(path) as image:
        image.load()
        return list(image.size)


def audit(game, root):
    server.validate_launch_options(game)
    g = server.enrich_game(game)
    gid = game["id"]
    work = Path(game["workdir"])
    if not work.is_absolute() or not work.is_dir():
        raise ValueError("游戏路径或启动程序不存在")
    target = game["launch_target"]
    if game["launch_type"] == "steam":
        if gid != "steam_" + target or not target.isdecimal():
            raise ValueError("Steam AppID 不匹配")
        acf = (work.parents[1] / f"appmanifest_{target}.acf").read_text("utf-8-sig")
        if not re.search(r'"installdir"\s+"' + re.escape(work.name) + '"', acf, re.I):
            raise ValueError("Steam 实际目录不匹配")
    elif not Path(target).is_file() or Path(target).parent != work:
        raise ValueError("启动文件与工作目录不匹配")
    if not g["ready"] and g["ready_label"] != original_jp.SUMMER_NOTICE:
        raise ValueError(g["ready_label"])
    if game.get("use_locale_emulator") and not server.uses_locale_emulator(game):
        raise ValueError("该启动类型不支持转区")
    if game.get("save_dir"):
        snapshots.paths(game)
    if g["japanese_launch"]["ready"]:
        original_jp.check(game, full=True)
    return dict(id=gid, cover=artwork(root, game["cover"]), hero=artwork(root, game["hero"]),
                target=target, workdir=str(work), save_dir=game.get("save_dir") or None,
                blocked=None if g["ready"] else g["ready_label"],
                notice=g["japanese_launch"].get("notice"),
                locale=server.uses_locale_emulator(game), native=server.native_bilingual(game),
                japanese=g["japanese_launch"]["ready"], resolved=g.get("resolved_target"))


def report(games):
    rows, seen = [], set()
    for game in games:
        gid = game["id"]
        try:
            if gid in seen:
                raise ValueError("重复 ID")
            seen.add(gid)
            rows.append(audit(game, Path(server.BASE_DIR)))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            rows.append(dict(id=gid, error=str(exc)))
    return rows


if __name__ == "__main__":
    result = report(server.load_games())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(int(any("error" in row for row in result)))
