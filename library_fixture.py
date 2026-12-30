"""Portable test entries. Tests must also run before the first launcher start."""
from pathlib import Path

from learning import PROFILES


def examples():
    games = []
    for gid, (title, exe, _) in PROFILES.items():
        folder = Path(__file__).parent / "fixtures" / gid
        steam = gid.startswith("steam_")
        games.append(dict(id=gid, title=title, workdir=str(folder),
                          launch_type="steam" if steam else "exe",
                          launch_target=gid[6:] if steam else str(folder / exe.split("|")[0])))
    return games
