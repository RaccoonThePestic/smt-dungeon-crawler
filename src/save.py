"""Save / load: plain JSON in the project folder (save.json)."""
from __future__ import annotations
import json
import os

SAVE_PATH = os.path.join(os.path.dirname(__file__), "..", "save.json")


def save_game(party, floor_index, player, path=None, opened_chests=None, visited_tiles=None):
    path = path or SAVE_PATH
    data = {"floor": floor_index, "player": {"x": player.x, "y": player.y, "direction": player.direction},
            "party": party.to_dict()}
    # Which chests are already open, per floor index. Without this a
    # loaded game respawns every chest, so save/load could farm items.
    # Older saves have no such key; loaders treat that as "none open".
    if opened_chests is not None:
        data["opened_chests"] = {str(k): sorted(v) for k, v in opened_chests.items()}
    # Tiles stepped on, per floor index (automap fog of war). Older
    # saves have no such key; loaders treat that as "nothing visited".
    if visited_tiles is not None:
        data["visited_tiles"] = {str(k): sorted([list(t) for t in v])
                                 for k, v in visited_tiles.items()}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return path


def load_game(path=None):
    path = path or SAVE_PATH
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)
