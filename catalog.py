"""Read-only discovery and idempotent, selective import into the launcher."""
from contextlib import closing, contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import uuid

import launcher_tools
import platforms


def canonical(raw):
    return os.path.normcase(os.path.normpath(str(raw))) if raw else ""


def entry(title, exe, profile, game_id=None):
    if not isinstance(exe, str) or not Path(exe).is_absolute() or Path(exe).suffix.lower() != ".exe":
        return None
    appid = str(profile.get("appid") or "")
    steam = profile.get("source") == "steam" and re.fullmatch(r"[1-9][0-9]{0,9}", appid)
    folder = profile.get("dir")
    if not isinstance(folder, str) or not Path(folder).is_absolute() or not Path(exe).is_relative_to(folder):
        folder = str(Path(exe).parent)
    return dict(title=title or Path(exe).stem, workdir=folder, executable=exe,
                engine=str(profile.get("engine") or ""), megulit_game_id=game_id,
                launch_type="steam" if steam else "exe", launch_target=appid if steam else exe,
                platform="Steam" if steam else "PC 独立", source="megulit" if game_id else "megulit_scan")


@contextmanager
def readonly_store(database):
    """Never create SQLite journals or shared-memory files in MeguLit's directory."""
    wal = database.with_name(database.name + "-wal")
    journal = database.with_name(database.name + "-journal")

    def stamp(path):
        try:
            st = path.stat()
            return st.st_ino, st.st_size, st.st_mtime_ns
        except FileNotFoundError:
            return None

    def snapshot():
        if journal.exists():
            raise sqlite3.OperationalError("MeguLit 正在写入")
        return stamp(database), stamp(wal)

    before = snapshot()
    with ExitStack() as stack:
        url = database.as_uri() + "?mode=ro&immutable=1"
        # Immutable SQLite ignores WAL frames. For a live writer, read only a
        # stable private copy of the DB and WAL so SQLite can rebuild its own shm.
        if before[1] and before[1][1]:
            tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            copy = tmp / database.name
            shutil.copyfile(database, copy)
            shutil.copyfile(wal, tmp / wal.name)
            if snapshot() != before:
                raise sqlite3.OperationalError("MeguLit 数据正在更新")
            url = copy.as_uri() + "?mode=ro"
        db = stack.enter_context(closing(sqlite3.connect(url, uri=True, timeout=1)))
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        yield db
        if snapshot() != before:
            raise sqlite3.OperationalError("MeguLit 数据正在更新")


def read_megulit(tool, rescan=False):
    database = tool.parent / "data/megulit.sqlite"
    if not tool.is_file() or not database.is_file():
        raise FileNotFoundError("未找到 MeguLit 或尚未初始化游戏库")
    rows, excluded = [], set()
    with readonly_store(database) as db:
        for mid, title, exe, raw, removed, hidden in db.execute(
                "SELECT id,title,executable,original,removed_at,hidden_at FROM games ORDER BY id"):
            if removed is not None or hidden is not None:
                excluded.add(canonical(exe))
                continue
            try:
                profile = json.loads(raw or "{}").get("library") or {}
                row = entry(title, exe, profile, str(mid))
            except (TypeError, AttributeError, ValueError):
                continue
            if row:
                rows.append(row)
    if rescan:
        node = tool.parent / "runtime/node.exe"
        env = dict(os.environ, MEGULIT_ROOT=str(tool.parent))
        for key in ("NODE_OPTIONS", "GALGAME_SESSION"):
            env.pop(key, None)
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([node, Path(__file__).with_name("megulit_scan.cjs")],
                                    cwd=tmp, env=env, capture_output=True, timeout=120,
                                    creationflags=subprocess.CREATE_NO_WINDOW, check=True)
        profiles = json.loads(result.stdout)
        if not isinstance(profiles, list) or not all(isinstance(p, dict) for p in profiles):
            raise ValueError("MeguLit 扫描格式错误")
        for profile in profiles:
            row = entry(profile.get("title"), profile.get("exe"), profile)
            if row and canonical(row["executable"]) not in excluded and not matches(rows, row):
                rows.append(row)
    return rows


def matches(games, candidate):
    """Match one identity tier at a time. Never merge based on a translated title."""
    mid = candidate.get("megulit_game_id")
    if mid:
        bound = [g for g in games if g.get("megulit_game_id") == mid]
        if bound:
            return bound
    kind = candidate.get("launch_type", "exe")
    target = candidate.get("launch_target")
    if kind == "steam":
        apps = [g for g in games if g.get("launch_type") == "steam" and str(g.get("launch_target")) == str(target)]
        if apps:
            return apps
    if kind == "ppsspp":
        return [g for g in games if g.get("launch_type") == kind and
                canonical(str(platforms.psp_paths(g)[1])) == canonical(target)]
    exe = candidate.get("executable") or (target if kind != "steam" else None)
    if exe:
        exact = [g for g in games if canonical(g.get("executable") or g.get("launch_target")) == canonical(exe)]
        if exact:
            return exact
    # Never infer a binding from a stale directory or a different named EXE.
    folder = canonical(launcher_tools.launch_directory(candidate))
    return [g for g in games if folder and canonical(launcher_tools.launch_directory(g)) == folder
            and not (exe and g.get("launch_target") and kind != "steam" and g.get("launch_type") != "steam")
            and g.get("launch_type") != "ppsspp"
            and not (kind == g.get("launch_type") == "steam")]


