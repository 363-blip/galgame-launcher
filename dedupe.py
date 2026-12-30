"""Content-verified deduplication of disposable, manifest-listed NTFS assets."""
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import threading
import uuid

import ntfs_assets as ntfs
import original_jp as jp

LOCK = threading.Lock()
MIN_SIZE = 1 << 20
# Never include update, scene, export, config, or unknown KIF archives.
MEDIA_PACK = re.compile(r"(?:bgm|image[0-9]*|movie|pcm_[a-z0-9]+|se(?:-[0-9]+)?)\.int", re.I)
MEDIA = {".ogg", ".flac", ".wav", ".mp3", ".mp4", ".webm", ".avi", ".wmv",
         ".mpg", ".png", ".jpg", ".jpeg", ".bmp", ".webp", ".hg3"}
MUTABLE = ("save", "config", "userdata", "profile", "cache", "backup", "log", "temp", "patch", "update")
UNSAFE = (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_SPARSE_FILE |
          stat.FILE_ATTRIBUTE_ENCRYPTED | stat.FILE_ATTRIBUTE_COMPRESSED |
          stat.FILE_ATTRIBUTE_OFFLINE | stat.FILE_ATTRIBUTE_TEMPORARY)


@dataclass
class Pair:
    gid: str
    source: Path
    copy: Path
    src_stat: os.stat_result
    dst_stat: os.stat_result
    allocated: int


def safe_relative(raw):
    """Use a positive media allowlist, even if runtime.json was edited."""
    if not isinstance(raw, str) or not raw or any(c in raw for c in ":\\\0"):
        return False
    path = Path(raw)
    if (path.anchor or path.as_posix() != raw or path.is_reserved() or
            any(p == ".." or p.endswith((" ", ".")) or p.lower().startswith(MUTABLE)
                for p in path.parts)):
        return False
    return bool(MEDIA_PACK.fullmatch(path.name) or
                (path.suffix.lower() in MEDIA and len(path.suffixes) == 1))


def plain(path):
    return (path.is_absolute() and not path.drive.startswith("\\\\")
            and all(not p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    for p in (path, *path.parents))
            and path.resolve(strict=True) == path)


def same_stat(left, right):
    return (os.path.samestat(left, right) and left.st_size == right.st_size
            and left.st_mtime_ns == right.st_mtime_ns
            and left.st_file_attributes == right.st_file_attributes)


def inspect_pair(gid, src, dst, size, handles):
    if not plain(src) or not plain(dst):
        return "reparse", None
    a, b = src.lstat(), dst.lstat()
    if (not stat.S_ISREG(a.st_mode) or not stat.S_ISREG(b.st_mode)
            or (a.st_file_attributes | b.st_file_attributes) & UNSAFE):
        return "unsafe", None
    if (src.drive.casefold() != dst.drive.casefold() or a.st_dev != b.st_dev
            or not a.st_dev or not a.st_ino or not b.st_ino):
        return "volume", None
    if a.st_size != size or b.st_size != size:
        return "size", None
    if os.path.samestat(a, b):
        return "already_linked", None
    if a.st_nlink != 1 or b.st_nlink != 1:
        return "multiple_links", None
    with ExitStack() as pair_handles:
        left, right = [pair_handles.enter_context(ntfs.locked_read(p)) for p in (src, dst)]
        if not same_stat(a, os.fstat(left.fileno())) or not same_stat(b, os.fstat(right.fileno())):
            return "changed", None
        allocated = ntfs.allocation(right)
        if not allocated or not ntfs.allocation(left):
            return "volume_or_streams", None
        header = left.read(20)
        if header.startswith(b"MZ"):
            return "unknown_format", None
        if MEDIA_PACK.fullmatch(src.name):
            if header[:4] != b"KIF\0" or header[8:] != b"__key__.dat\0":
                return "unknown_format", None
        left.seek(0)
        if hashlib.file_digest(left, "sha256").digest() != hashlib.file_digest(right, "sha256").digest():
            return "hash_mismatch", None
        pair = Pair(gid, src, dst, a, b, allocated)
        if not (a.st_file_attributes & b.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY):
            return "not_readonly", pair
        if handles is not None:
            handles.enter_context(pair_handles.pop_all())
        return "eligible", pair


def eligible_ids():
    return [gid for gid in jp.GAMES if gid != jp.PLUS and not jp.compat.GAMES[gid].get("blocked")
            and jp.target(gid).parent == jp.RUNTIMES / gid and jp.target(gid).parent.is_dir()]


