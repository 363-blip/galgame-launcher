"""Data for older libraries. New entries use their own metadata."""
import json
from pathlib import Path

DATA = json.loads(Path(__file__).with_suffix(".json").read_text("utf8"))
GAMES = DATA["games"]
LEGACY = DATA["legacy"]
BILINGUAL = DATA["bilingual"]


def profile(game):
    return GAMES.get(game["id"], {})


def is_psp(game):
    return game.get("launch_type") == "ppsspp" or bool(profile(game).get("psp_id"))
