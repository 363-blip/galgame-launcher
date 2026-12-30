"""Read only plain CatSystem2 KIF/CatScene data. Never execute a patch."""
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import mmap
import re
import struct
import zlib

MAX_SIZE = 16 * 1024 * 1024
HEADER = struct.Struct('<8sII')
ENTRY = struct.Struct('<64sII')


class ProtectedArchive(ValueError):
    pass


@dataclass(frozen=True)
class Dialogue:
    scene: str
    line: int  # one-based CST record index, including commands
    voice: str
    text: str


def chunks(path):
    """Yield scene name, file offset and bytes. Anonymous blocks have no scene."""
    path = Path(path)
    with path.open('rb') as f:
        size = path.stat().st_size
        if path.suffix.lower() == '.cst':
            if size > MAX_SIZE:
                raise ValueError('CST too large')
            yield path.stem, 0, f.read()
            return
        if path.suffix.lower() == '.exe':
            # Only standard, self-contained CatScene streams. No module loading.
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
                pos = 0
                while (pos := data.find(b'CatScene', pos)) >= 0:
                    if pos + 16 > size:
                        break
                    _, packed, length = HEADER.unpack_from(data, pos)
                    end = pos + 16 + packed
                    if 0 < packed <= MAX_SIZE and 16 <= length <= MAX_SIZE and end <= size:
                        yield '', pos, data[pos:end]
                        pos = end
                    else:
                        pos += 8
            return
        if path.suffix.lower() != '.int' or f.read(4) != b'KIF\0':
            raise ValueError('Not a plain KIF')
        count = int.from_bytes(f.read(4), 'little')
        start = 8 + ENTRY.size * count
        if not 0 < count <= 100000 or start > size:
            raise ValueError('Invalid KIF index')
        index = []
        seen = set()
        for _ in range(count):
            name, offset, length = ENTRY.unpack(f.read(ENTRY.size))
            name = name.partition(b'\0')[0]
            if name.lower() == b'__key__.dat':
                raise ProtectedArchive('Protected KIF, skipped')
            if not name.lower().endswith(b'.cst'):
                continue
            scene = name[:-4].decode('cp932')
            if not scene or scene.casefold() in seen:
                raise ValueError('Missing or duplicate CST name')
            seen.add(scene.casefold())
            if offset < start or length > MAX_SIZE or offset + length > size:
                raise ValueError('Invalid KIF entry')
            index.append((scene, offset, length))
        for scene, offset, length in index:
            f.seek(offset)
            yield scene, offset, f.read(length)


def records(data):
    if len(data) < 16:
        raise ValueError('Truncated CST')
    magic, packed, size = HEADER.unpack_from(data)
    if magic != b'CatScene' or not 16 <= size <= MAX_SIZE or len(data)-16 != (packed or size):
        raise ValueError('Invalid CatScene header')
    raw = data[16:]
    if packed:
        stream = zlib.decompressobj()
        try:
            raw = stream.decompress(raw, size+1)
        except zlib.error as exc:
            raise ValueError('Invalid compressed data') from exc
        if not stream.eof or stream.unused_data or len(raw) != size:
            raise ValueError('Broken CatScene stream')
    total, blocks, index, strings = struct.unpack_from('<IIII', raw)
    if total != size-16 or not blocks*8 == index <= strings <= total or (strings-index) % 4:
        raise ValueError('Invalid CST tables')
    base = 16 + strings
    for (offset,) in struct.iter_unpack('<I', raw[16+index:base]):
        pos = base+offset
        if pos+2 >= size or raw[pos] != 1:
            raise ValueError('Invalid CST record')
        end = raw.find(b'\0', pos+2)
        if end < 0:
            raise ValueError('Unterminated record')
        yield raw[pos+1], raw[pos+2:end]


def decode(raw, encoding):
    text = raw.decode(encoding, 'strict')
    def char(m):
        n = int(m[1])
        if n < 32 or n > 0x10ffff or 0xd800 <= n <= 0xdfff:
            raise ValueError('Invalid escape')
        return chr(n)
    return re.sub(r'\\\$(\d{1,7});', char, text)


def dialogue(scene, data, encoding, stats):
    pending = []
    for line, (kind, raw) in enumerate(records(data), 1):
        if kind == 0x30:
            m = re.fullmatch(rb'pcm\s+([a-zA-Z][\w.-]*_\d+)\s*', raw, re.I)
            if m:
                pending.append(m[1].decode('ascii'))
            elif raw.lower().startswith(b'pcm '):
                pending.clear()
        elif kind == 0x20:
            voice = pending[0] if len(pending) == 1 else ''
            multiple = len(pending) > 1
            pending.clear()
            if not raw:
                continue
            stats['messages'] += 1
            if multiple:
                stats['multiple_pcm'] += 1
                continue
            try:
                text = decode(raw, encoding)
            except ValueError:
                stats['bad_encoding'] += 1
                continue
            if not text.strip():
                continue
            stats['decoded'] += 1
            if voice:
                stats['voiced'] += 1
            yield Dialogue(scene, line, voice, text)
        elif kind != 0x21:
            pending.clear()


def extract(path, encoding, stats=None):
    stats = stats if stats is not None else Counter()
    for scene, _, data in chunks(path):
        stats['scripts'] += 1
        yield from dialogue(scene, data, encoding, stats)


