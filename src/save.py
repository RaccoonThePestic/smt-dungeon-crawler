"""Save / load: plain JSON in the project folder (save.json)."""
from __future__ import annotations
import json
import os

SAVE_PATH = os.path.join(os.path.dirname(__file__), "..", "save.json")


def save_game(party, floor_index, player, path=None):
    path = path or SAVE_PATH
    data = {"floor": floor_index, "player": {"x": player.x, "y": player.y, "direction": player.direction},
            "party": party.to_dict()}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return path


def load_game(path=None):
    path = path or SAVE_PATH
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)