def discover(games, tool, native, source="auto", directory=None, rescan=False):
    if source not in ("auto", "megulit", "native") or type(rescan) is not bool:
        raise ValueError("无效的扫描来源或 rescan 参数")
    if directory is not None and (not isinstance(directory, str) or not Path(directory).is_absolute()
                                  or not Path(directory).is_dir()):
        raise ValueError("dir 需要存在的绝对目录")
    warning = ""
    rows = []
    if source != "native":
        unavailable = (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError)
        try:
            rows = read_megulit(tool, rescan)
        except unavailable as exc:
            if source == "megulit":
                raise ValueError("MeguLit 游戏库不可用或扫描失败") from exc
            if rescan:
                try:
                    rows = read_megulit(tool)
                except unavailable:
                    pass
            warning = ("扫盘失败，已读取 MeguLit 现有库" if rows else
                       "MeguLit 不可用，已改用目录及 Steam 扫描")
    used = "megulit"
    if source == "native" or (source == "auto" and not rows):
        used = "native"
        warning = warning or ("MeguLit 库为空，已改用目录及 Steam 扫描" if source == "auto" else "")
        rows = list(platforms.steam_items())
        rows.extend(dict(item, source="directory") for item in native(directory)[0])
    candidates = {}
    steam_dirs = {canonical(g["workdir"]) for g in rows if g["source"] == "steam"}
    for row in rows:
        mid = row.get("megulit_game_id")
        target = canonical(row["launch_target"])
        identity = mid or row["launch_type"] + "|" + target
        key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        known = matches(games, row)
        existing = known[0] if len(known) == 1 else {}
        conflict = len(known) > 1 or bool(mid and existing.get("megulit_game_id") not in (None, "", mid))
        # When several MeguLit editions share a folder, a reverse directory match
        # must not bind whichever ID happened to be returned first.
        if mid and existing and not existing.get("megulit_game_id"):
            reverse = matches(rows, existing)
            conflict = len(reverse) != 1 or reverse[0]["megulit_game_id"] != mid
        if row["source"] == "directory" and canonical(row["workdir"]) in steam_dirs:
            continue
        available = (Path(row["executable"]).is_file() if row.get("executable") else
                     Path(row["workdir"]).is_dir() if row["launch_type"] == "steam" else
                     Path(row["launch_target"]).is_file())
        candidates[key] = dict(row, key=key, available=available, already_added=bool(known),
                               game_id=existing.get("id"), conflict=conflict, megulit_game_id=mid,
                               engine=row.get("engine", ""))
    return dict(source=used, warning=warning, candidates=list(candidates.values()))


def import_selected(games, candidates, keys, take_all, active):
    if type(take_all) is not bool or (take_all and keys is not None) or (not take_all and (
            not isinstance(keys, list) or not keys or not all(isinstance(k, str) for k in keys))):
        raise ValueError("请提供非空 keys 数组或 all:true")
    index = {item["key"]: item for item in candidates}
    report = dict(added=[], bound=[], skipped=[])
    for key in index if take_all else dict.fromkeys(keys):
        item = index.get(key)
        if not item or not item["available"] or item["conflict"]:
            report["skipped"].append(dict(key=key, reason="conflict" if item and item["conflict"] else "unavailable"))
            continue
        hits = matches(games, item)
        mid = item["megulit_game_id"]
        if mid and not item["already_added"]:
            # Distinct IDs in the same scan can legitimately share a directory.
            hits = [g for g in hits if g.get("megulit_game_id") in (None, "", mid)]
        if hits:
            if (len(hits) == 1 and mid and item["game_id"] == hits[0]["id"]
                    and not hits[0].get("megulit_game_id") and hits[0]["id"] not in active):
                hits[0]["megulit_game_id"] = mid
                report["bound"].append(hits[0]["id"])
            else:
                report["skipped"].append(dict(key=key, reason="existing_or_busy"))
            continue
        game = {k: item[k] for k in ("title", "launch_type", "launch_target", "workdir", "platform")}
        if mid:
            game["megulit_game_id"] = mid
        save = Path(game["workdir"]) / "save"
        game.update(id="custom_" + uuid.uuid4().hex, series=item.get("series", "独立游戏"),
                    studio="未知开发商", status="未玩", notes="", favorite=False, cover="", hero="",
                    play_count=0, last_played="", launch_args=[], subtitle="",
                    save_dir=str(save) if save.is_dir() and save.resolve().parent == save.parent.resolve() else "")
        games.append(game)
        report["added"].append(game["id"])
    return report
