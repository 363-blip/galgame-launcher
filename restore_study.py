"""Restore the V2.4 launcher code only, preserving the live library and saves."""
from pathlib import Path
import datetime
import hashlib
import json
import os
import shutil
import tempfile

BASE = '30d5c54db10f58077f4f4da0ed2737584bb7245d'
BACKUP = 'Launcher-v2.4-safe-20261229-174233'
ORIGINAL = ('.gitignore', 'index.html', 'learning.py', 'README.md',
            'server.py', 'study.pyw', 'test_learning.py', 'words.tsv')
ADDED = ('pairs.py', 'readings.py', 'test_study25.py')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(source, dest):
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
        tmp = Path(f.name)
        with source.open('rb') as src:
            shutil.copyfileobj(src, f)
    if digest(tmp) != digest(source):
        raise RuntimeError('Copy failed: '+dest.name)
    os.replace(tmp, dest)


def restore(root, backup):
    # Use a separate recovery folder so even locally edited files are recoverable.
    manifest = json.loads((backup/'backup-info.json').read_text('utf-8-sig'))
    if manifest['commit'] != BASE or not (root/'launch.pyw').is_file():
        raise RuntimeError('Unexpected version or location')
    for name in ORIGINAL:
        if digest(backup/name) != manifest['sha256'][name]:
            raise RuntimeError('Backup verification failed: '+name)
    prior = backup.parent/('Before-restore-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    prior.mkdir()
    for name in ORIGINAL+ADDED:
        src = root/name
        if src.is_file():
            shutil.copy2(src, prior/name)
            if digest(prior/name) != digest(src):
                raise RuntimeError('Backup changed: '+name)
    for name in ORIGINAL:
        replace(backup/name,root/name)
    for name in ADDED:
        src = root/name
        if src.is_file():
            if digest(src) != digest(prior/name):
                raise RuntimeError('File changed during restore: '+name)
            # Keep the verified copy; only move new study modules out of the launcher.
            os.replace(src, prior/name)
    if any(digest(root/n)!=manifest['sha256'][n] for n in ORIGINAL):
        raise RuntimeError('Restore verification failed')
    return prior


if __name__ == '__main__':
    root = Path(__file__).resolve().parent
    before = restore(root,root.parent/'_补丁与压缩包备份'/BACKUP)
    print('V2.4 restored. Reopen the launcher. Previous code saved in',before)
