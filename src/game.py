"""Game orchestration: title -> explore -> battle -> win / game over.

States are strings so tests can inspect `game.state` without pygame.
Keyboard (explore): W/Up forward, S/Down back, A/Left turn left,
D/Right turn right, Q/E strafe, M automap, F fusion, Tab ally status,
F5/5 save, F9/9 load, Esc quit.
Keyboard (battle): Left/Right choose command, Up/Down choose target,
Enter confirm, Esc back to menu. Submenus use Up/Down + Enter + Esc.
ANALYZE opens an enemy scan panel (Up/Down switch enemy, Enter/Esc
close); it costs no turn and no MP.
"""
from __future__ import annotations
import asyncio
import logging
import math
import random

import pygame

from .assets import AssetManager
from .audio import AudioManager
from .battle import Battle, roll_encounter, skill_needs_ally_target
from .demon import Demon, FUSION_TABLE, SKILLS, merged_demon_defs
from .map import FloorMap
from .party import ITEMS, STAT_POINT_ORDER, Party
from .player import Player
from .raycaster import Raycaster, visible_markers
from .ui import (draw_automap, draw_command_row, draw_enemy_info, draw_heal_menu,
                 draw_levelup,
                 draw_log, draw_menu, draw_panel, draw_party_grid, draw_status,
                 draw_status_screen, draw_text, party_grid_slot_rect,
                 CYAN, DIM, GOLD, GREEN, RED, WHITE)

log = logging.getLogger("smt.game")
SCREEN_W, SCREEN_H = 960, 540
BATTLE_MENU = ["FIGHT", "SKILL", "TALK", "ITEM", "ANALYZE", "FLEE"]
DEMON_MENU = ["FIGHT", "SKILL", "DEFEND"]
TALK_MENU = ["Be friendly", "Offer 20 Macca", "Threaten"]
ENCOUNTER_CHANCE = 1 / 7
HEAL_BASE_COST = 50  # Macca for a full party HP/MP restore at a healing spring ('H') at Hero level 1
HEAL_COST_PER_LEVEL = 20  # extra Macca per Hero level above 1


def heal_cost(level):
    """Healing-spring price for a Hero of `level`: 50 Macca at
    level 1, +20 per level after that (70 at level 2, 90 at 3…)."""
    return HEAL_BASE_COST + HEAL_COST_PER_LEVEL * (level - 1)
INTRO_DURATION = 0.7  # seconds: enemies scale/fade in at battle start
# Keys whose auto-repeat (browsers repeat held keys; desktop pygame
# does not) is allowed through: holding W keeps walking, holding an
# arrow keeps scrolling a menu. Every other key acts once per
# physical press — see Game.handle_event.
REPEATABLE_KEYS = frozenset({
    pygame.K_w, pygame.K_s, pygame.K_a, pygame.K_d,
    pygame.K_UP, pygame.K_DOWN, pygame.K_LEFT, pygame.K_RIGHT,
    pygame.K_q, pygame.K_e,
})

# Battle fx (attack animations): colours per skill element, and the
# party-grid geometry the battle screen uses (must match the
# draw_party_grid call in _render_battle).
ELEMENT_COLORS = {
    "phys": WHITE,
    "fire": (255, 120, 40),
    "ice": (120, 220, 255),
    "elec": (255, 230, 80),
    "light": (255, 240, 180),
    "dark": (170, 90, 255),
}
PARTY_GRID_X, PARTY_GRID_Y, PARTY_GRID_W, PARTY_GRID_H = 8, 422, 944, 55
MARKER_MIN_TOP = 6  # the target triangle never starts above this y
MARKER_SIDE_Y = 48  # centre height of the side marker (see below)


def target_marker_points(cx, sprite_top_y, sprite_w=None):
    """Gold triangle marking the target enemy.

    Normally it sits 22–34px above the sprite's top, pointing down
    at it. A tall / scaled sprite can reach (or pass) the top of the
    screen, which used to push the triangle off-screen entirely —
    e.g. a 1.5x Minotaur's top is at y=-42. Clamping it on-screen
    kept it visible but made it overlap the sprite's head.

    So when there is no room above the sprite — its top is above
    y=18, where even the clamped triangle's tip (at y=18) would dip
    into the sprite — the marker moves to the side instead: a
    triangle pointing sideways at the sprite's edge, centred at
    y=48, clear of the sprite entirely. The sprite keeps its full
    size — nothing is shrunk — and normal sprites keep the usual
    triangle above them. Without a width (old callers) it falls
    back to the clamped above-marker."""
    if sprite_top_y >= 18 or sprite_w is None:
        shift = max(0, MARKER_MIN_TOP - (sprite_top_y - 34))
        top = sprite_top_y - 34 + shift
        return [(cx, top + 12), (cx - 9, top), (cx + 9, top)]
    right = cx + sprite_w // 2
    left = cx - sprite_w // 2
    if right + 18 <= 954:
        # Pointing left at the sprite's right edge.
        return [(right + 2, MARKER_SIDE_Y),
                (right + 16, MARKER_SIDE_Y - 9),
                (right + 16, MARKER_SIDE_Y + 9)]
    # No room on the right (near the screen edge): point right at
    # the sprite's left edge instead.
    return [(left - 2, MARKER_SIDE_Y),
            (left - 16, MARKER_SIDE_Y - 9),
            (left - 16, MARKER_SIDE_Y + 9)]


def _shade(color, factor):
    return tuple(max(0, min(255, int(c * factor))) for c in color)