def manifest(gid):
    src, dst = jp.source_dir(gid), jp.target(gid).parent
    file = dst / "runtime.json"
    if (not src.is_relative_to(jp.ROOT) or src.is_relative_to(jp.RUNTIMES)
            or not plain(src) or not plain(file) or not plain(jp.target(gid))
            or file.stat().st_size > 4 * 1024 * 1024):
        raise ValueError("副本路径异常")
    data = json.loads(file.read_text("utf-8-sig"))
    if (not isinstance(data, dict) or not isinstance(data.get("sizes"), dict)
            or data.get("exe_sha256") != jp.digest(jp.target(gid))):
        raise ValueError("副本清单或版本不匹配")
    return src, dst, data["sizes"]


def swap(pair, undo):
    src, dst = pair.source, pair.copy
    if (not plain(src) or not plain(dst) or not same_stat(pair.src_stat, src.lstat())
            or not same_stat(pair.dst_stat, dst.lstat())
            or src.stat().st_nlink != 1 or dst.stat().st_nlink != 1):
        raise ValueError("资源在核验后发生变化")
    temp = dst.parent / (".dedupe-" + uuid.uuid4().hex)
    backup = temp.with_suffix(".old")
    os.link(dst, backup)
    undo.append((pair, backup))
    os.link(src, temp)
    try:
        if (not same_stat(pair.src_stat, temp.lstat()) or not same_stat(pair.dst_stat, backup.lstat())
                or not dst.samefile(backup)):
            raise ValueError("资源身份发生变化")
        ntfs.replace(temp, dst)
    finally:
        if temp.exists():
            ntfs.drop_temp(temp)
    if not dst.samefile(src) or not same_stat(pair.src_stat, dst.lstat()):
        raise ValueError("新硬链接核验失败")


def commit(pairs):
    """Keep old file identities until every replacement is verified."""
    undo = []
    try:
        for pair in pairs:
            swap(pair, undo)
    except BaseException as exc:
        failed = []
        for pair, backup in reversed(undo):
            try:
                if not same_stat(pair.dst_stat, backup.lstat()):
                    raise ValueError("回滚文件发生变化")
                if not pair.copy.exists():
                    os.link(backup, pair.copy)
                    ntfs.drop_temp(backup)
                elif pair.copy.samefile(backup):
                    ntfs.drop_temp(backup)
                elif same_stat(pair.src_stat, pair.copy.lstat()):
                    ntfs.replace(backup, pair.copy)
                else:
                    raise ValueError("目标文件发生变化")
                if not same_stat(pair.dst_stat, pair.copy.lstat()):
                    raise ValueError("回滚核验失败")
            except (OSError, ValueError):
                failed.append(str(backup))
        if failed:
            raise RuntimeError("回滚未完成，请保留并检查 " + "、".join(failed)) from exc
        raise RuntimeError("去重失败，已回滚：" + str(exc)) from exc

    released = 0
    retained = []
    for pair, backup in undo:
        try:
            if not same_stat(pair.dst_stat, backup.lstat()) or backup.stat().st_nlink != 1:
                raise ValueError("备份身份发生变化")
            ntfs.drop_temp(backup)
            released += pair.allocated
        except (ValueError, OSError):
            retained.append(str(backup))
    return released, retained


def run(preview, game_ids=None):
    ids = eligible_ids()
    if type(preview) is not bool or (game_ids is not None and (
            not isinstance(game_ids, list) or not game_ids or not all(g in ids for g in game_ids))):
        raise ValueError("需要布尔 preview 和可选的受支持副本 game_ids 数组")
    ids = list(dict.fromkeys(game_ids or ids))
    skipped = Counter()
    pairs = []
    details = []
    writable_bytes = 0
    with ExitStack() as handles:
        for gid in ids:
            src, dst, files = manifest(gid)
            seen = set()
            count = size = 0
            for raw, expected in files.items():
                if not safe_relative(raw) or type(expected) is not int or expected < MIN_SIZE:
                    skipped["excluded"] += 1
                    continue
                if raw.casefold() in seen:
                    raise ValueError("清单含重复路径")
                seen.add(raw.casefold())
                try:
                    reason, pair = inspect_pair(gid, src / raw, dst / raw, expected,
                                                None if preview else handles)
                except OSError:
                    skipped["inaccessible"] += 1
                    continue
                if reason != "eligible":
                    skipped[reason] += 1
                    if reason == "not_readonly":
                        writable_bytes += pair.allocated
                    continue
                count += 1
                size += pair.allocated
                pairs.append(pair)
            details.append(dict(game_id=gid, eligible_files=count, estimated_bytes=size))
        released, retained = (0, []) if preview else commit(pairs)
    return dict(preview=preview, games=details, eligible_files=len(pairs),
                estimated_bytes=sum(p.allocated for p in pairs),
                linked_files=0 if preview else len(pairs), released_bytes=released,
                skipped=dict(skipped), not_readonly_bytes=writable_bytes, retained_backups=retained)