# Explicit provenance. None of the legacy translation packs is a Japanese source.
PATCHES = {
    'amakano_1': ('UPDATE09.int',),
    'amakano_1_plus': ('UPDATE09.int', 'UPDATE08.int'),
    'amakano_ss': ('UPDATE09.int', 'UPDATE08.int'),
    'amakano_ss_plus': ('UPDATE09.int', 'UPDATE08.int'),
    'amakano_2': ('甜蜜女友2汉化补丁.exe',),
    'amakano_2_plus': ('amakano2plus_GPT4CHS.exe',),
}


def patch_dialogue(folder, sources, stats):
    """Use the highest-priority version of each scene, never concatenate translations."""
    seen = set()
    for filename in sources:
        path = folder / filename
        if not path.is_file():
            stats['missing_patches'] += 1
            continue
        encoding = 'gbk' if path.suffix.lower() == '.int' else 'cp932'
        for scene, _, blob in chunks(path):
            if scene and scene.casefold() in seen:
                stats['shadowed_scripts'] += 1
                continue
            seen.add(scene.casefold())
            stats['scripts'] += 1
            yield from dialogue(scene, blob, encoding, stats)


def patch_text(text):
    text = text.replace(r"\n", "").replace(r"\@", "").strip()
    text = re.sub(r"\[([^][/\r\n]+)/[ぁ-ヿー]+\]", r"\1", text)
    return "" if re.search(r"[\\$\x00-\x1f]|\[[^]]*/[^]]*\]", text) else text


def patch_scenes(path):
    """Index plain CS2 dialogue by the full sequence of zero-based record IDs.

    MeguLit may label Japanese scenes anonymously. A scene number or a single
    matching line number is insufficient, especially in replay branches.
    """
    scenes = {}
    for name, _, blob in chunks(path):
        rows = list(dialogue(name, blob, "gbk", Counter()))
        if len(rows) < 3:
            continue
        signature = ",".join(f"{r.line - 1}:{r.voice}" for r in rows)
        if signature in scenes:
            scenes[signature] = None
            continue
        scenes[signature] = [patch_text(r.text) for r in rows]
    return {k: v for k, v in scenes.items() if v}


def candidates(rows):
    """Use structured fields, avoiding re-parsing bracketed text as scene metadata."""
    from importer import Line, norm
    for i, row in enumerate(rows, 1):
        # An embedded block without a scene must never match by position.
        text = row.text.replace(r'\n','').replace(r'\@','').strip()
        error = ''
        if not text or re.search(r'[\\$\x00-\x1f]|\[[^]]*/[^]]*\]', text):
            error = 'unsupported_markup'
        yield Line(i, text, norm(row.voice), norm(row.scene), row.line, error=error)


def preview(game, japanese, chinese):
    """No inference of source language. Caller must supply authenticated original rows."""
    import importer
    report = importer.Report()
    ja, zh = list(candidates(japanese)), list(candidates(chinese))
    if not ja and not zh:
        return None
    importer.align(ja, zh, report)
    return report.finish(game, True, None)


def inspect_source(path):
    """Report language evidence only. Neither encoding nor kana prove provenance."""
    if not path.is_file():
        return 'missing'
    zh = ja = 0
    try:
        for _, _, data in chunks(path):
            for kind, raw in records(data):
                if kind != 0x20 or not raw:
                    continue
                for encoding in ('gbk', 'cp932'):
                    try:
                        text = decode(raw, encoding)
                    except ValueError:
                        continue
                    text = re.sub(r'\[[^]]*/[^]]*\]', '', text)
                    if encoding == 'gbk':
                        zh += bool(re.search('[这们么说还点让样吗欢经对个没]', text))
                    else:
                        ja += bool(re.search('[ぁ-ん]{3}', text))
    except ProtectedArchive:
        return 'protected'
    return dict(status='plain_unverified', zh_markers=zh, ja_markers=ja)


def audit(game, folder, *, verified_ja=None):
    """Preview only. A verified plain Japanese path must be supplied explicitly."""
    stats = Counter()
    status = inspect_source(folder/'scene.int')
    rows = patch_dialogue(folder, PATCHES[game], stats)
    original = ()
    if verified_ja is not None:
        path = Path(verified_ja)
        if path.suffix.lower() not in ('.int','.cst'):
            raise ValueError('Expected a plain Japanese INT or CST')
        if any(path.resolve() == (folder/name).resolve() for name in PATCHES[game]):
            raise ValueError('Cannot use the translation as the original')
        if path.resolve() == (folder/'scene.int').resolve() and isinstance(status, dict):
            if status['zh_markers'] >= status['ja_markers']:
                raise ValueError('Unverified language in scene.int')
        original = extract(path, 'cp932')
    report = preview(game, original, rows)
    return dict(game=game, scene=status, stats=dict(stats), preview=report, inserted=0)


def games():
    import json
    path = Path(__file__).resolve().with_name('games.json')
    catalog = json.loads(path.read_text(encoding='utf-8-sig'))
    return {g['id']: Path(g['workdir']) for g in catalog if g['id'] in PATCHES}


if __name__ == '__main__':
    import json
    folders = games()
    for gid in PATCHES:
        try:
            result = audit(gid, folders[gid])
            report = result.pop('preview')
            if report is not None:
                result.update({k: report[k] for k in ('ja_total', 'zh_total', 'matched',
                                                      'coverage', 'conflicts', 'reasons')})
            print(json.dumps(result, ensure_ascii=False))
        except (OSError, KeyError, ValueError, struct.error) as exc:
            print(gid, 'skipped', type(exc).__name__)