def _draw_chest_marker(surf, w, h, shade):
    """Procedural chest billboard: brown box, lid line, gold band."""
    body = _shade((122, 74, 32), shade)
    lid = _shade((156, 98, 44), shade)
    gold = _shade((224, 182, 64), shade)
    dark = _shade((52, 32, 14), shade)
    pygame.draw.rect(surf, body, (0, int(h * 0.34), w, h - int(h * 0.34)))
    pygame.draw.rect(surf, lid, (0, int(h * 0.16), w, int(h * 0.20)))
    pygame.draw.rect(surf, dark, (0, int(h * 0.34), w, max(1, h // 16)))
    band_w = max(2, w // 8)
    pygame.draw.rect(surf, gold, ((w - band_w) // 2, int(h * 0.16), band_w, h - int(h * 0.16)))
    clasp = max(2, w // 6)
    pygame.draw.rect(surf, gold, ((w - clasp) // 2, int(h * 0.36), clasp, max(2, h // 7)))
    pygame.draw.rect(surf, dark, (0, int(h * 0.16), w, h - int(h * 0.16)), 1)


def _draw_stairs_marker(surf, w, h, shade, up):
    """Procedural stairs billboard: stacked step bars + a chevron.

    Down stairs are a dark opening with steps sinking away; up stairs
    are paler stone steps climbing, so the two read differently at a
    glance even before the chevron resolves."""
    if up:
        base = _shade((150, 160, 190), shade)
        edge = _shade((210, 220, 245), shade)
        dark = _shade((40, 44, 66), shade)
    else:
        base = _shade((46, 38, 60), shade)
        edge = _shade((120, 105, 150), shade)
        dark = _shade((14, 10, 22), shade)
    pygame.draw.rect(surf, dark, (0, 0, w, h))
    steps = 4
    for i in range(steps):
        # Down: steps shrink and sink; up: steps grow toward viewer.
        frac = i / steps
        sw = int(w * (0.45 + 0.5 * (frac if up else 1 - frac)))
        sy = int(h * (0.12 + 0.2 * i))
        sh = max(2, int(h * 0.16))
        pygame.draw.rect(surf, base, ((w - sw) // 2, sy, sw, sh))
        pygame.draw.rect(surf, edge, ((w - sw) // 2, sy, sw, max(1, sh // 3)))
    # Chevron pointing the way the stairs go.
    cx, cy = w // 2, int(h * 0.5)
    s = max(3, w // 5)
    if up:
        pts = [(cx - s, cy + s // 2), (cx, cy - s // 2), (cx + s, cy + s // 2)]
    else:
        pts = [(cx - s, cy - s // 2), (cx, cy + s // 2), (cx + s, cy - s // 2)]
    pygame.draw.lines(surf, edge, False, pts, max(2, w // 12))
    pygame.draw.rect(surf, edge, (0, 0, w, h), 1)


def _draw_heal_marker(surf, w, h, shade):
    """Procedural healing-spring billboard: a stone basin with a
    glowing green cross hovering over it, so the spring reads as
    "heal here" from down the corridor."""
    stone = _shade((110, 110, 130), shade)
    stone_dark = _shade((58, 58, 74), shade)
    glow = _shade((70, 230, 120), shade)
    core = _shade((190, 255, 210), shade)
    # Basin: a trapezoid-ish stone bowl at the bottom.
    basin_y = int(h * 0.72)
    pygame.draw.rect(surf, stone, (int(w * 0.08), basin_y, int(w * 0.84), h - basin_y))
    pygame.draw.rect(surf, stone_dark, (int(w * 0.08), basin_y, int(w * 0.84), max(1, h // 14)))
    pygame.draw.rect(surf, stone_dark, (int(w * 0.42), int(h * 0.88), int(w * 0.16), h - int(h * 0.88)))
    # Green cross: thick bars with a brighter core.
    cx, cy = w // 2, int(h * 0.36)
    arm = max(3, w // 5)
    bar = max(2, w // 7)
    pygame.draw.rect(surf, glow, (cx - bar // 2, cy - arm, bar, arm * 2))
    pygame.draw.rect(surf, glow, (cx - arm, cy - bar // 2, arm * 2, bar))
    inner = max(1, bar // 3)
    pygame.draw.rect(surf, core, (cx - inner // 2, cy - arm + 2, inner, arm * 2 - 4))
    pygame.draw.rect(surf, core, (cx - arm + 2, cy - inner // 2, arm * 2 - 4, inner))
    # Sparkles either side of the cross.
    for sx, sy in ((int(w * 0.14), int(h * 0.18)), (int(w * 0.84), int(h * 0.24)),
                   (int(w * 0.2), int(h * 0.55)), (int(w * 0.78), int(h * 0.58))):
        r = max(1, w // 14)
        pygame.draw.line(surf, core, (sx - r, sy), (sx + r, sy), 1)
        pygame.draw.line(surf, core, (sx, sy - r), (sx, sy + r), 1)


class Game:
    def __init__(self, assets=None, rng=None):
        self.assets = assets or AssetManager().load_all()
        self.demon_defs = merged_demon_defs(self.assets.demon_defs)
        self.rng = rng or random.Random()
        self.audio = AudioManager(self.assets)
        self.raycaster = Raycaster(self.assets)
        self.party = Party()
        self.floor_index = 0
        # Opened chest indices per floor, kept across floor changes and
        # save/load so a chest can never be looted twice.
        self._opened_by_floor = {}
        # Stepped-on tiles per floor (automap fog of war), kept the
        # same way so each floor remembers where you have walked.
        self._visited_by_floor = {}
        # Tile the player arrived on via a floor change (floor, x, y):
        # standing there must not re-fire the stairs trigger. Cleared
        # as soon as the player steps onto any other tile.
        self._stairs_guard = None
        # Healing-spring tile (floor, x, y) whose menu was just
        # opened: standing on it must not instantly reopen the menu
        # after it closes. Same pattern as _stairs_guard — cleared
        # as soon as the player steps onto any other tile.
        self._heal_guard = None
        self.floor_map = self._load_floor(0)
        self.player = Player()
        self.player.set_start(self.floor_map)
        self.floor_map.mark_visited(*self.player.pos)
        self.state = "title"  # title, explore, battle, fusion, heal, levelup, status, win, gameover
        self.show_map = False
        self.log_lines = ["You enter the dungeon. Find the stairs down..."]
        self.battle = None
        self.battle_menu_idx = 0
        self.submenu = None  # None, 'skill', 'talk', 'item', 'heal', 'use_on', 'analyze'
        self.sub_idx = 0
        self.pending_skill = None  # skill waiting on an ally pick (Dia)
        self.skill_sub_idx = 0  # skill-submenu position to return to from 'heal'
        self.pending_item = None  # item waiting on an ally pick
        self.item_sub_idx = 0  # item-submenu position to return to from 'use_on'
        self.fusion_idx = 0
        self.fusion_selected = []
        self.heal_idx = 0  # selected entry on the healing-spring menu
        self.levelup_idx = 0  # selected stat on the level-up screen
        self.status_idx = 0  # selected ally on the status screen
        self.status_confirm_release = False  # release prompt open?
        self.screen = None
        self.clock = None
        self.fx = []  # active battle animation effects (see _spawn_fx)
        self._enemy_screen_pos = {}  # id(enemy) -> (cx, y_bottom, w, h)
        self.battle_intro_t = None  # secs into encounter intro; None = none/complete
        self._held_keys = set()  # keys physically down right now (repeat guard)

    # -- floors ----------------------------------------------------------
    def _load_floor(self, idx):
        floor_map = None
        if idx in self.assets.map_defs:
            try:
                floor_map = FloorMap.from_json(self.assets.map_defs[idx], floor_index=idx)
            except Exception as exc:  # noqa: BLE001
                log.warning("Bad custom map for floor %s: %s; using builtin.", idx + 1, exc)
        if floor_map is None:
            floor_map = FloorMap.builtin(idx)
        floor_map.opened_chests = set(self._opened_by_floor.get(idx, ()))
        floor_map.visited = {tuple(t) for t in self._visited_by_floor.get(idx, ())}
        return floor_map

    def _stash_opened(self):
        self._opened_by_floor[self.floor_index] = set(self.floor_map.opened_chests)

    def _stash_visited(self):
        self._visited_by_floor[self.floor_index] = set(self.floor_map.visited)

    def descend(self):
        self._stash_opened()
        self._stash_visited()
        self.floor_index += 1
        if self.floor_index > 2:
            self.floor_index = 2
        self.floor_map = self._load_floor(self.floor_index)
        self.player.set_start(self.floor_map)
        self.floor_map.mark_visited(*self.player.pos)
        self._stairs_guard = (self.floor_index, *self.player.pos)
        self.log_lines.append(f"You descend to Floor {self.floor_index + 1}. It feels stronger here...")

    def ascend(self):
        """Climb back up: previous floor, arriving on its 'D' tile."""
        if self.floor_index <= 0:
            return
        self._stash_opened()
        self._stash_visited()
        self.floor_index -= 1
        self.floor_map = self._load_floor(self.floor_index)
        if self.floor_map.stairs:
            self.player.x, self.player.y = self.floor_map.stairs
        else:
            self.player.set_start(self.floor_map)
        self.player.sync_view()
        self.floor_map.mark_visited(*self.player.pos)
        self._stairs_guard = (self.floor_index, *self.player.pos)
        self.log_lines.append(f"You climb back up to Floor {self.floor_index + 1}.")

    # -- encounters / tiles ----------------------------------------------
    def _after_step(self, moved):
        if not moved or self.state != "explore":
            return
        x, y = self.player.pos
        self.floor_map.mark_visited(x, y)
        idx, chest = self.floor_map.chest_at(x, y)
        if chest is not None:
            self.floor_map.opened_chests.add(idx)
            self.party.add_item(chest["item"])
            self.log_lines.append(f"Chest! Found {chest['item']}.")
            self.audio.play_sfx("chest")
        tile = self.floor_map.tile_at(x, y)
        # Stairs fire on an actual step onto the tile — not when the
        # player was just placed on one by a floor change (arriving
        # on 'S' after descending, or on 'D' after ascending). The
        # guard clears once any other tile is stepped on.
        on_guard = self._stairs_guard == (self.floor_index, x, y)
        if not on_guard:
            self._stairs_guard = None
            if tile == "D":
                self.descend()
                return
            if tile == "S" and self.floor_index > 0:
                self.ascend()
                return
        # Healing spring: stepping on 'H' opens the paid-restore
        # menu. The guard stops it reopening the moment the menu
        # closes while the player is still standing on the tile;
        # stepping off and back on clears it, so the spring stays
        # repeatable. No random encounter on the spring tile.
        if self._heal_guard == (self.floor_index, x, y):
            pass  # just closed the menu here; don't reopen
        else:
            self._heal_guard = None
            if tile == "H":
                self._heal_guard = (self.floor_index, x, y)
                self.heal_idx = 0
                self.state = "heal"
                return
        if tile == "B":
            self.start_boss_battle()
            return
        if self.rng.random() < ENCOUNTER_CHANCE:
            self.start_battle()

    def start_battle(self, enemies=None):
        enemies = enemies or roll_encounter(self.floor_index, rng=self.rng, data=self.demon_defs)
        self.battle = Battle(self.party, enemies, rng=self.rng)
        self.state = "battle"
        self.submenu = None
        self.pending_skill = None
        self.pending_item = None
        self.battle_menu_idx = 0
        self.fx = []
        self._enemy_screen_pos = {}
        self.battle_intro_t = 0.0  # enemies scale/fade in (see _intro_transform)
        self.audio.play_sfx("encounter")

    def start_boss_battle(self):
        boss = Demon("Minotaur", data=self.demon_defs)
        self.battle = Battle(self.party, [boss], rng=self.rng, is_boss=True)
        self.battle.log = ["The Minotaur blocks the way!"]
        self.state = "battle"
        self.submenu = None
        self.pending_skill = None
        self.pending_item = None
        self.battle_menu_idx = 0
        self.fx = []
        self._enemy_screen_pos = {}
        self.battle_intro_t = 0.0  # enemies scale/fade in (see _intro_transform)
        self.audio.play_sfx("encounter")

    def _resolve_battle_end(self):
        if not self.battle:
            return
        if self.battle.state == "win":
            if self.battle.is_boss:
                self.state = "win"
                self.log_lines.append("The Minotaur falls. You have conquered the dungeon!")
            else:
                self._after_battle()
                self.log_lines.extend(self.battle.log[-2:])
        elif self.battle.state in ("recruited", "fled"):
            self._after_battle()
            self.log_lines.extend(self.battle.log[-2:])
        elif self.battle.state == "lose":
            self.state = "gameover"

    def _after_battle(self):
        """Return to explore — or to the level-up allocation screen
        first, if the battle's EXP left stat points unspent."""
        if self.party.pending_points > 0:
            self.state = "levelup"
            self.levelup_idx = 0
        else:
            self.state = "explore"

    # -- input ------------------------------------------------------------
    def handle_key(self, key):
        """Headless-friendly input handler; also used by the pygame loop."""
        if self.state == "title":
            if key in (pygame.K_RETURN, pygame.K_SPACE):
                self.state = "explore"
                self.audio.play_music("dungeon")
            return
        if self.state in ("win", "gameover"):
            if key == pygame.K_r:
                self.__init__(assets=self.assets, rng=self.rng)
                self.state = "title"
            return
        if self.state == "fusion":
            self._handle_fusion_key(key)
            return
        if self.state == "heal":
            self._handle_heal_key(key)
            return
        if self.state == "levelup":
            self._handle_levelup_key(key)
            return
        if self.state == "status":
            self._handle_status_key(key)
            return
        if self.state == "battle":
            self._handle_battle_key(key)
            return
        # explore
        moved = False
        if key in (pygame.K_w, pygame.K_UP):
            moved = self.player.move_forward(self.floor_map)
        elif key in (pygame.K_s, pygame.K_DOWN):
            moved = self.player.move_back(self.floor_map)
        elif key in (pygame.K_a, pygame.K_LEFT):
            self.player.turn_left()
        elif key in (pygame.K_d, pygame.K_RIGHT):
            self.player.turn_right()
        elif key == pygame.K_q:
            moved = self.player.strafe_left(self.floor_map)
        elif key == pygame.K_e:
            moved = self.player.strafe_right(self.floor_map)
        elif key == pygame.K_m:
            self.show_map = not self.show_map
            return
        elif key == pygame.K_TAB:
            self.state = "status"
            self.status_idx = 0
            self.status_confirm_release = False
            return
        elif key == pygame.K_f:
            if len([d for d in self.party.demons if d.is_alive()]) >= 2:
                self.state = "fusion"
                self.fusion_idx = 0
                self.fusion_selected = []
            else:
                self.log_lines.append("Fusion needs at least 2 living demons in your party.")
            return
        elif key in (pygame.K_F5, pygame.K_5):
            from .save import save_game
            self._stash_opened()
            self._stash_visited()
            save_game(self.party, self.floor_index, self.player,
                      opened_chests=self._opened_by_floor,
                      visited_tiles=self._visited_by_floor)
            self.log_lines.append("Game saved.")
            return
        elif key in (pygame.K_F9, pygame.K_9):
            from .save import load_game
            data = load_game()
            if data:
                self.floor_index = data["floor"]
                # Older saves have no opened_chests key: treat as none open.
                self._opened_by_floor = {
                    int(k): set(v) for k, v in data.get("opened_chests", {}).items()}
                # Older saves have no visited_tiles key either: the
                # automap then starts blank except the loaded tile.
                self._visited_by_floor = {
                    int(k): {tuple(t) for t in v}
                    for k, v in data.get("visited_tiles", {}).items()}
                self.floor_map = self._load_floor(self.floor_index)
                self.player.x, self.player.y = data["player"]["x"], data["player"]["y"]
                self.player.direction = data["player"]["direction"]
                self.player.sync_view()
                self.floor_map.mark_visited(*self.player.pos)
                self.party = Party.from_dict(data["party"], demon_data=self.demon_defs)
                self.log_lines.append("Game loaded.")
                # A save with unspent stat points reopens allocation.
                if self.party.pending_points > 0:
                    self.state = "levelup"
                    self.levelup_idx = 0
            return
        self._after_step(moved)

    def _battle_menu(self):
        """Menu for whoever's turn it is: Hero or a recruited demon.

        In the boss battle the Hero's TALK and FLEE always refuse
        (see Battle.talk / Battle.hero_flee), so they are hidden
        rather than shown as dead options. The Battle-level
        refusals stay as a guard for direct callers.
        """
        actor = self.battle.current_actor() if self.battle else "Hero"
        if actor != "Hero":
            return DEMON_MENU
        if self.battle is not None and self.battle.is_boss:
            return [c for c in BATTLE_MENU if c not in ("TALK", "FLEE")]
        return BATTLE_MENU

    def _demon_skill_options(self, demon):
        """Labels for a demon's SKILL submenu, with MP costs."""
        skills = self.battle.demon_skill_options(demon)
        if not skills:
            return ["(no skills)"]
        return [f"{s} ({SKILLS[s]['cost']} MP)" for s in skills]

    def _ally_target_options(self, stat="hp"):
        """Labels for the ally picker: Hero + living demons, with HP
        (heals) or MP (Chakra Drop) shown."""
        if stat == "mp":
            labels = [f"Hero  {self.party.mp}/{self.party.max_mp} MP"]
            for d in self.party.demons:
                if d.is_alive():
                    labels.append(f"{d.name}  {d.mp}/{d.max_mp} MP")
        else:
            labels = [f"Hero  {self.party.hp}/{self.party.max_hp} HP"]
            for d in self.party.demons:
                if d.is_alive():
                    labels.append(f"{d.name}  {d.hp}/{d.max_hp} HP")
        return labels

    def _item_picker_stat(self):
        """HP rows for heal items, MP rows for MP items (Chakra Drop)."""
        info = ITEMS.get(self.pending_item or "", {})
        return "mp" if info.get("mp") else "hp"

    def _handle_battle_key(self, key):
        b = self.battle
        if b is None:
            self.state = "explore"
            return
        if self.battle_intro_t is not None:
            # Encounter intro: enemies are still appearing. Any
            # key skips straight to the command row; the key
            # itself does not also act.
            self.battle_intro_t = None
            return
        if b.state in ("win", "lose", "recruited", "fled"):
            if key in (pygame.K_RETURN, pygame.K_SPACE):
                self._resolve_battle_end()
            return
        actor = b.current_actor()
        is_hero = actor == "Hero"
        if self.submenu is None:
            menu = self._battle_menu()
            # Horizontal command row: Left/Right moves across it;
            # Up/Down cycles the target enemy.
            if key == pygame.K_LEFT:
                self.battle_menu_idx = (self.battle_menu_idx - 1) % len(menu)
            elif key == pygame.K_RIGHT:
                self.battle_menu_idx = (self.battle_menu_idx + 1) % len(menu)
            elif key == pygame.K_UP:
                b.cycle_target(-1)
            elif key == pygame.K_DOWN:
                b.cycle_target(1)
            elif key == pygame.K_RETURN:
                choice = menu[self.battle_menu_idx]
                if is_hero:
                    if choice == "FIGHT":
                        b.hero_attack(b.target_idx)
                    elif choice == "FLEE":
                        b.hero_flee()
                    elif choice in ("SKILL", "TALK", "ITEM", "ANALYZE"):
                        self.submenu = choice.lower()
                        self.sub_idx = 0
                else:
                    if choice == "FIGHT":
                        b.demon_attack(actor, b.target_idx)
                    elif choice == "DEFEND":
                        b.demon_defend(actor)
                    elif choice == "SKILL":
                        self.submenu = "skill"
                        self.sub_idx = 0
                if b.state == "menu":
                    # A new actor's turn: start their menu at the top.
                    self.battle_menu_idx = 0
                self._resolve_battle_end()
            return
        if self.submenu == "analyze":
            # Enemy analysis: a COMP-style scan of the targeted
            # enemy. Inspection only — no turn, no MP. Up/Down
            # retargets through living enemies; Enter/Esc closes.
            if key == pygame.K_UP:
                b.cycle_target(-1)
            elif key == pygame.K_DOWN:
                b.cycle_target(1)
            elif key in (pygame.K_RETURN, pygame.K_ESCAPE):
                self.submenu = None
            return
        # submenu open
        if self.submenu == "skill":
            options = self.party.skills if is_hero else self._demon_skill_options(actor)
        elif self.submenu == "talk":
            options = TALK_MENU
        elif self.submenu == "heal":
            options = self._ally_target_options()
        elif self.submenu == "use_on":
            options = self._ally_target_options(self._item_picker_stat())
        else:
            options = [k for k, v in self.party.items.items() if v > 0] or ["(no items)"]
        if key == pygame.K_UP:
            self.sub_idx = (self.sub_idx - 1) % len(options)
        elif key == pygame.K_DOWN:
            self.sub_idx = (self.sub_idx + 1) % len(options)
        elif key == pygame.K_ESCAPE:
            if self.submenu == "heal":
                # Back to the skill list, on the skill we were picking for.
                self.submenu = "skill"
                self.sub_idx = self.skill_sub_idx
                self.pending_skill = None
            elif self.submenu == "use_on":
                # Back to the item list, on the item we were picking for.
                self.submenu = "item"
                self.sub_idx = self.item_sub_idx
                self.pending_item = None
            else:
                self.submenu = None
        elif key == pygame.K_RETURN:
            choice = options[self.sub_idx]
            if self.submenu == "skill":
                skill = choice if is_hero else choice.split(" ")[0]
                if skill != "(no" and skill_needs_ally_target(skill):
                    # Dia: pick who it heals first.
                    self.pending_skill = skill
                    self.skill_sub_idx = self.sub_idx
                    self.submenu = "heal"
                    self.sub_idx = 0
                    return
                if is_hero:
                    b.hero_skill(choice, b.target_idx)
                elif choice != "(no skills)":
                    b.demon_skill(actor, skill, b.target_idx)
            elif self.submenu == "heal":
                if is_hero:
                    b.hero_skill(self.pending_skill, ally_idx=self.sub_idx)
                else:
                    b.demon_skill(actor, self.pending_skill, ally_idx=self.sub_idx)
                self.pending_skill = None
            elif self.submenu == "talk":
                mapping = {"Be friendly": "friendly", "Offer 20 Macca": "gift", "Threaten": "threaten"}
                b.talk(mapping[choice], b.target_idx)
            elif self.submenu == "use_on":
                b.hero_item(self.pending_item, ally_idx=self.sub_idx)
                self.pending_item = None
            elif self.submenu == "item" and choice != "(no items)":
                if any(d.is_alive() for d in self.party.demons):
                    # Pick who the item is used on first.
                    self.pending_item = choice
                    self.item_sub_idx = self.sub_idx
                    self.submenu = "use_on"
                    self.sub_idx = 0
                    return
                b.hero_item(choice)
            self.submenu = None
            if b.state == "menu":
                self.battle_menu_idx = 0
            self._resolve_battle_end()

    def _handle_fusion_key(self, key):
        demons = [d for d in self.party.demons if d.is_alive()]
        if key == pygame.K_ESCAPE:
            self.state = "explore"
            return
        if key == pygame.K_UP:
            self.fusion_idx = (self.fusion_idx - 1) % len(demons)
        elif key == pygame.K_DOWN:
            self.fusion_idx = (self.fusion_idx + 1) % len(demons)
        elif key == pygame.K_RETURN:
            name = demons[self.fusion_idx].name
            if name in self.fusion_selected:
                self.fusion_selected.remove(name)
            else:
                self.fusion_selected.append(name)
            if len(self.fusion_selected) == 2:
                # No duplicates: fusion must not create a second copy
                # of a species already in the party (Party.fuse also
                # guards this; checking here lets us say why).
                result_name = FUSION_TABLE.get(frozenset(self.fusion_selected))
                if result_name and any(
                        d.name == result_name
                        and d.name not in self.fusion_selected
                        for d in self.party.demons):
                    self.log_lines.append(f"You already have a {result_name}.")
                    self.fusion_selected = []
                    self.state = "explore"
                    return
                result = self.party.fuse(*self.fusion_selected, data=self.demon_defs)
                if result:
                    self.log_lines.append(f"Fusion! {self.fusion_selected[0]} + {self.fusion_selected[1]} = {result.name}!")
                else:
                    self.log_lines.append("Those two demons cannot fuse.")
                self.fusion_selected = []
                self.state = "explore"

    def _handle_heal_key(self, key):
        """Healing spring: Up/Down picks Heal/Leave, Enter confirms,
        Esc leaves. Healing pays heal_cost(Hero level) and fully
        restores the Hero and every recruited demon — including
        demons at 0 HP, who come back. Nothing is charged when the
        party is already full or the player can't afford it."""
        if key == pygame.K_ESCAPE:
            self.state = "explore"
            return
        if key == pygame.K_UP:
            self.heal_idx = (self.heal_idx - 1) % 2
        elif key == pygame.K_DOWN:
            self.heal_idx = (self.heal_idx + 1) % 2
        elif key == pygame.K_RETURN:
            if self.heal_idx == 1:  # Leave
                self.state = "explore"
                return
            cost = heal_cost(self.party.level)
            if self._party_fully_rested():
                self.log_lines.append("The party is already fully rested.")
            elif self.party.macca < cost:
                self.log_lines.append(
                    f"Not enough Macca — the spring costs {cost}.")
            else:
                self.party.macca -= cost
                self.party.hp = self.party.max_hp
                self.party.mp = self.party.max_mp
                for demon in self.party.demons:
                    demon.hp = demon.max_hp
                    demon.mp = demon.max_mp
                self.log_lines.append(
                    f"The spring restores the party. (-{cost} Macca)")
                self.audio.play_sfx("chest")
            self.state = "explore"

    def _party_fully_rested(self):
        """True when the Hero and every recruited demon (dead ones
        count as not rested) are at full HP and MP."""
        if self.party.hp < self.party.max_hp or self.party.mp < self.party.max_mp:
            return False
        return all(d.hp >= d.max_hp and d.mp >= d.max_mp
                   for d in self.party.demons)

    def _handle_levelup_key(self, key):
        """Level-up allocation: Up/Down pick a stat, Enter/Right
        spends a point on it. The screen closes by itself when the
        last point is spent. Esc does nothing — points must be
        spent (and F5/F9 live in the explore branch, so they can't
        fire here either)."""
        if key == pygame.K_UP:
            self.levelup_idx = (self.levelup_idx - 1) % len(STAT_POINT_ORDER)
        elif key == pygame.K_DOWN:
            self.levelup_idx = (self.levelup_idx + 1) % len(STAT_POINT_ORDER)
        elif key in (pygame.K_RETURN, pygame.K_RIGHT):
            self.party.spend_point(STAT_POINT_ORDER[self.levelup_idx])
            if self.party.pending_points <= 0:
                self.state = "explore"

    def _handle_status_key(self, key):
        """Ally status screen: Up/Down picks an ally (wrapping),
        Tab/Esc closes back to explore. DEL on a demon opens a
        release confirmation (ENTER releases it, freeing its party
        slot; ESC cancels). The Hero can't be released."""
        if self.status_confirm_release:
            if key == pygame.K_RETURN:
                released = self.party.release(self.status_idx)
                if released is not None:
                    self.log_lines.append(f"{released.name} was released.")
                self.status_idx = min(self.status_idx,
                                      self.party.ally_count() - 1)
                self.status_confirm_release = False
            elif key in (pygame.K_ESCAPE, pygame.K_TAB):
                self.status_confirm_release = False
            return
        if key in (pygame.K_TAB, pygame.K_ESCAPE):
            self.state = "explore"
            return
        count = self.party.ally_count()
        if key == pygame.K_UP:
            self.status_idx = (self.status_idx - 1) % count
        elif key == pygame.K_DOWN:
            self.status_idx = (self.status_idx + 1) % count
        elif key == pygame.K_DELETE:
            if self.status_idx >= 1:
                self.status_confirm_release = True
            else:
                self.log_lines.append("You can't release the Hero.")

    # -- battle fx (attack animations) ------------------------------------
    # Cosmetic overlay effects only: actions resolve immediately and
    # the player can act while an animation plays. Fx never block
    # input and never change damage, turn order, or state. Each fx is
    # a dict with "kind", "t" (elapsed seconds) and "dur" (seconds).
    def _ally_slot(self, name):
        """Party-grid slot index for an ally name (Hero 0, demons 1+)."""
        if name == "Hero":
            return 0
        for i, d in enumerate(self.party.demons):
            if d.name == name:
                return 1 + i
        return None

    def _grid_slot_rect(self, slot):
        return party_grid_slot_rect(slot, PARTY_GRID_X, PARTY_GRID_Y,
                                    PARTY_GRID_W, PARTY_GRID_H)

    def _spawn_fx(self, event, enemy_pos):
        """Turn one drained battle event into visual fx."""
        kind = event.get("kind")
        if kind == "hit":
            element = event.get("element", "phys")
            color = ELEMENT_COLORS.get(element, WHITE)
            if "target_id" in event:
                # A party member hit an enemy.
                pos = enemy_pos.get(event["target_id"])
                if pos is None:
                    return
                cx, y_bottom, w, h = pos
                weak = event.get("weak", False)
                self.fx.append({"kind": "shake", "target_id": event["target_id"],
                                "t": 0.0, "dur": 0.35})
                self.fx.append({"kind": "flash", "target_id": event["target_id"],
                                "t": 0.0, "dur": 0.15})
                num_color = GOLD if weak else (color if element != "phys" else WHITE)
                # Damage numbers / bursts sit above the sprite too, so
                # clamp them on-screen the same way as the marker:
                # a tall sprite's top can be above y=0.
                sprite_top = y_bottom - h
                self.fx.append({"kind": "number", "layer": "enemy", "x": cx,
                                "y": max(sprite_top + 6, 10), "text": str(event["damage"]),
                                "color": num_color, "size": 30 if weak else 22,
                                "t": 0.0, "dur": 0.55})
                if element == "phys":
                    self.fx.append({"kind": "slash", "element": element,
                                    "cx": cx, "y": max(sprite_top, 0), "w": w, "h": h,
                                    "t": 0.0, "dur": 0.25})
                else:
                    self.fx.append({"kind": "burst", "element": element,
                                    "cx": cx, "cy": max(y_bottom - h // 2, 70),
                                    "color": color, "t": 0.0, "dur": 0.5})
                if weak:
                    self.fx.append({"kind": "layer_shake", "t": 0.0, "dur": 0.3})
                slot = self._ally_slot(event["attacker"])
                if slot is not None:
                    self.fx.append({"kind": "grid_flash", "slot": slot,
                                    "color": GOLD, "t": 0.0, "dur": 0.3})
            else:
                # A living enemy hit an ally: it lunges toward the
                # viewer, the ally's square flashes red, and the
                # damage number rises from that square. A skill cast
                # also bursts with its element's colour over the
                # square (gold, larger number on a weakness).
                attacker_id = event.get("attacker_id")
                if attacker_id is not None:
                    self.fx.append({"kind": "lunge", "target_id": attacker_id,
                                    "t": 0.0, "dur": 0.4})
                slot = event.get("slot")
                if slot is not None:
                    rect = self._grid_slot_rect(slot)
                    self.fx.append({"kind": "grid_flash", "slot": slot,
                                    "color": RED, "t": 0.0, "dur": 0.35})
                    weak = event.get("weak", False)
                    num_color = GOLD if weak else (color if element != "phys" else RED)
                    self.fx.append({"kind": "number", "layer": "grid",
                                    "x": rect.centerx, "y": rect.top - 4,
                                    "text": str(event["damage"]), "color": num_color,
                                    "size": 30 if weak else 22,
                                    "t": 0.0, "dur": 0.55})
                    if element != "phys":
                        self.fx.append({"kind": "burst", "element": element,
                                        "layer": "grid",
                                        "cx": rect.centerx, "cy": rect.centery,
                                        "color": color, "t": 0.0, "dur": 0.5})
        elif kind == "heal":
            slot = event.get("slot")
            if slot is not None:
                rect = self._grid_slot_rect(slot)
                self.fx.append({"kind": "sparkle", "slot": slot, "t": 0.0, "dur": 0.6})
                self.fx.append({"kind": "number", "layer": "grid",
                                "x": rect.centerx, "y": rect.top - 4,
                                "text": f"+{event['amount']}", "color": GREEN,
                                "size": 22, "t": 0.0, "dur": 0.6})
            elif "target_id" in event:
                # An enemy healed a fellow enemy: green +N over its
                # sprite (enemies have no party-grid slot).
                pos = enemy_pos.get(event["target_id"])
                if pos is None:
                    return
                cx, y_bottom, w, h = pos
                self.fx.append({"kind": "number", "layer": "enemy", "x": cx,
                                "y": max(y_bottom - h + 6, 10),
                                "text": f"+{event['amount']}", "color": GREEN,
                                "size": 22, "t": 0.0, "dur": 0.6})
        elif kind == "defend":
            slot = event.get("slot")
            if slot is not None:
                self.fx.append({"kind": "shield", "slot": slot,
                                "t": 0.0, "dur": 0.5})

    def _enemy_fx_offsets(self):
        """Per-enemy (dx, dy, flash_alpha) from active shake/lunge/flash fx."""
        offsets = {}
        for f in self.fx:
            kind = f["kind"]
            if kind not in ("shake", "lunge", "flash"):
                continue
            p = f["t"] / f["dur"] if f["dur"] else 1.0
            dx, dy, alpha = offsets.get(f["target_id"], (0, 0, 0))
            if kind == "shake":
                dx += int(6 * (1 - p) * math.sin(f["t"] * 45))
            elif kind == "lunge":
                dy += int(25 * math.sin(math.pi * p))
            else:  # flash
                alpha = max(alpha, int(180 * (1 - p)))
            offsets[f["target_id"]] = (dx, dy, alpha)
        return offsets

    def _layer_shake_x(self):
        """Horizontal shake of the whole enemy layer (weak hits)."""
        dx = 0
        for f in self.fx:
            if f["kind"] == "layer_shake":
                p = f["t"] / f["dur"] if f["dur"] else 1.0
                dx += int(4 * (1 - p) * math.sin(f["t"] * 55))
        return dx

    @staticmethod
    def _draw_fx_text(surface, text, x, y, color, size, alpha, progress=0.0):
        """Centred text that rises ~20px and fades over its life."""
        font = pygame.font.Font(None, size)
        surf = font.render(str(text), True, color)
        surf.set_alpha(max(0, min(255, int(alpha))))
        surface.blit(surf, (x - surf.get_width() // 2,
                            y - int(20 * progress)))

    def _draw_enemy_fx(self, surface):
        """Slash / elemental burst / damage numbers over the enemies."""
        for f in self.fx:
            kind = f["kind"]
            p = f["t"] / f["dur"] if f["dur"] else 1.0
            if kind == "number" and f.get("layer") == "enemy":
                alpha = 255 if p < 0.3 else int(255 * (1 - (p - 0.3) / 0.7))
                self._draw_fx_text(surface, f["text"], f["x"], f["y"],
                                   f["color"], f["size"], alpha, progress=p)
            elif kind == "slash":
                w, h = f["w"], f["h"]
                overlay = pygame.Surface((w, h), pygame.SRCALPHA)
                pygame.draw.line(overlay, (255, 255, 255), (0, int(h * 0.15)),
                                 (w, int(h * 0.85)), 6)
                pygame.draw.line(overlay, (255, 255, 255), (int(w * 0.25), 0),
                                 (w, int(h * 0.6)), 3)
                overlay.set_alpha(int(255 * (1 - p)))
                surface.blit(overlay, (f["cx"] - w // 2, f["y"]))
            elif kind == "burst" and f.get("layer") != "grid":
                self._draw_burst(surface, f, p)

    @staticmethod
    def _draw_burst(surface, f, p):
        """Elemental burst: an expanding ring with six sparks."""
        size = 170
        overlay = pygame.Surface((size, size), pygame.SRCALPHA)
        cx = cy = size // 2
        pygame.draw.circle(overlay, f["color"], (cx, cy),
                           int(12 + 60 * p), 3)
        for i in range(6):
            ang = math.radians(i * 60 + 15)
            r = 20 + 55 * p
            px = int(cx + r * math.cos(ang))
            py = int(cy + r * math.sin(ang))
            pygame.draw.circle(overlay, f["color"], (px, py), 4)
        overlay.set_alpha(int(255 * (1 - p)))
        surface.blit(overlay, (f["cx"] - size // 2, f["cy"] - size // 2))

    def _draw_grid_fx(self, surface):
        """Flashes, sparkles, shields and numbers over the party grid."""
        for f in self.fx:
            kind = f["kind"]
            p = f["t"] / f["dur"] if f["dur"] else 1.0
            if kind == "number" and f.get("layer") == "grid":
                alpha = 255 if p < 0.3 else int(255 * (1 - (p - 0.3) / 0.7))
                self._draw_fx_text(surface, f["text"], f["x"], f["y"],
                                   f["color"], f["size"], alpha, progress=p)
            elif kind == "grid_flash":
                rect = self._grid_slot_rect(f["slot"])
                overlay = pygame.Surface(rect.size, pygame.SRCALPHA)
                overlay.fill((*f["color"], int(150 * (1 - p))))
                surface.blit(overlay, rect)
            elif kind == "sparkle":
                rect = self._grid_slot_rect(f["slot"])
                overlay = pygame.Surface(rect.size, pygame.SRCALPHA)
                cx, cy = rect.w // 2, rect.h // 2
                rise = int(16 * p)
                for ox, oy in ((-28, -8), (0, -18), (28, -4), (-8, 8)):
                    x, y = cx + ox, cy + oy - rise
                    pygame.draw.line(overlay, GREEN, (x - 5, y), (x + 5, y), 2)
                    pygame.draw.line(overlay, GREEN, (x, y - 5), (x, y + 5), 2)
                overlay.set_alpha(int(255 * (1 - p)))
                surface.blit(overlay, rect)
            elif kind == "shield":
                rect = self._grid_slot_rect(f["slot"])
                overlay = pygame.Surface(rect.size, pygame.SRCALPHA)
                cx, cy = rect.w // 2, rect.h // 2
                radius = int(12 + (rect.w // 2 - 12) * p)
                pygame.draw.circle(overlay, (120, 180, 255), (cx, cy),
                                   max(1, radius), 3)
                overlay.set_alpha(int(255 * (1 - p)))
                surface.blit(overlay, rect)
            elif kind == "burst":
                # An enemy skill cast bursting over an ally's square
                # (drawn here so the opaque grid doesn't cover it).
                self._draw_burst(surface, f, p)

    # -- rendering --------------------------------------------------------
    def _draw_markers(self, surface):
        """Draw chest/stairs/healing-spring billboards over the raycast view.

        `surface` is the view subsurface the raycaster just drew, so
        its z-buffer still describes this exact frame. Each marker is
        rendered to a small temp surface, then blitted in 2px strips,
        skipping strips where a wall is closer than the marker — so a
        marker half-hidden behind a corner is clipped by the wall,
        never drawn over it."""
        vw, vh = surface.get_size()
        markers = visible_markers(self.floor_map, self.player, vw, vh,
                                  self.raycaster.zbuffer)
        zbuf = self.raycaster.zbuffer
        for m in markers:  # far to near
            w, h = m["w"], m["h"]
            shade = max(0.25, min(1.0, 1.4 / (m["dist"] + 0.4)))
            tmp = pygame.Surface((w, h), pygame.SRCALPHA)
            if m["kind"] == "chest":
                _draw_chest_marker(tmp, w, h, shade)
            elif m["kind"] == "heal":
                _draw_heal_marker(tmp, w, h, shade)
            else:
                _draw_stairs_marker(tmp, w, h, shade, up=m["kind"] == "stairs_up")
            x0 = int(m["cx"] - w / 2)
            y0 = m["bottom"] - h
            for sx in range(0, w, 2):
                screen_x = x0 + sx
                if screen_x < 0 or screen_x >= vw:
                    continue
                col = min(len(zbuf) - 1, screen_x // 2) if zbuf else None
                if col is not None and zbuf[col] < m["dist"] - 0.2:
                    continue  # wall in front of this strip
                strip_w = min(2, w - sx)
                surface.blit(tmp, (screen_x, y0),
                             pygame.Rect(sx, 0, strip_w, h))

    def render(self, surface):
        surface.fill((0, 0, 0))
        if self.state == "title":
            draw_text(surface, "SHIN MEGAMI TENSEI", 240, 140, GOLD, 48)
            draw_text(surface, "— style dungeon crawler —", 320, 200, CYAN, 24)
            draw_text(surface, "A fan-made tribute. Not affiliated with Atlus.", 300, 230, (150, 150, 170), 18)
            draw_text(surface, "Press ENTER to enter the dungeon", 300, 300, WHITE, 24)
            draw_text(surface, "WASD move / turn  Q,E strafe  M map  F fusion  TAB status  F5/5 save", 240, 340, WHITE, 20)
            draw_text(surface, "Talk to demons. Recruit them. Fuse them. Beat the Minotaur.", 220, 370, WHITE, 20)
            return
        if self.state in ("win", "gameover"):
            msg = "YOU CONQUERED THE DUNGEON!" if self.state == "win" else "GAME OVER"
            draw_text(surface, msg, 280, 200, GOLD if self.state == "win" else RED, 36)
            draw_text(surface, "Press R to restart", 380, 260, WHITE, 22)
            return
        if self.state == "battle":
            self._render_battle(surface)
            return
        if self.state == "fusion":
            draw_panel(surface, pygame.Rect(200, 100, 560, 340))
            draw_text(surface, "DEMON FUSION — pick two demons", 240, 120, GOLD, 24)
            draw_menu(surface, [f"{d.name}  Lv.{d.level}  HP {d.hp}/{d.max_hp}"
                                for d in self.party.demons if d.is_alive()],
                      self.fusion_idx, 240, 170)
            draw_text(surface, f"Selected: {', '.join(self.fusion_selected) or '—'}", 240, 380, CYAN, 20)
            draw_text(surface, "ENTER select  ESC cancel", 240, 410, WHITE, 18)
            return
        # explore
        view = pygame.Rect(0, 0, SCREEN_W, 380)
        sub = surface.subsurface(view)
        self.raycaster.render(sub, self.floor_map, self.player)
        self._draw_markers(sub)
        draw_status(surface, self.party, self.player, self.floor_index, x=8, y=388, w=560)
        # Log in the bottom-right panel.
        draw_panel(surface, pygame.Rect(580, 388, 372, 130))
        for i, line in enumerate(self.log_lines[-5:]):
            draw_text(surface, line, 590, 396 + i * 26, WHITE, 17)
        draw_text(surface, "WASD move  Q/E strafe  M map  F fusion  TAB status  F5/5 save", 580, 522, DIM, 16)
        if self.show_map:
            draw_automap(surface, self.floor_map, self.player, x=620, y=20)
        if self.state == "levelup":
            # Allocation panel over the dungeon view; the explore
            # rendering above stays as the backdrop.
            draw_levelup(surface, self.party, self.levelup_idx, x=240, y=90, w=480)
        if self.state == "status":
            # Ally status screen over the dungeon view, same backdrop.
            draw_status_screen(surface, self.party, self.status_idx,
                               x=60, y=40, w=840, h=420,
                               confirm_release=self.status_confirm_release)
        if self.state == "heal":
            # Healing-spring menu over the dungeon view, same backdrop.
            draw_heal_menu(surface, self.party,
                           heal_cost(self.party.level), self.heal_idx,
                           x=240, y=90, w=480)

    def _render_battle(self, surface):
        # Layout (960x540): enemies 0..~220, command row 228..258,
        # prompt bar 262..288, log/submenu 290..420, party grid 422..538.
        # The battle happens *inside* the dungeon: the raycast view is
        # rendered behind the enemies (frozen — Game.update only
        # advances transitions in explore), and the opaque battle UI
        # covers the lower part of it. No separate battle scene.
        view = pygame.Rect(0, 0, SCREEN_W, 380)
        sub = surface.subsurface(view)
        self.raycaster.render(sub, self.floor_map, self.player)
        self._draw_markers(sub)
        b = self.battle
        if b:
            intro_scale, intro_alpha = self._intro_transform()
            intro_active = self.battle_intro_t is not None
            living = [e for e in b.enemies if e.is_alive()]
            # Centre the group, so one enemy stands in the middle
            # instead of off to the left; each sprite is bottom-anchored
            # at y=198, so tall / wide / scaled sprites all stand on
            # the same ground line instead of floating or squashing.
            slot_w = 200
            group_w = len(living) * slot_w
            start_x = (surface.get_width() - group_w) // 2
            target = b._target() if living else None
            # Current-frame enemy positions, for fx spawning. A target
            # that just died is not in here, so fall back to last
            # frame's positions for it. Drain BEFORE rebuilding the
            # stored positions, so dying targets still resolve.
            cur_pos = {}
            for i, enemy in enumerate(living):
                info = self.assets.demon_sprite_info(enemy)
                # Base 160px, times the demon's sprite_scale (demons.json).
                # The 128x128 canvas already preserves the art's aspect
                # ratio, so scaling it uniformly cannot stretch it.
                w = max(1, int(160 * info["scale"] * intro_scale))
                h = max(1, int(160 * info["scale"] * intro_scale))
                cx = start_x + i * slot_w + slot_w // 2
                cur_pos[id(enemy)] = (cx, 198 + info["offset_y"], w, h)
            enemy_pos = dict(self._enemy_screen_pos)
            enemy_pos.update(cur_pos)
            for event in b.drain_events():
                self._spawn_fx(event, enemy_pos)
            offsets = self._enemy_fx_offsets()
            layer_dx = self._layer_shake_x()
            self._enemy_screen_pos = cur_pos
            for i, enemy in enumerate(living):
                info = self.assets.demon_sprite_info(enemy)
                sprite = info["surface"]
                w = max(1, int(160 * info["scale"] * intro_scale))
                h = max(1, int(160 * info["scale"] * intro_scale))
                scaled = pygame.transform.scale(sprite, (w, h))
                if intro_alpha < 255:
                    scaled.set_alpha(intro_alpha)
                cx, y_bottom, _, _ = cur_pos[id(enemy)]
                dx, dy, flash_alpha = offsets.get(id(enemy), (0, 0, 0))
                draw_cx = cx + layer_dx + dx
                x = draw_cx - w // 2
                y = y_bottom - h + dy
                surface.blit(scaled, (x, y))
                # Gold marker for the selected target — above it
                # normally, or at its side when the sprite is too
                # tall for a marker above it (see
                # target_marker_points). Drawn after the sprite, so
                # it stays visible on top of it.
                if enemy is target and not intro_active:
                    pygame.draw.polygon(surface, GOLD,
                                        target_marker_points(draw_cx, y, w))
                if flash_alpha > 0:
                    flash = pygame.Surface((w, h), pygame.SRCALPHA)
                    flash.fill((255, 255, 255, flash_alpha))
                    surface.blit(flash, (x, y))
                if not intro_active:
                    label = f"{enemy.name}  HP {enemy.hp}/{enemy.max_hp}"
                    draw_text(surface, label, draw_cx - len(label) * 5, 204, WHITE, 20)
            self._draw_enemy_fx(surface)
            ended = b.state in ("win", "lose", "recruited", "fled")
            # Prompt bar: what to do / outcome. Hidden during the
            # encounter intro — it appears with the command row
            # once the enemies have finished appearing.
            if not intro_active:
                draw_panel(surface, pygame.Rect(8, 262, 944, 26))
            if ended:
                draw_text(surface, "Press ENTER to continue", 16, 266, GOLD, 18)
            elif not intro_active:
                actor = b.current_actor()
                if self.submenu == "heal":
                    prompt = f"Heal whom with {self.pending_skill}?"
                elif self.submenu == "use_on":
                    prompt = f"Use {self.pending_item} on whom?"
                elif self.submenu == "analyze":
                    prompt = "Enemy analysis"
                elif actor == "Hero":
                    prompt = "What will you do?"
                else:
                    guard = " [GUARDING]" if getattr(actor, "guarding", False) else ""
                    prompt = f"{actor.name}'s turn — what will you do?{guard}"
                draw_text(surface, prompt, 16, 266, WHITE, 18)
                if target is not None and self.submenu not in ("heal", "use_on"):
                    draw_text(surface, f"Target: {target.name}  (Up/Down to change)",
                              640, 267, CYAN, 16)
            if not ended:
                # Horizontal command row (Left/Right), then either the
                # log or an open submenu in the band below it. The
                # command row is hidden during the encounter intro;
                # the log still shows.
                if not intro_active:
                    draw_command_row(surface, self._battle_menu(), self.battle_menu_idx,
                                     8, 228, 944, h=30)
                if self.submenu == "analyze":
                    draw_enemy_info(surface, b.enemy_info(), 8, 290, 460)
                elif self.submenu:
                    if self.submenu == "skill":
                        actor = b.current_actor()
                        options = self.party.skills if actor == "Hero" else self._demon_skill_options(actor)
                    elif self.submenu == "talk":
                        options = TALK_MENU
                    elif self.submenu == "heal":
                        options = self._ally_target_options()
                    elif self.submenu == "use_on":
                        options = self._ally_target_options(self._item_picker_stat())
                    else:
                        options = [k for k, v in self.party.items.items() if v > 0] or ["(no items)"]
                    draw_panel(surface, pygame.Rect(8, 290, 340, 130))
                    # Six ally-picker rows (Hero + 5 demons) need a
                    # smaller font to stay inside the 130px panel.
                    draw_menu(surface, options, self.sub_idx, 24, 298,
                              size=19 if len(options) <= 5 else 15)
                else:
                    draw_log(surface, b.log, x=8, y=290, w=944)
            # Party grid across the bottom, current actor highlighted.
            draw_party_grid(surface, self.party, PARTY_GRID_X, PARTY_GRID_Y,
                            PARTY_GRID_W, slot_h=PARTY_GRID_H,
                            highlight_name=b.current_actor_name() if b.state == "menu" else None)
            self._draw_grid_fx(surface)

    def _intro_transform(self):
        """(scale, alpha) for enemies during the encounter intro.

        Enemies grow from 0.3x and fade in over INTRO_DURATION
        seconds with an ease-out curve. (1.0, 255) when no intro
        is running, so normal rendering is unchanged."""
        if self.battle_intro_t is None:
            return 1.0, 255
        p = min(1.0, self.battle_intro_t / INTRO_DURATION)
        eased = 1.0 - (1.0 - p) ** 2  # ease-out
        return 0.3 + 0.7 * eased, int(255 * eased)

    def update(self, dt):
        """Advance battle fx and the encounter intro (in every
        state) and view transitions (turn/step sweep, explore
        only) by dt seconds."""
        for f in self.fx:
            f["t"] += dt
        self.fx = [f for f in self.fx if f["t"] < f["dur"]]
        if self.battle_intro_t is not None:
            self.battle_intro_t += dt
            if self.battle_intro_t >= INTRO_DURATION:
                self.battle_intro_t = None
        if self.state == "explore":
            self.player.update(dt)

    # -- main loop ---------------------------------------------------------
    def handle_event(self, event):
        """Dispatch one pygame event; return False to quit.

        Browsers auto-repeat held keys (desktop pygame does not), so
        in the browser build a slightly-long press of M/Tab/Enter
        would otherwise toggle twice or double-confirm. A repeated
        KEYDOWN for a key that is still physically held is therefore
        ignored, except for REPEATABLE_KEYS (movement/menu scroll),
        where holding the key is meant to keep acting."""
        if event.type == pygame.QUIT:
            return False
        if event.type == pygame.KEYUP:
            self._held_keys.discard(event.key)
            return True
        if event.type != pygame.KEYDOWN:
            return True
        if event.key in self._held_keys and event.key not in REPEATABLE_KEYS:
            return True  # auto-repeat of a held key: act once per press
        self._held_keys.add(event.key)
        if event.key == pygame.K_ESCAPE and self.state == "explore":
            return False
        self.handle_key(event.key)
        return True

    async def run(self):
        pygame.init()
        self.screen = pygame.display.set_mode((SCREEN_W, SCREEN_H))
        pygame.display.set_caption("SMT-style Dungeon Crawler")
        self.clock = pygame.time.Clock()
        running = True
        while running:
            dt = self.clock.tick(30) / 1000.0
            for event in pygame.event.get():
                if not self.handle_event(event):
                    running = False
            # Forget keys no longer physically held (focus lost
            # mid-hold means no KEYUP ever arrives for them).
            pressed = pygame.key.get_pressed()
            self._held_keys = {k for k in self._held_keys if pressed[k]}
            self.update(dt)
            self.render(self.screen)
            pygame.display.flip()
            # Yield to the event loop once per frame. On desktop this is
            # a no-op; in the browser (pygbag/WebAssembly) it hands
            # control back so the page stays responsive.
            await asyncio.sleep(0)
        pygame.quit()
