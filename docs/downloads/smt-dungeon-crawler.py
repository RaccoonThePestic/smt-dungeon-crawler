#!/usr/bin/env python3
"""Shin Megami Tensei-style first-person dungeon crawler — SINGLE FILE.

A fan-made tribute. Not affiliated with Atlus.

Run:
    pip install pygame
    python smt-dungeon-crawler.py

Everything is in this one file: raycast first-person exploration,
turn-based battles, demon negotiation / recruitment, fusion, 3 floors
and a Minotaur boss. Demon data, floor maps, fusion recipes and
encounter tables are embedded below, and the starter music + SFX are
synthesised at runtime in memory (no audio files needed).

Your own assets still take priority: if an `assets/` folder sits next
to this file, it is used instead of the embedded defaults:
  assets/data/demons.json        demon definitions (overrides builtins)
  assets/maps/floor1.json ...    floor maps
  assets/textures/walls|floors/*.png
  assets/sprites/demons/*.png    (fitted, not stretched — see below)
  assets/audio/music/dungeon.ogg music (else synthesised loop)
  assets/audio/sfx/*.wav         SFX (else synthesised)

Import an enemy sprite without the separate tool:
    python smt-dungeon-crawler.py --import-sprite my_pixie.png --demon Pixie
    python smt-dungeon-crawler.py --import-sprite goblin.png --new --floor 3 --level 4 --hp 40
    python smt-dungeon-crawler.py --import-sprite my_art.png --check
    python smt-dungeon-crawler.py --check-assets
    python smt-dungeon-crawler.py --list-assets

Controls (explore): W/S forward/back, A/D turn 90 deg, Q/E strafe,
M automap, F fusion, F5/5 save, F9/9 load, Esc quit.
Controls (battle): Up/Down choose, Enter confirm, Esc back.
R restarts after win / game over.
"""

# /// script
# dependencies = ["!PIL", "!pillow"]
# ///
# (pygbag: never install Pillow for the browser build. The game only
# uses PIL in the desktop sprite-import CLI, which the browser never
# runs — and installing Pillow's WebAssembly wheel breaks SDL video
# initialisation there. Desktop runs ignore this block entirely.)

# =====================================================================
# SECTION 0 — imports, paths, embedded data
# =====================================================================
from __future__ import annotations

import argparse
import asyncio
import copy
import io
import json
import logging
import math
import os
import random
import re
import shutil
import struct
import sys
import tempfile

import pygame

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
SAVE_PATH = os.path.join(BASE_DIR, "save.json")

# Embedded copies of assets/data/demons.json (the 3 custom entries;
# the full builtin roster lives in BUILTIN_DEMONS below).
EMBEDDED_DEMON_JSON = {'Jack Frost': {'attack': 11, 'color': [190, 225, 255], 'defense': 6, 'exp': 26, 'hp': 42, 'level': 4, 'macca': 35, 'mp': 22, 'resist': ['ice'], 'skills': ['Bufu', 'Dia'], 'sprite': 'jack_frost.png', 'talk': 'Hee-ho! Jack Frost is here, ho!', 'weak': ['fire']}, 'Ukobach': {'attack': 13, 'color': [240, 105, 35], 'defense': 6, 'exp': 35, 'hp': 48, 'level': 5, 'macca': 40, 'mp': 15, 'resist': ['fire'], 'skills': ['Agi'], 'sprite': 'ukobach.png', 'talk': 'Hee! Ukobach keeps the fire burning!', 'weak': ['ice']}, 'Pixie': {'attack': 8, 'color': [255, 170, 220], 'defense': 4, 'exp': 14, 'hp': 28, 'level': 2, 'macca': 22, 'mp': 18, 'resist': ['elec'], 'skills': ['Dia', 'Zio'], 'sprite': 'pixie.png', 'talk': "Hee-hee! I'm Pixie, fairy of the forest!", 'weak': ['fire']}}

# Embedded copies of assets/maps/floor1-3.json.
EMBEDDED_MAPS = [{'name': 'Floor 1', 'grid': ['##############', '#S..H#......##', '#....#..C...##', '#.##...##...##', '#.#....#....##', '#.#.##.#.##.##', '#...#..#....##', '##..#..###..##', '#...#......C##', '#.#####.##..##', '#.....#...#.##', '#.C...#...#.##', '#.....#..D..##', '##############'], 'chests': [{'x': 8, 'y': 2, 'item': 'Medicine'}, {'x': 11, 'y': 8, 'item': 'Life Stone'}, {'x': 2, 'y': 11, 'item': 'Macca x80'}]}, {'name': 'Floor 2', 'grid': ['##############', '#S..#....#...#', '#...#..#.#.C.#', '#.###..#.#...#', '#.....#...#..#', '#.##..#.###..#', '#.#...#.#....#', '#.#.###.#.##.#', '#...#...#....#', '###.#.###.##.#', '#C..#.....#..#', '#.###.##..#..#', '#....#...#D..#', '##############'], 'chests': [{'x': 11, 'y': 2, 'item': 'Chakra Drop'}, {'x': 1, 'y': 10, 'item': 'Bead'}]}, {'name': 'Floor 3', 'grid': ['##############', '#S...#......##', '#.##.#..##..##', '#....#..#..C##', '##.###..#...##', '#....#..##..##', '#.##...#...###', '#.#.##.#.#..##', '#.#....#.#..##', '#.######.#.###', '#C....#..#..##', '#.##..#..#B.##', '#....#...#..##', '##############'], 'chests': [{'x': 11, 'y': 3, 'item': 'Bead'}, {'x': 1, 'y': 10, 'item': 'Life Stone'}]}]

# =====================================================================
# SECTION 1 — synthesised starter audio (runtime, in memory)
# =====================================================================
# Reuses tools/generate_starter_audio.py: standard-library sine waves,
# written as WAV bytes into a BytesIO and handed to pygame.mixer.
# No audio files are needed to run; files next to this script win.

_AUDIO_SR = 22050


def _audio_midi(m):
    return 440.0 * 2.0 ** ((m - 69) / 12.0)


def _audio_add(buf, start, freq, dur, vol, harmonics=((1, 1.0), (2, 0.35), (3, 0.12))):
    n0 = int(start * _AUDIO_SR)
    n = int(dur * _AUDIO_SR)
    for i in range(n):
        t = i / _AUDIO_SR
        env = math.exp(-3.0 * t / dur) * min(1.0, i / (0.01 * _AUDIO_SR))
        s = sum(a * math.sin(2.0 * math.pi * f * freq * t) for f, a in harmonics)
        idx = n0 + i
        if idx < len(buf):
            buf[idx] += vol * env * s


def _audio_wav_bytes(buf):
    peak = max((abs(x) for x in buf), default=0.0) or 1.0
    scale = 0.85 / peak
    pcm = b"".join(struct.pack("<h", int(max(-1.0, min(1.0, x * scale)) * 32767)) for x in buf)
    # Minimal RIFF/WAVE header (mono, 16-bit PCM), written by hand so
    # the game does not need the stdlib `wave` module: it is missing
    # from pygbag's WebAssembly Python build (the browser version
    # would otherwise try to install an unrelated PyPI package of the
    # same name). Output is byte-identical to what `wave` wrote.
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + len(pcm), b"WAVE",
        b"fmt ", 16, 1, 1, _AUDIO_SR, _AUDIO_SR * 2, 2, 16,
        b"data", len(pcm),
    )
    return io.BytesIO(header + pcm)


def _synth_dungeon_theme():
    """32 s seamless loop: A-minor drone + slow pad chords + arpeggio."""
    dur = 32.0
    buf = [0.0] * int(dur * _AUDIO_SR)
    chords = [
        [57, 60, 64], [57, 60, 64], [53, 57, 60], [53, 57, 60],
        [48, 55, 60], [55, 59, 62], [50, 57, 62], [52, 56, 59],
    ]
    for bar, chord in enumerate(chords):
        t0 = bar * 4.0
        _audio_add(buf, t0, _audio_midi(chord[0] - 24), 4.0, 0.30, harmonics=((1, 1.0), (2, 0.2)))
        for note in chord:
            _audio_add(buf, t0, _audio_midi(note - 12), 4.0, 0.16)
        for beat in range(4):
            note = chord[beat % len(chord)] + 12
            _audio_add(buf, t0 + beat, _audio_midi(note), 1.2, 0.10)
    fade = int(0.1 * _AUDIO_SR)
    for i in range(fade):
        buf[i] *= i / fade
        buf[-1 - i] *= i / fade
    return _audio_wav_bytes(buf)


def _synth_chest_sfx():
    buf = [0.0] * int(1.4 * _AUDIO_SR)
    for i, note in enumerate([72, 76, 79, 84]):
        _audio_add(buf, i * 0.12, _audio_midi(note), 0.9, 0.35)
    return _audio_wav_bytes(buf)


def _synth_encounter_sfx():
    buf = [0.0] * int(1.6 * _AUDIO_SR)
    _audio_add(buf, 0.0, _audio_midi(45), 1.4, 0.40, harmonics=((1, 1.0), (2, 0.5), (3, 0.2)))
    _audio_add(buf, 0.0, _audio_midi(46), 1.4, 0.35, harmonics=((1, 1.0), (2, 0.4)))
    _audio_add(buf, 0.05, _audio_midi(69), 0.5, 0.12)
    return _audio_wav_bytes(buf)


_SYNTH_MUSIC = {"dungeon": _synth_dungeon_theme}
_SYNTH_SFX = {"chest": _synth_chest_sfx, "encounter": _synth_encounter_sfx}



# =====================================================================
# SECTION 2 — UI helpers (text, panels, menus, automap, status)
# =====================================================================
"""UI helpers: text, panels, menus, automap, status panel."""
import pygame

WHITE = (235, 235, 245)
CYAN = (120, 220, 255)
GOLD = (255, 210, 90)
RED = (255, 90, 90)
GREEN = (120, 230, 140)
DIM = (150, 150, 170)
PANEL = (16, 14, 32)
PANEL_BORDER = (90, 80, 140)


def draw_text(surface, text, x, y, color=WHITE, size=20, font=None):
    font = font or pygame.font.Font(None, size)
    surface.blit(font.render(str(text), True, color), (x, y))


def draw_panel(surface, rect, color=PANEL, border=PANEL_BORDER):
    pygame.draw.rect(surface, color, rect)
    pygame.draw.rect(surface, border, rect, 2)


def draw_menu(surface, items, selected, x, y, size=22):
    for i, item in enumerate(items):
        color = GOLD if i == selected else WHITE
        prefix = "> " if i == selected else "  "
        draw_text(surface, prefix + item, x, y + i * (size + 6), color, size)


PARTY_SLOTS = 6  # Hero + up to 5 demons, a 3x2 grid

HP_BAR_BG = (70, 12, 16)
HP_BAR_FILL = (255, 80, 40)
MP_BAR_BG = (12, 18, 70)
MP_BAR_FILL = (70, 130, 255)
SLOT_FILL = (20, 18, 38)
SLOT_EDGE = (110, 100, 165)
SLOT_EDGE_HI = (170, 158, 215)
EMPTY_GREY = (120, 120, 140)


def _clamp_ratio(value, maximum):
    if not maximum:
        return 0.0
    return max(0.0, min(1.0, value / maximum))


def _member_dict(name, hp, max_hp, mp, max_mp, color):
    return {"name": name, "hp": hp, "max_hp": max_hp,
            "mp": mp, "max_mp": max_mp, "color": tuple(color)}


def party_slots(party):
    """6 party slots: the Hero first, then recruited demons in order,
    then None for each unoccupied slot. Pure helper (no drawing)."""
    slots = [_member_dict(getattr(party, "hero_name", "Hero"),
                          party.hp, party.max_hp, party.mp, party.max_mp, GOLD)]
    for demon in party.demons:
        slots.append(_member_dict(demon.name, demon.hp, demon.max_hp,
                                  demon.mp, demon.max_mp, demon.color))
    while len(slots) < PARTY_SLOTS:
        slots.append(None)
    return slots[:PARTY_SLOTS]


def _draw_bar(surface, x, y, w, h, ratio, bg, fill, label, value, size=14):
    pygame.draw.rect(surface, bg, (x, y, w, h))
    pygame.draw.rect(surface, fill, (x, y, max(0, int(w * ratio)), h))
    draw_text(surface, label, x + 3, y, WHITE, size)
    font = pygame.font.Font(None, size)
    text = font.render(str(value), True, WHITE)
    surface.blit(text, (x + w - text.get_width() - 3, y))


def party_grid_slot_rect(index, x, y, w, slot_h=62):
    """Screen rect of one party-grid square (same geometry as
    draw_party_grid): 3 columns, 6px gaps, slot index 0..5."""
    gap = 6
    slot_w = (w - 2 * gap) // 3
    return pygame.Rect(x + (index % 3) * (slot_w + gap),
                       y + (index // 3) * (slot_h + gap),
                       slot_w, slot_h)


def draw_party_grid(surface, party, x, y, w, slot_h=62, highlight_name=None):
    """3x2 grid of party squares: name + HP/MP bars per member,
    EMPTY for unoccupied slots. The current actor's square (by name)
    gets a gold border."""
    slots = party_slots(party)
    gap = 6
    slot_w = (w - 2 * gap) // 3
    font = pygame.font.Font(None, 18)
    for i, member in enumerate(slots):
        rect = party_grid_slot_rect(i, x, y, w, slot_h)
        sx, sy = rect.x, rect.y
        pygame.draw.rect(surface, SLOT_FILL, rect)
        # Bevel: light top/left edge, darker border elsewhere.
        pygame.draw.line(surface, SLOT_EDGE_HI, (sx, sy), (sx + slot_w - 1, sy))
        pygame.draw.line(surface, SLOT_EDGE_HI, (sx, sy), (sx, sy + slot_h - 1))
        pygame.draw.rect(surface, SLOT_EDGE, rect, 1)
        if member is None:
            text = font.render("EMPTY", True, EMPTY_GREY)
            surface.blit(text, (sx + (slot_w - text.get_width()) // 2,
                                sy + (slot_h - text.get_height()) // 2))
            continue
        if member["name"] == highlight_name:
            pygame.draw.rect(surface, GOLD, rect, 3)
        color = member["color"]
        pygame.draw.rect(surface, color, (sx + 8, sy + 8, 10, 10))
        max_chars = max(1, (slot_w - 26) // 9)
        name = member["name"][:max_chars]
        draw_text(surface, name, sx + 22, sy + 5, WHITE, 18)
        bar_x, bar_w = sx + 8, slot_w - 16
        _draw_bar(surface, bar_x, sy + 26, bar_w, 11,
                  _clamp_ratio(member["hp"], member["max_hp"]),
                  HP_BAR_BG, HP_BAR_FILL, "HP",
                  f"{member['hp']}/{member['max_hp']}")
        _draw_bar(surface, bar_x, sy + 41, bar_w, 11,
                  _clamp_ratio(member["mp"], member["max_mp"]),
                  MP_BAR_BG, MP_BAR_FILL, "MP",
                  f"{member['mp']}/{member['max_mp']}")


def draw_command_row(surface, items, selected, x, y, w, h=30, size=20):
    """Horizontal row of boxed command buttons (FIGHT / SKILL / ...).
    The selected button gets a gold border and gold text."""
    gap = 6
    n = max(1, len(items))
    bw = (w - gap * (n - 1)) // n
    font = pygame.font.Font(None, size)
    for i, item in enumerate(items):
        bx = x + i * (bw + gap)
        rect = pygame.Rect(bx, y, bw, h)
        pygame.draw.rect(surface, (24, 20, 44), rect)
        is_sel = i == selected
        pygame.draw.rect(surface, GOLD if is_sel else PANEL_BORDER, rect, 3 if is_sel else 2)
        text = font.render(str(item), True, GOLD if is_sel else WHITE)
        surface.blit(text, (bx + (bw - text.get_width()) // 2,
                            y + (h - text.get_height()) // 2))


def draw_status(surface, party, player, floor_index, x=8, y=8, w=300):
    """Party grid plus a compact one-line info strip below it.
    Total height is 2 * 62 + 6 (grid) + 4 + ~20 (info) = ~154."""
    draw_party_grid(surface, party, x, y, w, slot_h=62)
    items = ", ".join(f"{k} x{v}" for k, v in party.items.items() if v > 0) or "No items"
    info = (f"Lv.{party.level}  EXP {party.exp}  Macca {party.macca}  "
            f"Floor {floor_index + 1}  {player.facing_name} ({player.x},{player.y})  "
            f"Steps {player.steps}  {items}")
    font = pygame.font.Font(None, 16)
    if font.size(info)[0] > w:
        info = (f"Lv.{party.level}  EXP {party.exp}  Macca {party.macca}  "
                f"Floor {floor_index + 1}  {player.facing_name} ({player.x},{player.y})  "
                f"Steps {player.steps}")
    draw_text(surface, info, x, y + 2 * 62 + 6 + 4, CYAN, 16)


def draw_automap(surface, floor_map, player, x=560, y=8, cell=14):
    w, h = floor_map.w * cell + 16, floor_map.h * cell + 16
    draw_panel(surface, pygame.Rect(x, y, w, h + 22))
    draw_text(surface, "AUTOMAP  (M to close)", x + 8, y + 4, CYAN, 16)
    map_wall = floor_palette(floor_map.floor_index)["map_wall"]
    for ty in range(floor_map.h):
        for tx in range(floor_map.w):
            # Fog of war: only tiles the player has stepped on (or
            # next to) are drawn; the rest stay blank panel.
            if not floor_map.is_revealed(tx, ty):
                continue
            tile = floor_map.tile_at(tx, ty)
            if tile == "#":
                color = map_wall
            elif tile == "D":
                color = GOLD
            elif tile == "B":
                color = RED
            elif tile == "C":
                color = (90, 200, 120)
            elif tile == "H":
                color = (40, 170, 80)
            else:
                color = (40, 36, 60)
            cell_x, cell_y = x + 8 + tx * cell, y + 26 + ty * cell
            pygame.draw.rect(surface, color, (cell_x, cell_y, cell - 1, cell - 1))
            if tile == "H":
                # Healing spring: a white '+' on the green cell, so it
                # reads differently from a chest at a glance.
                cx, cy = cell_x + cell // 2, cell_y + cell // 2
                pygame.draw.line(surface, WHITE, (cx - 3, cy), (cx + 3, cy), 2)
                pygame.draw.line(surface, WHITE, (cx, cy - 3), (cx, cy + 3), 2)
    # Player arrow
    cx, cy = x + 8 + player.x * cell + cell // 2, y + 26 + player.y * cell + cell // 2
    pygame.draw.circle(surface, GOLD, (cx, cy), 5)


def draw_log(surface, lines, x=8, y=430, w=780, line_h=22):
    # The panel fits its content: a short log gets a short panel
    # instead of a fixed 100px box with empty space underneath.
    shown = lines[-4:]
    height = 16 + max(1, len(shown)) * line_h
    draw_panel(surface, pygame.Rect(x, y, w, height))
    for i, line in enumerate(shown):
        draw_text(surface, line, x + 10, y + 8 + i * line_h, WHITE, 19)


def draw_enemy_info(surface, info, x, y, w):
    """Analysis panel for one enemy: name + level, HP/MP bars with
    numbers, weakness and resistance lists. `info` comes from
    Battle.enemy_info(); None draws nothing. Height is 130, the
    same band the battle submenus use."""
    if info is None:
        return
    draw_panel(surface, pygame.Rect(x, y, w, 130))
    draw_text(surface, f"ANALYZE — {info['name']}  Lv.{info['level']}",
              x + 16, y + 8, GOLD, 20)
    bar_w = w - 32
    _draw_bar(surface, x + 16, y + 36, bar_w, 13,
              _clamp_ratio(info["hp"], info["max_hp"]),
              HP_BAR_BG, HP_BAR_FILL, "HP",
              f"{info['hp']}/{info['max_hp']}")
    _draw_bar(surface, x + 16, y + 55, bar_w, 13,
              _clamp_ratio(info["mp"], info["max_mp"]),
              MP_BAR_BG, MP_BAR_FILL, "MP",
              f"{info['mp']}/{info['max_mp']}")
    draw_text(surface, f"Weak: {', '.join(info['weak']) or 'None'}",
              x + 16, y + 76, WHITE, 18)
    draw_text(surface, f"Resist: {', '.join(info['resist']) or 'None'}",
              x + 16, y + 97, WHITE, 18)
    draw_text(surface, "Up/Down switch enemy · ENTER/ESC close",
              x + 16, y + 114, DIM, 14)


def draw_levelup(surface, party, selected, x, y, w):
    """Level-up allocation panel: new level, points remaining, the
    four stats with current values and per-point gains, and any
    skills just learned. `selected` is an index into
    STAT_POINT_ORDER. Height grows with learned-skill lines."""
    learned = list(getattr(party, "new_skills", []))
    height = 222 + 22 * len(learned)
    draw_panel(surface, pygame.Rect(x, y, w, height))
    draw_text(surface, f"LEVEL UP!  Hero is now Lv.{party.level}",
              x + 16, y + 10, GOLD, 24)
    draw_text(surface, f"Points remaining: {party.pending_points}",
              x + 16, y + 42, CYAN, 20)
    for i, stat in enumerate(STAT_POINT_ORDER):
        row_y = y + 72 + i * 28
        color = GOLD if i == selected else WHITE
        prefix = "> " if i == selected else "  "
        draw_text(surface,
                  f"{prefix}{STAT_POINT_LABELS[stat]}: {getattr(party, stat)}"
                  f"   (+{STAT_POINT_GAINS[stat]} per point)",
                  x + 16, row_y, color, 20)
    line_y = y + 72 + len(STAT_POINT_ORDER) * 28 + 6
    for skill in learned:
        draw_text(surface, f"Learned {skill}!", x + 16, line_y, GREEN, 20)
        line_y += 22
    draw_text(surface, "Up/Down choose · ENTER spend point",
              x + 16, y + height - 26, DIM, 16)


def draw_heal_menu(surface, party, cost, selected, x, y, w):
    """Healing-spring menu: the cost for the Hero's level
    (game.heal_cost), who would be restored
    (Hero + every recruited demon, dead ones included), and the
    Heal / Leave choice. `selected` is 0 (Heal) or 1 (Leave).
    Height grows with the party size."""
    allies = [("Hero", party.hp, party.max_hp, party.mp, party.max_mp)]
    allies += [(d.name, d.hp, d.max_hp, d.mp, d.max_mp) for d in party.demons]
    height = 184 + 22 * len(allies)
    draw_panel(surface, pygame.Rect(x, y, w, height))
    draw_text(surface, "HEALING SPRING", x + 16, y + 10, GOLD, 24)
    draw_text(surface,
              f"Restore the whole party's HP and MP for {cost} Macca?",
              x + 16, y + 42, WHITE, 19)
    draw_text(surface, f"Your Macca: {party.macca}", x + 16, y + 66, CYAN, 18)
    line_y = y + 92
    for name, hp, max_hp, mp, max_mp in allies:
        color = RED if hp <= 0 else WHITE
        draw_text(surface,
                  f"{name}:  HP {hp}/{max_hp}   MP {mp}/{max_mp}",
                  x + 16, line_y, color, 18)
        line_y += 22
    draw_menu(surface, [f"Heal party ({cost} Macca)", "Leave"],
              selected, x + 16, line_y + 6, size=20)
    draw_text(surface, "Up/Down choose · ENTER confirm · ESC leave",
              x + 16, y + height - 26, DIM, 16)

def draw_status_screen(surface, party, selected, x, y, w, h,
                       confirm_release=False):
    """Ally status screen: the party list on the left (Hero first,
    then recruited demons in party order, each with HP/MP bars) and
    a detail panel for the selected ally on the right — level,
    HP/MP, Attack/Defense, skills, weaknesses and resistances.
    Renders from Party.ally_info(); `selected` is an ally index
    (0 = Hero). The selected ally is gold, like the menus."""
    draw_panel(surface, pygame.Rect(x, y, w, h))
    draw_text(surface, "STATUS", x + 16, y + 10, GOLD, 24)
    count = party.ally_count()
    selected = max(0, min(selected, count - 1))
    list_w = 300
    # Six allies (Hero + 5 demons) need tighter rows to fit the
    # panel above the hint line; five or fewer keep the roomy 64px.
    row_h = min(64, (h - 84) // max(1, count))
    for i in range(count):
        info = party.ally_info(i)
        row_y = y + 48 + i * row_h
        is_sel = i == selected
        if is_sel:
            pygame.draw.rect(surface, GOLD,
                             (x + 8, row_y - 4, list_w - 8, row_h - 6), 2)
        pygame.draw.rect(surface, info["color"], (x + 16, row_y + 4, 10, 10))
        draw_text(surface, f"{info['name']}  Lv.{info['level']}",
                  x + 34, row_y, GOLD if is_sel else WHITE, 20)
        bar_x, bar_w = x + 16, list_w - 32
        _draw_bar(surface, bar_x, row_y + 24, bar_w, 11,
                  _clamp_ratio(info["hp"], info["max_hp"]),
                  HP_BAR_BG, HP_BAR_FILL, "HP",
                  f"{info['hp']}/{info['max_hp']}")
        _draw_bar(surface, bar_x, row_y + 39, bar_w, 11,
                  _clamp_ratio(info["mp"], info["max_mp"]),
                  MP_BAR_BG, MP_BAR_FILL, "MP",
                  f"{info['mp']}/{info['max_mp']}")
    # Detail panel for the selected ally.
    info = party.ally_info(selected)
    dx = x + list_w + 16
    dw = w - list_w - 32
    draw_panel(surface, pygame.Rect(dx, y + 44, dw, h - 60))
    draw_text(surface, f"{info['name']}  Lv.{info['level']}",
              dx + 16, y + 56, GOLD, 24)
    bar_w = dw - 32
    _draw_bar(surface, dx + 16, y + 92, bar_w, 13,
              _clamp_ratio(info["hp"], info["max_hp"]),
              HP_BAR_BG, HP_BAR_FILL, "HP",
              f"{info['hp']}/{info['max_hp']}")
    _draw_bar(surface, dx + 16, y + 111, bar_w, 13,
              _clamp_ratio(info["mp"], info["max_mp"]),
              MP_BAR_BG, MP_BAR_FILL, "MP",
              f"{info['mp']}/{info['max_mp']}")
    line_y = y + 136
    draw_text(surface,
              f"Attack: {info['attack']}    Defense: {info['defense']}",
              dx + 16, line_y, WHITE, 20)
    line_y += 28
    if "exp" in info:
        draw_text(surface, f"EXP: {info['exp']} / {info['exp_next']}",
                  dx + 16, line_y, WHITE, 20)
        line_y += 28
    draw_text(surface, "Skills:", dx + 16, line_y, CYAN, 20)
    line_y += 26
    for skill in info["skills"] or ["(none)"]:
        draw_text(surface, f"  {skill}", dx + 16, line_y, WHITE, 19)
        line_y += 23
    line_y += 6
    draw_text(surface, f"Weak: {', '.join(info['weak']) or 'None'}",
              dx + 16, line_y, WHITE, 19)
    line_y += 24
    draw_text(surface, f"Resist: {', '.join(info['resist']) or 'None'}",
              dx + 16, line_y, WHITE, 19)
    draw_text(surface, "Up/Down select ally · DEL release · TAB/ESC close",
              x + 16, y + h - 28, DIM, 16)
    if confirm_release:
        # Confirmation prompt over the status screen: releasing a
        # demon is permanent, so it takes a deliberate ENTER.
        prompt_w, prompt_h = 420, 110
        px, py = x + (w - prompt_w) // 2, y + (h - prompt_h) // 2
        draw_panel(surface, pygame.Rect(px, py, prompt_w, prompt_h))
        draw_text(surface, f"Release {info['name']}?",
                  px + 20, py + 16, GOLD, 24)
        draw_text(surface, "It will leave your party for good.",
                  px + 20, py + 50, WHITE, 18)
        draw_text(surface, "ENTER release · ESC cancel",
                  px + 20, py + prompt_h - 30, DIM, 16)



# =====================================================================
# SECTION 3 — demons, skills, affinities, fusion table
# =====================================================================
"""Demon definitions, skills and elemental affinities.

Data is data-driven: see assets/data/demons.json.  The BUILTIN_DEMONS
below are the fallback used when that file is missing or invalid, so
the game never crashes because of a bad user asset.
"""
import copy

# Element names used everywhere: fire, ice, elec, light, dark, phys
SKILLS = {
    "Agi":    {"element": "fire", "power": 14, "cost": 4, "desc": "Small fire damage"},
    "Bufu":   {"element": "ice",  "power": 14, "cost": 4, "desc": "Small ice damage"},
    "Zio":    {"element": "elec", "power": 14, "cost": 4, "desc": "Small elec damage"},
    "Hama":   {"element": "light","power": 18, "cost": 6, "desc": "Light damage, strong vs dark"},
    "Mudo":   {"element": "dark", "power": 18, "cost": 6, "desc": "Dark damage, strong vs light"},
    "Dia":    {"element": "heal", "power": 25, "cost": 5, "desc": "Restore HP"},
    "Media":  {"element": "heal", "power": 18, "cost": 8, "desc": "Heal the whole party"},
    "Attack": {"element": "phys", "power": 10, "cost": 0, "desc": "A plain physical attack"},
}

# affinity: 2.0 = weak (takes double), 0.5 = resist, 0 = null/absorb-ish, 1.0 = normal
BUILTIN_DEMONS = {
    "Pixie":   {"level": 2, "hp": 28, "mp": 18, "attack": 8,  "defense": 4, "exp": 14, "macca": 22,
                "skills": ["Dia", "Zio"], "weak": ["fire"], "resist": ["elec"], "sprite": "pixie.png",
                "color": [255, 170, 220], "talk": "Hee-hee! I'm Pixie, fairy of the forest!"},
    "Kodama":  {"level": 2, "hp": 32, "mp": 10, "attack": 9,  "defense": 5, "exp": 15, "macca": 18,
                "skills": ["Attack", "Dia"], "weak": ["fire"], "resist": ["ice"], "sprite": "kodama.png",
                "color": [170, 230, 140], "talk": "Kodo... kodo... the trees whisper."},
    "Slime":   {"level": 3, "hp": 38, "mp": 8,  "attack": 10, "defense": 3, "exp": 18, "macca": 15,
                "skills": ["Attack", "Mudo"], "weak": ["ice"], "resist": ["phys"], "sprite": "slime.png",
                "color": [120, 200, 255], "talk": "Blub... blub..."},
    "Jack Frost": {"level": 4, "hp": 42, "mp": 22, "attack": 11, "defense": 6, "exp": 26, "macca": 35,
                "skills": ["Bufu", "Dia"], "weak": ["fire"], "resist": ["ice"], "sprite": "jack_frost.png",
                "color": [190, 225, 255], "talk": "Hee-ho! Jack Frost is here, ho!"},
    "Zombie":  {"level": 5, "hp": 55, "mp": 6,  "attack": 14, "defense": 5, "exp": 32, "macca": 20,
                "skills": ["Attack", "Mudo"], "weak": ["light"], "resist": ["dark"], "sprite": "zombie.png",
                "color": [140, 180, 120], "talk": "Urrrgh... brains... Macca..."},
    "Angel":   {"level": 6, "hp": 50, "mp": 30, "attack": 13, "defense": 8, "exp": 42, "macca": 55,
                "skills": ["Hama", "Dia", "Media"], "weak": ["dark"], "resist": ["light"], "sprite": "angel.png",
                "color": [255, 240, 180], "talk": "I am a messenger of the light. Show respect."},
    "Minotaur": {"level": 10, "hp": 180, "mp": 20, "attack": 22, "defense": 10, "exp": 200, "macca": 300,
                "skills": ["Attack", "Agi"], "weak": ["ice"], "resist": ["fire"], "sprite": "minotaur.png",
                "color": [200, 90, 70], "talk": "MOOO! None shall pass the third floor!"},
    "Ukobach": {"level": 5, "hp": 48, "mp": 15, "attack": 13, "defense": 6, "exp": 35, "macca": 40,
                "skills": ["Agi"], "weak": ["ice"], "resist": ["fire"], "sprite": "ukobach.png",
                "color": [240, 105, 35], "talk": "Hee! Ukobach keeps the fire burning!"},
    # Fusion results (see party.fuse_demons)
    "Pyro Jack": {"level": 7, "hp": 70, "mp": 35, "attack": 17, "defense": 8, "exp": 60, "macca": 70,
                "skills": ["Agi", "Bufu"], "weak": ["ice"], "resist": ["fire"], "sprite": "pyro_jack.png",
                "color": [255, 150, 60], "talk": "Hee-ho, but hotter!"},
    "High Pixie": {"level": 8, "hp": 75, "mp": 45, "attack": 18, "defense": 9, "exp": 70, "macca": 80,
                "skills": ["Dia", "Media", "Zio"], "weak": ["dark"], "resist": ["elec"], "sprite": "high_pixie.png",
                "color": [255, 120, 200], "talk": "I am High Pixie now. Bow, little human."},
}

# Simple fusion table: frozenset of two names -> result name.
FUSION_TABLE = {
    frozenset({"Pixie", "Jack Frost"}): "Pyro Jack",
    frozenset({"Pixie", "Kodama"}): "High Pixie",
    frozenset({"Jack Frost", "Slime"}): "Pyro Jack",
    frozenset({"Kodama", "Angel"}): "High Pixie",
    frozenset({"Zombie", "Slime"}): "Pyro Jack",
    # Ukobach: Pixie's fairy spark + Zombie's restless soul -> Ukobach,
    # the little furnace imp, obtainable from Floor 2 onwards (Pixie
    # is Floor 1, Zombie Floor 2), and a recruited Ukobach fuses with
    # Pixie into High Pixie.
    frozenset({"Pixie", "Zombie"}): "Ukobach",
    frozenset({"Pixie", "Ukobach"}): "High Pixie",
}


class Demon:
    """One demon instance (an enemy, or a party member)."""

    def __init__(self, name, data=None, level=None):
        defs = data if data is not None else BUILTIN_DEMONS
        base = defs.get(name)
        if base is None:
            # Unknown name: fall back to a generic Slime-shaped demon.
            base = BUILTIN_DEMONS["Slime"]
            name = "Slime"
        self.name = name
        self.level = level if level is not None else int(base.get("level", 1))
        self.max_hp = int(base.get("hp", 30))
        self.hp = self.max_hp
        self.max_mp = int(base.get("mp", 10))
        self.mp = self.max_mp
        self.attack = int(base.get("attack", 8))
        self.defense = int(base.get("defense", 4))
        self.exp_value = int(base.get("exp", 15))
        self.macca_value = int(base.get("macca", 20))
        self.skills = list(base.get("skills", ["Attack"]))
        self.weak = list(base.get("weak", []))
        self.resist = list(base.get("resist", []))
        self.sprite = base.get("sprite", f"{name.lower().replace(' ', '_')}.png")
        # Battle display size for this enemy's sprite, set in demons.json:
        #   "sprite_scale": 1.5   (0.25–3.0, 1.0 = normal)
        #   "sprite_offset_y": -10  (pixels; negative = sits higher)
        # Lets a boss loom large or a small imp sit low without
        # re-drawing the art. Clamped so a typo can't hide the sprite.
        try:
            self.sprite_scale = float(base.get("sprite_scale", 1.0) or 1.0)
        except (TypeError, ValueError):
            self.sprite_scale = 1.0
        self.sprite_scale = max(0.25, min(3.0, self.sprite_scale))
        try:
            self.sprite_offset_y = int(base.get("sprite_offset_y", 0) or 0)
        except (TypeError, ValueError):
            self.sprite_offset_y = 0
        self.sprite_offset_y = max(-80, min(80, self.sprite_offset_y))
        self.color = list(base.get("color", [200, 200, 200]))
        self.talk = base.get("talk", "...")
        # Transient battle flag: set by DEFEND, halving damage taken
        # until the enemy turn ends. Not saved (see to_dict).
        self.guarding = False

    def affinity(self, element):
        """Damage multiplier for an incoming element."""
        if element in self.weak:
            return 2.0
        if element in self.resist:
            return 0.5
        return 1.0

    def is_alive(self):
        return self.hp > 0

    def take_damage(self, amount):
        self.hp = max(0, self.hp - int(amount))
        return self.hp

    def heal(self, amount):
        self.hp = min(self.max_hp, self.hp + int(amount))

    def to_dict(self):
        return {"name": self.name, "level": self.level, "hp": self.hp,
                "max_hp": self.max_hp, "mp": self.mp, "max_mp": self.max_mp}

    @classmethod
    def from_dict(cls, d, data=None):
        defs = data if data is not None else BUILTIN_DEMONS
        if d["name"] not in defs:
            # A demon that no longer exists (removed/renamed since the
            # save was written): keep the saved name/level/HP/MP and
            # fill the rest with sane defaults, instead of crashing
            # or silently turning into a Slime (Demon.__init__'s
            # unknown-name fallback renames it).
            defs = {**defs, d["name"]: {
                "level": d.get("level", 1), "hp": d.get("max_hp", 30),
                "mp": d.get("max_mp", 10), "attack": 8, "defense": 4,
                "exp": 15, "macca": 20, "skills": ["Attack"],
                "weak": [], "resist": [],
                "sprite": f"{d['name'].lower().replace(' ', '_')}.png",
                "color": [200, 200, 200], "talk": "..."}}
        demon = cls(d["name"], data=defs, level=d.get("level", 1))
        demon.hp = d.get("hp", demon.max_hp)
        demon.max_hp = d.get("max_hp", demon.max_hp)
        demon.mp = d.get("mp", demon.max_mp)
        demon.max_mp = d.get("max_mp", demon.max_mp)
        return demon


def merged_demon_defs(custom):
    """Merge user JSON definitions over the builtins (user wins per-demon)."""
    merged = copy.deepcopy(BUILTIN_DEMONS)
    if isinstance(custom, dict):
        for name, entry in custom.items():
            if isinstance(entry, dict):
                merged[name] = {**merged.get(name, {}), **entry}
    return merged


# =====================================================================
# SECTION 4 — player: grid position + facing, step movement
# =====================================================================
"""The hero: grid position + facing, SMT-style step movement."""

# Directions: 0 = north (-y), 1 = east (+x), 2 = south (+y), 3 = west (-x)
DIR_VECTORS = [(0, -1), (1, 0), (0, 1), (-1, 0)]
DIR_NAMES = ["North", "East", "South", "West"]
DIR_ANGLES = {0: -math.pi / 2, 1: 0.0, 2: math.pi / 2, 3: math.pi}

TURN_DURATION = 0.22  # seconds to sweep 90 degrees
MOVE_DURATION = 0.18  # seconds to slide one tile


def _smoothstep(t):
    return t * t * (3 - 2 * t)


def _ease_out(t):
    return 1 - (1 - t) ** 3


def _shortest_delta(from_angle, to_angle):
    return (to_angle - from_angle + math.pi) % (2 * math.pi) - math.pi


class Player:
    def __init__(self, x=1, y=1, direction=1):
        self.x = x
        self.y = y
        self.direction = direction  # 0..3
        self.steps = 0
        # Visual state: what the camera actually shows right now.
        # The logical tile/facing change instantly on a keypress, but
        # view_angle / view_x / view_y sweep to them over
        # TURN_DURATION / MOVE_DURATION, so turns and steps animate
        # instead of cutting.
        self.view_angle = DIR_ANGLES[direction]
        self.view_x = x + 0.5
        self.view_y = y + 0.5
        self._turn_from = self.view_angle
        self._turn_delta = 0.0
        self._turn_t = 1.0
        self._move_from = (self.view_x, self.view_y)
        self._move_to = (self.view_x, self.view_y)
        self._move_t = 1.0

    @property
    def pos(self):
        return (self.x, self.y)

    @property
    def facing_name(self):
        return DIR_NAMES[self.direction]

    @property
    def turning(self):
        return self._turn_t < 1.0

    @property
    def moving(self):
        return self._move_t < 1.0

    def sync_view(self):
        """Snap the camera to the logical tile/facing (start, load)."""
        self.view_angle = DIR_ANGLES[self.direction]
        self.view_x = self.x + 0.5
        self.view_y = self.y + 0.5
        self._turn_from = self.view_angle
        self._turn_delta = 0.0
        self._turn_t = 1.0
        self._move_from = (self.view_x, self.view_y)
        self._move_to = (self.view_x, self.view_y)
        self._move_t = 1.0

    def update(self, dt):
        """Advance any in-progress turn/step by dt seconds."""
        if self._turn_t < 1.0:
            self._turn_t = min(1.0, self._turn_t + dt / TURN_DURATION)
            self.view_angle = self._turn_from + self._turn_delta * _smoothstep(self._turn_t)
            if self._turn_t >= 1.0:
                self.view_angle = DIR_ANGLES[self.direction]
        if self._move_t < 1.0:
            self._move_t = min(1.0, self._move_t + dt / MOVE_DURATION)
            e = _ease_out(self._move_t)
            fx, fy = self._move_from
            tx, ty = self._move_to
            self.view_x = fx + (tx - fx) * e
            self.view_y = fy + (ty - fy) * e
            if self._move_t >= 1.0:
                self.view_x, self.view_y = self._move_to

    def _start_turn(self):
        # Start from wherever the camera is *now* (even mid-turn),
        # so pressing turn twice sweeps a smooth 180 degrees.
        self._turn_from = self.view_angle
        self._turn_delta = _shortest_delta(self.view_angle, DIR_ANGLES[self.direction])
        self._turn_t = 0.0

    def turn_left(self):
        self.direction = (self.direction - 1) % 4
        self._start_turn()

    def turn_right(self):
        self.direction = (self.direction + 1) % 4
        self._start_turn()

    def _try_move(self, dx, dy, floor_map):
        nx, ny = self.x + dx, self.y + dy
        if floor_map.is_walkable(nx, ny):
            self._move_from = (self.view_x, self.view_y)
            self._move_to = (nx + 0.5, ny + 0.5)
            self._move_t = 0.0
            self.x, self.y = nx, ny
            self.steps += 1
            return True
        return False

    def move_forward(self, floor_map):
        dx, dy = DIR_VECTORS[self.direction]
        return self._try_move(dx, dy, floor_map)

    def move_back(self, floor_map):
        dx, dy = DIR_VECTORS[self.direction]
        return self._try_move(-dx, -dy, floor_map)

    def strafe_left(self, floor_map):
        dx, dy = DIR_VECTORS[(self.direction - 1) % 4]
        return self._try_move(dx, dy, floor_map)

    def strafe_right(self, floor_map):
        dx, dy = DIR_VECTORS[(self.direction + 1) % 4]
        return self._try_move(dx, dy, floor_map)

    def set_start(self, floor_map):
        self.x, self.y = floor_map.start
        self.direction = 1
        self.sync_view()


# =====================================================================
# SECTION 5 — floor maps (builtins; JSON overrides embedded above)
# =====================================================================
"""Floor maps.

A map is a grid of characters:
  '#' wall    '.' floor    'S' start    'D' stairs down    'B' boss
  'C' chest   'H' healing spring (paid full HP/MP restore)
  'E' exit/goal marker (floor 3, behind the boss)

Maps are data-driven: assets/maps/floor1.json etc. override the
builtins below.  A JSON map is {"name": ..., "grid": ["####...", ...],
"chests": [{"x":..,"y":..,"item":"Medicine"}], "boss": {"x":..,"y":..}}.
If a JSON map is missing/invalid the builtin is used and a warning
is logged by the asset loader.
"""

FLOOR1 = [
    "##############",
    "#S..H#......##",
    "#....#..C...##",
    "#.##...##...##",
    "#.#....#....##",
    "#.#.##.#.##.##",
    "#...#..#....##",
    "##..#..###..##",
    "#...#......C##",
    "#.#####.##..##",
    "#.....#...#.##",
    "#.C...#...#.##",
    "#.....#..D..##",
    "##############",
]
FLOOR2 = [
    "##############",
    "#S..#....#...#",
    "#...#..#.#.C.#",
    "#.###..#.#...#",
    "#.....#...#..#",
    "#.##..#.###..#",
    "#.#...#.#....#",
    "#.#.###.#.##.#",
    "#...#...#....#",
    "###.#.###.##.#",
    "#C..#.....#..#",
    "#.###.##..#..#",
    "#....#...#D..#",
    "##############",
]
FLOOR3 = [
    "##############",
    "#S...#......##",
    "#.##.#..##..##",
    "#....#..#..C##",
    "##.###..#...##",
    "#....#..##..##",
    "#.##...#...###",
    "#.#.##.#.#..##",
    "#.#....#.#..##",
    "#.######.#.###",
    "#C....#..#..##",
    "#.##..#..#B.##",
    "#....#...#..##",
    "##############",
]
BUILTIN_MAPS = [FLOOR1, FLOOR2, FLOOR3]

# (x, y) chest contents per floor, matching the 'C' tiles above.
BUILTIN_CHESTS = [
    [{"x": 8, "y": 2, "item": "Medicine"}, {"x": 11, "y": 8, "item": "Life Stone"}, {"x": 2, "y": 11, "item": "Macca x80"}],
    [{"x": 11, "y": 2, "item": "Chakra Drop"}, {"x": 1, "y": 10, "item": "Bead"}],
    [{"x": 11, "y": 3, "item": "Bead"}, {"x": 1, "y": 10, "item": "Life Stone"}],
]


class FloorMap:
    def __init__(self, grid, floor_index=0, chests=None, name=""):
        # Normalise ragged grids: pad short rows with '#' (wall) to the
        # widest row. Without this, tile_at/is_wall index a short row
        # past its end and the automap crashes with IndexError.
        width = max((len(row) for row in grid), default=0)
        self.grid = [list(row) + ["#"] * (width - len(row)) for row in grid]
        self.h = len(self.grid)
        self.w = width
        self.floor_index = floor_index
        self.name = name or f"Floor {floor_index + 1}"
        self.chests = list(chests or [])
        self.opened_chests = set()
        # Tiles the player has stepped on (fog of war for the automap).
        self.visited = set()
        self.start = self._find("S") or (1, 1)
        self.stairs = self._find("D")
        self.boss_pos = self._find("B")
        # Healing-spring tiles ('H'): stepping on one opens the paid
        # full-restore menu (see Game). A list, so custom maps may
        # place more than one.
        self.heal_tiles = self._find_all("H")

    def _find(self, ch):
        for y, row in enumerate(self.grid):
            for x, c in enumerate(row):
                if c == ch:
                    return (x, y)
        return None

    def _find_all(self, ch):
        return [(x, y) for y, row in enumerate(self.grid)
                for x, c in enumerate(row) if c == ch]

    def is_wall(self, x, y):
        if x < 0 or y < 0 or x >= self.w or y >= self.h:
            return True
        if x >= len(self.grid[y]):
            return True
        return self.grid[y][x] == "#"

    def is_walkable(self, x, y):
        return not self.is_wall(x, y)

    def tile_at(self, x, y):
        if x < 0 or y < 0 or x >= self.w or y >= self.h:
            return "#"
        if x >= len(self.grid[y]):
            return "#"
        return self.grid[y][x]

    def chest_at(self, x, y):
        for i, c in enumerate(self.chests):
            if c["x"] == x and c["y"] == y and i not in self.opened_chests:
                return i, c
        return None, None

    def mark_visited(self, x, y):
        """Record that the player stepped on tile (x, y)."""
        self.visited.add((x, y))

    def is_revealed(self, x, y):
        """Fog of war: a tile shows on the automap if the player has
        stepped on it or on any of its four orthogonal neighbours, so
        corridor walls appear as you walk past them."""
        if (x, y) in self.visited:
            return True
        return any((x + dx, y + dy) in self.visited
                   for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)))

    @classmethod
    def builtin(cls, floor_index):
        idx = max(0, min(floor_index, len(BUILTIN_MAPS) - 1))
        chests = BUILTIN_CHESTS[idx] if idx < len(BUILTIN_CHESTS) else []
        return cls(BUILTIN_MAPS[idx], floor_index=idx, chests=chests)

    @classmethod
    def from_json(cls, data, floor_index=0):
        grid = data.get("grid")
        if not grid:
            raise ValueError("map JSON has no 'grid'")
        chests = data.get("chests", [])
        return cls(grid, floor_index=floor_index, chests=chests,
                   name=data.get("name", f"Floor {floor_index + 1}"))


# =====================================================================
# SECTION 6 — party: hero, demons, EXP, Macca, items, fusion
# =====================================================================
"""Party: the hero + recruited demons, EXP, Macca, items, fusion."""

ITEMS = {
    "Medicine":   {"heal": 40, "desc": "Restores 40 HP to one ally"},
    "Life Stone": {"heal": 999, "desc": "Fully restores one ally"},
    "Bead":       {"heal": 80, "desc": "Restores 80 HP to one ally"},
    "Chakra Drop": {"mp": 20, "desc": "Restores 20 MP"},
}

# Level thresholds: EXP needed to reach the next level (cumulative).
def exp_for_level(level):
    return 20 * level * level


# Stat points: levelling no longer raises stats automatically. Each
# level awards POINTS_PER_LEVEL points the player spends on the
# level-up screen (Game 'levelup' state). Per-point gains are
# calibrated against the old automatic gains (+2 attack, +1 defense,
# +10 max HP, +4 max MP per level): at these values 5 points is
# worth roughly the same total (e.g. 2 attack + 1 defense + 1 HP +
# 1 MP = +2/+1/+8/+4, a touch less HP than the old +10).
POINTS_PER_LEVEL = 5
STAT_POINT_GAINS = {"attack": 1, "defense": 1, "max_hp": 8, "max_mp": 4}
STAT_POINT_ORDER = ["attack", "defense", "max_hp", "max_mp"]
STAT_POINT_LABELS = {"attack": "Attack", "defense": "Defense",
                     "max_hp": "Max HP", "max_mp": "Max MP"}


class Party:
    MAX_DEMONS = 5

    def __init__(self):
        self.hero_name = "Hero"
        self.level = 1
        self.exp = 0
        self.max_hp = 60
        self.hp = self.max_hp
        self.max_mp = 25
        self.mp = self.max_mp
        self.attack = 12
        self.defense = 6
        self.macca = 100
        self.items = {"Medicine": 2, "Life Stone": 1}
        self.demons = []  # list[Demon], recruited allies
        self.skills = ["Agi", "Dia"]
        self.pending_points = 0  # unspent stat points from level-ups
        self.new_skills = []  # skills learned by the latest gain_exp

    def is_alive(self):
        return self.hp > 0

    def gain_exp(self, amount):
        self.exp += int(amount)
        leveled = False
        self.new_skills = []
        while self.exp >= exp_for_level(self.level):
            self.exp -= exp_for_level(self.level)
            self.level += 1
            # No automatic stat gains: the player spends stat points
            # on the level-up screen instead (see spend_point). The
            # full HP/MP restore on level-up stays.
            self.pending_points += POINTS_PER_LEVEL
            self.hp = self.max_hp
            self.mp = self.max_mp
            leveled = True
            if self.level == 3 and "Bufu" not in self.skills:
                self.skills.append("Bufu")
                self.new_skills.append("Bufu")
            if self.level == 5 and "Zio" not in self.skills:
                self.skills.append("Zio")
                self.new_skills.append("Zio")
            if self.level == 7 and "Hama" not in self.skills:
                self.skills.append("Hama")
                self.new_skills.append("Hama")
        return leveled

    def spend_point(self, stat):
        """Spend one pending stat point on `stat` (a STAT_POINT_GAINS
        key). Raising max HP/MP raises current HP/MP by the same
        amount. Returns True if a point was spent."""
        if self.pending_points <= 0 or stat not in STAT_POINT_GAINS:
            return False
        gain = STAT_POINT_GAINS[stat]
        if stat == "max_hp":
            self.max_hp += gain
            self.hp += gain
        elif stat == "max_mp":
            self.max_mp += gain
            self.mp += gain
        else:
            setattr(self, stat, getattr(self, stat) + gain)
        self.pending_points -= 1
        return True

    def ally_count(self):
        """Number of allies the status screen lists: the Hero plus
        each recruited demon, fallen (0 HP) ones included — a fallen
        demon stays in the party until released or revived at the
        healing spring."""
        return 1 + len(self.demons)

    def ally_info(self, idx):
        """Status readout for one ally: idx 0 = Hero, 1+ = recruited
        demons in party order — the same convention as
        Battle.living_allies / ally_idx. Live values, so damage
        taken and MP spent show up. Skills are the usable ones
        (the plain 'Attack' placeholder is filtered out, exactly
        like Battle.demon_skill_options). The Hero has no elemental
        affinities. None when idx is out of range."""
        if idx == 0:
            return {"name": self.hero_name, "level": self.level,
                    "exp": self.exp, "exp_next": exp_for_level(self.level),
                    "hp": self.hp, "max_hp": self.max_hp,
                    "mp": self.mp, "max_mp": self.max_mp,
                    "attack": self.attack, "defense": self.defense,
                    "skills": [s for s in self.skills if s in SKILLS],
                    "weak": [], "resist": [],
                    "color": (255, 210, 90)}  # matches ui.GOLD
        demons = self.demons  # fallen (0 HP) demons are listed too
        if not 1 <= idx <= len(demons):
            return None
        demon = demons[idx - 1]
        return {"name": demon.name, "level": demon.level,
                "hp": demon.hp, "max_hp": demon.max_hp,
                "mp": demon.mp, "max_mp": demon.max_mp,
                "attack": demon.attack, "defense": demon.defense,
                "skills": [s for s in demon.skills
                           if s != "Attack" and s in SKILLS],
                "weak": list(demon.weak), "resist": list(demon.resist),
                "color": tuple(demon.color)}

    def add_item(self, name, count=1):
        if name.startswith("Macca"):
            try:
                self.macca += int(name.split("x")[1])
            except Exception:
                self.macca += 50
            return
        self.items[name] = self.items.get(name, 0) + count

    def use_item(self, name, target="hero"):
        if self.items.get(name, 0) <= 0:
            return False, "No such item."
        info = ITEMS.get(name, {"heal": 30})
        if target == "hero":
            self.items[name] -= 1
            self.hp = min(self.max_hp, self.hp + info.get("heal", 0))
            self.mp = min(self.max_mp, self.mp + info.get("mp", 0))
            return True, f"Used {name} on Hero."
        # Demon target: a Demon object (by identity), or a demon name.
        # A name heals only the first match — never every same-name
        # demon in the party. Resolved before the item is consumed:
        # a fallen demon can't be helped by an item (only the
        # healing spring revives), so refuse without spending it.
        demon = target if isinstance(target, Demon) else next(
            (d for d in self.demons if d.name == target), None)
        if demon is not None and not demon.is_alive():
            return False, f"{demon.name} has fallen."
        self.items[name] -= 1
        if demon is not None:
            demon.heal(info.get("heal", 0))
            demon.mp = min(demon.max_mp, demon.mp + info.get("mp", 0))
            return True, f"Used {name} on {demon.name}."
        return True, f"Used {name}."

    def recruit(self, demon):
        """Return True if the demon joined, False if the party is full."""
        if len(self.demons) >= self.MAX_DEMONS:
            return False
        self.demons.append(demon)
        return True

    def release(self, idx):
        """Release one recruited demon from the party (no fusion
        needed), freeing its slot so another demon can be
        recruited. idx uses the ally_info convention: 0 = Hero
        (refused — the Hero can't be released), 1+ = recruited
        demons in party order, fallen included. Returns the
        released Demon, or None when refused / out of range."""
        if idx < 1:
            return None
        demons = self.demons
        if idx > len(demons):
            return None
        demon = demons[idx - 1]
        self.demons.remove(demon)
        return demon

    def fuse(self, name_a, name_b, data=None):
        """Combine two party demons into a stronger one, or None.

        ``data`` is the merged demon definitions (custom demons.json
        over builtins), same as encounters/boss/save-load use. Without
        it the result silently fell back to builtin stats, so a fused
        demon ignored the player's own demons.json until a save/load
        rebuilt it with the custom stats.
        """
        result_name = FUSION_TABLE.get(frozenset({name_a, name_b}))
        if not result_name:
            return None
        a = next((d for d in self.demons if d.name == name_a), None)
        b = next((d for d in self.demons if d.name == name_b), None)
        if not a or not b or a is b or not a.is_alive() or not b.is_alive():
            return None
        # No duplicates: fusion must not create a second copy of a
        # species already in the party (the two ingredients being
        # consumed don't count — they are about to leave).
        if any(d.name == result_name for d in self.demons if d not in (a, b)):
            return None
        self.demons = [d for d in self.demons if d not in (a, b)]
        level = max(a.level, b.level) + 1
        result = Demon(result_name, data=data, level=level)
        result.max_hp += (level - result.level) * 5
        result.hp = result.max_hp
        self.demons.append(result)
        return result

    def all_fighters(self):
        """Hero (as a pseudo-demon) + demons, for battle damage."""
        return self.demons

    def to_dict(self):
        return {"level": self.level, "exp": self.exp, "hp": self.hp, "max_hp": self.max_hp,
                "mp": self.mp, "max_mp": self.max_mp, "attack": self.attack,
                "defense": self.defense, "macca": self.macca,
                "pending_points": self.pending_points,
                "items": dict(self.items), "skills": list(self.skills),
                "demons": [d.to_dict() for d in self.demons]}

    @classmethod
    def from_dict(cls, d, demon_data=None):
        p = cls()
        p.level = d.get("level", 1); p.exp = d.get("exp", 0)
        p.hp = d.get("hp", p.max_hp); p.max_hp = d.get("max_hp", 60)
        p.mp = d.get("mp", p.max_mp); p.max_mp = d.get("max_mp", 25)
        # Older saves have no attack/defense: rebuild them from the
        # level using the old automatic gains (+2 attack / +1 defense
        # per level, from before stat points existed), so a levelled
        # hero doesn't load back with level-1 stats.
        p.attack = d.get("attack", 12 + 2 * (p.level - 1))
        p.defense = d.get("defense", 6 + (p.level - 1))
        # Unspent stat points (older saves have none). Points are
        # normally spent on the level-up screen before explore
        # resumes, but persist them so they can never be lost.
        p.pending_points = d.get("pending_points", 0)
        p.macca = d.get("macca", 0); p.items = dict(d.get("items", {}))
        p.skills = list(d.get("skills", ["Agi", "Dia"]))
        p.demons = [Demon.from_dict(x, data=demon_data) for x in d.get("demons", [])]
        return p


# =====================================================================
# SECTION 7 — turn-based battles + demon negotiation
# =====================================================================
"""Turn-based battles + demon negotiation (the SMT signature).

Battle is a small state machine, decoupled from pygame rendering so
tests can drive it headlessly:
  - state: 'menu' -> 'fight' / 'skill' / 'talk' / 'item' / 'flee'
           -> 'enemy_turn' -> 'win' / 'lose' / 'recruited' / 'fled'
  - hero acts, then each living recruited demon attacks automatically,
    then each living enemy attacks.
  - Skills use the SKILLS table; damage = power * affinity, reduced
    by the target's defense.  Weakness (x2) prints "WEAK!" and gives
    the attacker a bonus hit in the UI layer (handled by Game).
  - TALK: negotiation.  Each demon has a mood.  Offering Macca (or
    being friendly) raises it; threatening can extort Macca but may
    anger the demon (it attacks harder / refuses).  At mood >= 2 the
    demon may join if there is room in the party; a species already
    in the party leaves a gift (healing or Macca) and departs instead.
"""
import random

ENCOUNTER_TABLE = {
    0: ["Pixie", "Kodama", "Slime"],
    1: ["Jack Frost", "Slime", "Zombie"],
    2: ["Angel", "Zombie", "Jack Frost", "Ukobach"],
}


def roll_encounter(floor_index, rng=None, data=None):
    rng = rng or random
    pool = ENCOUNTER_TABLE.get(floor_index, ENCOUNTER_TABLE[0])
    count = 1 if rng.random() < 0.7 else 2
    return [Demon(rng.choice(pool), data=data) for _ in range(count)]


def skill_damage(attacker_attack, skill_name, target):
    skill = SKILLS.get(skill_name, SKILLS["Attack"])
    if skill["element"] == "heal":
        return 0
    mult = target.affinity(skill["element"])
    raw = skill["power"] + attacker_attack * 0.6 - target.defense * 0.5
    return max(1, int(raw * mult)), mult


def skill_needs_ally_target(skill_name):
    """True for single-target heals (Dia): the caster picks who to heal.
    Media heals the whole party, so it needs no target."""
    skill = SKILLS.get(skill_name)
    return bool(skill) and skill["element"] == "heal" and skill_name != "Media"


class Battle:
    def __init__(self, party, enemies, rng=None, is_boss=False):
        self.party = party
        self.enemies = list(enemies)
        self.rng = rng or random.Random()
        self.is_boss = is_boss
        self.state = "menu"       # menu, win, lose, recruited, fled, enemy_turn
        self.log = ["A demon appears!"]
        self.talk_target = 0
        self.mood = 0             # negotiation mood for talk_target
        self.selected_skill = None
        self.actor_idx = 0        # 0 = Hero, 1+ = party demons in order
        self.target_idx = 0       # shared target, cycles through living enemies
        self.events = []          # battle fx events (see drain_events)

    # -- turn order ------------------------------------------------------
    def _actors(self):
        """Actors for this round: "Hero", then living recruited demons."""
        return ["Hero"] + [d for d in self.party.demons if d.is_alive()]

    def current_actor(self):
        """Return "Hero" or the Demon whose turn it is."""
        actors = self._actors()
        if not 0 <= self.actor_idx < len(actors):
            return "Hero"
        return actors[self.actor_idx]

    def current_actor_name(self):
        actor = self.current_actor()
        return "Hero" if actor == "Hero" else actor.name

    def _advance_actor(self):
        """Move to the next actor; after the last one, enemies act."""
        if self._check_end():
            return
        self.actor_idx += 1
        actors = self._actors()
        while (self.actor_idx < len(actors)
               and isinstance(actors[self.actor_idx], Demon)
               and not actors[self.actor_idx].is_alive()):
            self.actor_idx += 1
        if self.actor_idx >= len(actors):
            self._enemy_turn()  # resets actor_idx to 0, state to menu
        else:
            self.state = "menu"

    def _after_action(self):
        """After one actor acts (and the battle hasn't ended), advance."""
        if self._check_end():
            return
        self._advance_actor()

    # Kept for callers of the old name; identical behaviour.
    def _after_hero_action(self):
        self._after_action()

    def drain_events(self):
        """Return the battle fx events since the last drain, and clear.

        Events are purely additive reporting for the Game's animation
        layer — they never change damage, turn order, or state:
          hit:    {"kind": "hit", "attacker", "target", "damage",
                   "element", "weak", "resisted", "target_id" and/or
                   "attacker_id" + "slot" for enemy hits on allies}
          heal:   {"kind": "heal", "caster", "target", "amount", "slot"}
          defend: {"kind": "defend", "actor", "slot"}
        Damage is the amount after resistances / guard halving; healing
        is the HP actually restored (clamped to the target's max HP).
        """
        events, self.events = self.events, []
        return events

    def _ally_slot_index(self, ally):
        """Party-grid slot for a heal/hit target: Hero 0, demons 1+."""
        if ally is None:
            return 0
        for i, d in enumerate(self.party.demons):
            if d is ally:
                return 1 + i
        return None

    def cycle_target(self, direction):
        """Move the shared target -1/+1 through living enemies."""
        living = self.living_enemies()
        if not living:
            return self.target_idx
        self.target_idx = (self.target_idx + direction) % len(living)
        return self.target_idx

    def _target(self, target_idx=None):
        living = self.living_enemies()
        if not living:
            return None
        idx = self.target_idx if target_idx is None else target_idx
        return living[min(max(idx, 0), len(living) - 1)]

    # -- helpers ---------------------------------------------------------
    def living_enemies(self):
        return [e for e in self.enemies if e.is_alive()]

    def enemy_info(self, target_idx=None):
        """Analysis readout for one enemy (default: the current
        target): name, level, current/max HP and MP, weaknesses and
        resistances. Live values, so damage dealt and MP spent so
        far in the battle show up. None when no enemy is alive."""
        enemy = self._target(target_idx)
        if enemy is None:
            return None
        return {"name": enemy.name, "level": enemy.level,
                "hp": enemy.hp, "max_hp": enemy.max_hp,
                "mp": enemy.mp, "max_mp": enemy.max_mp,
                "weak": list(enemy.weak), "resist": list(enemy.resist)}

    def living_allies(self):
        """Heal targets: the Hero (None) + each living recruited demon."""
        return [None] + [d for d in self.party.demons if d.is_alive()]

    @staticmethod
    def ally_name(ally):
        return "Hero" if ally is None else ally.name

    def _heal_ally(self, ally, amount):
        """Heal an ally (None = Hero); return the HP actually restored."""
        if ally is None:
            before = self.party.hp
            self.party.hp = min(self.party.max_hp, self.party.hp + amount)
            return self.party.hp - before
        before = ally.hp
        ally.heal(amount)
        return ally.hp - before

    def _heal_event(self, caster, ally, amount):
        """Heal an ally and, if any HP was actually restored, report a
        heal event for the animation layer."""
        actual = self._heal_ally(ally, amount)
        if actual > 0:
            self.events.append({"kind": "heal", "caster": caster,
                                "target": self.ally_name(ally),
                                "amount": actual,
                                "slot": self._ally_slot_index(ally)})
        return actual

    def _check_end(self):
        if not self.living_enemies():
            self.state = "win"
            exp = sum(e.exp_value for e in self.enemies)
            macca = sum(e.macca_value for e in self.enemies)
            self.party.macca += macca
            leveled = self.party.gain_exp(exp)
            self.log.append(f"Victory! +{exp} EXP, +{macca} Macca.")
            if leveled:
                self.log.append(f"Hero reached Lv.{self.party.level}!")
            return True
        if not self.party.is_alive():
            self.state = "lose"
            self.log.append("The party fell...")
            return True
        return False

    # -- enemy actions ---------------------------------------------------
    def _enemy_turn(self):
        for enemy in self.living_enemies():
            if not self.party.is_alive():
                break
            if self._enemy_heal(enemy):
                continue
            if self._enemy_cast(enemy):
                continue
            self._enemy_physical(enemy)
        # Guarding only lasts until the enemy turn is over.
        for d in self.party.demons:
            d.guarding = False
        self.actor_idx = 0
        if self._check_end():
            return
        self.state = "menu"

    def _enemy_skills(self, enemy, heal):
        """Affordable non-Attack skills the enemy knows: heals when
        heal is True, damaging skills otherwise."""
        names = []
        for name in enemy.skills:
            skill = SKILLS.get(name)
            if name == "Attack" or not skill:
                continue
            if (skill["element"] == "heal") != heal:
                continue
            if enemy.mp >= skill["cost"]:
                names.append(name)
        return names

    def _enemy_heal_event(self, caster, ally, amount):
        """Heal a fellow enemy and report a heal event. Enemies have
        no party-grid slot (slot None); target_id lets the fx layer
        put the +N over the healed enemy's sprite."""
        before = ally.hp
        ally.heal(amount)
        actual = ally.hp - before
        if actual > 0:
            self.events.append({"kind": "heal", "caster": caster,
                                "target": ally.name, "amount": actual,
                                "slot": None, "target_id": id(ally)})
        return actual

    def _enemy_heal(self, enemy):
        """Cast Dia/Media if the enemy or a fellow enemy is below
        40% HP: Media when two or more are hurt (or it is the only
        heal known), otherwise Dia on the most-hurt enemy. Returns
        True if the enemy spent its turn healing."""
        heals = self._enemy_skills(enemy, heal=True)
        if not heals:
            return False
        hurt = [e for e in self.living_enemies() if e.hp < 0.4 * e.max_hp]
        if not hurt:
            return False
        if "Media" in heals and (len(hurt) >= 2 or "Dia" not in heals):
            skill_name = "Media"
        else:
            skill_name = "Dia" if "Dia" in heals else heals[0]
        skill = SKILLS[skill_name]
        enemy.mp -= skill["cost"]
        healed = skill["power"]
        if skill_name == "Media":
            for ally in self.living_enemies():
                self._enemy_heal_event(enemy.name, ally, healed)
            self.log.append(f"{enemy.name} casts Media, healing the enemies for {healed} HP.")
        else:
            ally = min(hurt, key=lambda e: e.hp / e.max_hp)
            self._enemy_heal_event(enemy.name, ally, healed)
            self.log.append(f"{enemy.name} casts {skill_name}, restoring {healed} HP to {ally.name}.")
        return True

    def _enemy_cast(self, enemy):
        """Cast a damaging skill: always at a demon weak to one of
        its elements, otherwise sometimes (~35%, ~45% for the boss,
        which prefers Agi) at a random party member. Returns True
        if the enemy spent its turn casting."""
        skills = self._enemy_skills(enemy, heal=False)
        if not skills:
            return False
        demons = [d for d in self.party.demons if d.is_alive()]
        # Exploit a weakness whenever one is on offer.
        weak = [(name, d) for name in skills for d in demons
                if SKILLS[name]["element"] in d.weak]
        if weak:
            skill_name, target = self.rng.choice(weak)
            self._enemy_skill_hit(enemy, skill_name, target)
            return True
        chance = 0.45 if self.is_boss else 0.35
        if self.rng.random() >= chance:
            return False
        if self.is_boss and "Agi" in skills:
            skill_name = "Agi"
        else:
            skill_name = self.rng.choice(skills)
        # Same targeting flavour as a physical hit.
        target = None
        if demons and self.rng.random() < 0.4:
            target = self.rng.choice(demons)
        self._enemy_skill_hit(enemy, skill_name, target)
        return True

    def _enemy_skill_hit(self, enemy, skill_name, target):
        """Resolve one enemy skill cast. target None = the Hero
        (neutral to every element). Guarding halves the damage,
        exactly as for a physical hit."""
        skill = SKILLS[skill_name]
        enemy.mp -= skill["cost"]
        if target is None:
            mult = 1.0
            defense = self.party.defense
            target_name = "Hero"
            slot = 0
        else:
            mult = target.affinity(skill["element"])
            defense = target.defense
            target_name = target.name
            slot = self._ally_slot_index(target)
        raw = skill["power"] + enemy.attack * 0.6 - defense * 0.5
        dmg = max(1, int(raw * mult))
        guarded = target is not None and getattr(target, "guarding", False)
        if guarded:
            dmg = max(1, dmg // 2)
        if target is None:
            self.party.hp = max(0, self.party.hp - dmg)
        else:
            target.take_damage(dmg)
        msg = f"{enemy.name}'s {skill_name} hits {target_name} for {dmg}"
        if guarded:
            msg += " (guarded)"
        msg += "."
        if mult >= 2.0:
            msg += " WEAK!"
        elif mult <= 0.5:
            msg += " Resisted."
        self.log.append(msg)
        self.events.append({"kind": "hit", "attacker": enemy.name,
                            "attacker_id": id(enemy),
                            "target": target_name, "damage": dmg,
                            "element": skill["element"],
                            "weak": mult >= 2.0, "resisted": mult <= 0.5,
                            "slot": slot})
        if target is not None and not target.is_alive():
            self.log.append(f"{target.name} was defeated!")
            target.guarding = False  # fallen: stays in party at 0 HP

    def _enemy_physical(self, enemy):
        # Enemies sometimes target a demon instead (they soak damage).
        # A demon target takes the hit against its own Defense and
        # phys affinity, exactly as for a skill; the Hero is neutral.
        living = [d for d in self.party.demons if d.is_alive()]
        if living and self.rng.random() < 0.4:
            target = self.rng.choice(living)
            mult = target.affinity("phys")
            dmg = max(1, int((enemy.attack * 0.9 - target.defense * 0.4) * mult))
            guarded = getattr(target, "guarding", False)
            if guarded:
                dmg = max(1, dmg // 2)
            target.take_damage(dmg)
            msg = f"{enemy.name} hits {target.name} for {dmg}"
            if guarded:
                msg += " (guarded)"
            msg += "."
            if mult >= 2.0:
                msg += " WEAK!"
            elif mult <= 0.5:
                msg += " Resisted."
            self.log.append(msg)
            self.events.append({"kind": "hit", "attacker": enemy.name,
                                "attacker_id": id(enemy),
                                "target": target.name, "damage": dmg,
                                "element": "phys", "weak": mult >= 2.0,
                                "resisted": mult <= 0.5,
                                "slot": self._ally_slot_index(target)})
            if not target.is_alive():
                self.log.append(f"{target.name} was defeated!")
                target.guarding = False  # fallen: stays in party at 0 HP
        else:
            dmg = max(1, int(enemy.attack * 0.9 - self.party.defense * 0.4))
            self.party.hp = max(0, self.party.hp - dmg)
            self.log.append(f"{enemy.name} hits Hero for {dmg}.")
            self.events.append({"kind": "hit", "attacker": enemy.name,
                                "attacker_id": id(enemy),
                                "target": "Hero", "damage": dmg,
                                "element": "phys", "weak": False,
                                "resisted": False, "slot": 0})

    # -- hero actions ----------------------------------------------------
    def hero_attack(self, target_idx=None):
        if self.state != "menu":
            return
        if self.current_actor() != "Hero":
            self.log.append("It is not the Hero's turn.")
            return
        target = self._target(target_idx)
        if target is None:
            return
        mult = target.affinity("phys")
        dmg = max(1, int((self.party.attack * 1.0 - target.defense * 0.5) * mult))
        target.take_damage(dmg)
        msg = f"Hero attacks {target.name} for {dmg}."
        if mult >= 2.0:
            msg += " WEAK!"
        elif mult <= 0.5:
            msg += " Resisted."
        self.log.append(msg)
        self.events.append({"kind": "hit", "attacker": "Hero",
                            "target": target.name, "damage": dmg,
                            "element": "phys", "weak": mult >= 2.0,
                            "resisted": mult <= 0.5, "target_id": id(target)})
        self._after_action()

    def hero_skill(self, skill_name, target_idx=None, ally_idx=None):
        """Hero skill. For Dia, ally_idx picks who is healed (0 = Hero,
        1+ = demons in party order); with no ally_idx it heals the Hero,
        as before. Media heals the whole party."""
        if self.state != "menu":
            return
        if self.current_actor() != "Hero":
            self.log.append("It is not the Hero's turn.")
            return
        skill = SKILLS.get(skill_name)
        if not skill:
            self.log.append("Unknown skill.")
            return
        if skill_needs_ally_target(skill_name) and ally_idx is not None:
            if not 0 <= ally_idx < len(self.living_allies()):
                self.log.append("No such ally.")
                return
        if self.party.mp < skill["cost"]:
            self.log.append("Not enough MP!")
            self.state = "menu"
            return
        self.party.mp -= skill["cost"]
        if skill["element"] == "heal":
            healed = skill["power"]
            if skill_name == "Media":
                self._heal_event("Hero", None, healed)
                for ally in self.party.demons:
                    if ally.is_alive():
                        self._heal_event("Hero", ally, healed)
                self.log.append(f"{skill_name} heals the whole party for {healed} HP.")
            else:
                ally = self.living_allies()[ally_idx] if ally_idx is not None else None
                self._heal_event("Hero", ally, healed)
                self.log.append(f"{skill_name} restores {healed} HP to {self.ally_name(ally)}.")
            self._after_action()
            return
        target = self._target(target_idx)
        if target is None:
            return
        dmg, mult = skill_damage(self.party.attack, skill_name, target)
        target.take_damage(dmg)
        msg = f"{skill_name} hits {target.name} for {dmg}."
        if mult >= 2.0:
            msg += " WEAK!"
        elif mult <= 0.5:
            msg += " Resisted."
        self.log.append(msg)
        self.events.append({"kind": "hit", "attacker": "Hero",
                            "target": target.name, "damage": dmg,
                            "element": skill["element"],
                            "weak": mult >= 2.0, "resisted": mult <= 0.5,
                            "target_id": id(target)})
        self._after_action()

    def hero_item(self, item_name, ally_idx=None):
        """Hero uses an item. ally_idx picks who it is used on (0 = Hero,
        1+ = demons in party order, same convention as Dia); with no
        ally_idx it targets the Hero, as before."""
        if self.state != "menu":
            return
        if self.current_actor() != "Hero":
            self.log.append("It is not the Hero's turn.")
            return
        target = "hero"
        if ally_idx is not None:
            allies = self.living_allies()
            if not 0 <= ally_idx < len(allies):
                self.log.append("No such ally.")
                return
            ally = allies[ally_idx]
            target = "hero" if ally is None else ally
        ok, msg = self.party.use_item(item_name, target)
        self.log.append(msg)
        if ok:
            self._after_action()
        else:
            self.state = "menu"

    def hero_flee(self):
        if self.state != "menu":
            return
        if self.current_actor() != "Hero":
            self.log.append("It is not the Hero's turn.")
            return
        if self.is_boss:
            self.log.append("You cannot flee from the boss!")
            self.state = "menu"
            return
        if self.rng.random() < 0.65:
            self.state = "fled"
            self.log.append("Escaped successfully!")
        else:
            self.log.append("Could not escape!")
            self._enemy_turn()

    # -- demon actions ---------------------------------------------------
    def demon_skill_options(self, demon):
        """Usable skills for a demon's SKILL submenu (no plain Attack)."""
        return [s for s in demon.skills if s != "Attack" and s in SKILLS]

    def _is_demons_turn(self, demon):
        if self.state != "menu":
            return False
        actor = self.current_actor()
        if actor == "Hero" or actor is not demon:
            self.log.append(f"It is not {demon.name}'s turn.")
            return False
        if not demon.is_alive():
            return False
        return True

    def demon_attack(self, demon, target_idx=None):
        """That demon attacks the selected target with its own attack."""
        if not self._is_demons_turn(demon):
            return False
        target = self._target(target_idx)
        if target is None:
            return False
        mult = target.affinity("phys")
        dmg = max(1, int((demon.attack * 0.9 - target.defense * 0.4) * mult))
        target.take_damage(dmg)
        msg = f"{demon.name} attacks {target.name} for {dmg}."
        if mult >= 2.0:
            msg += " WEAK!"
        elif mult <= 0.5:
            msg += " Resisted."
        self.log.append(msg)
        self.events.append({"kind": "hit", "attacker": demon.name,
                            "target": target.name, "damage": dmg,
                            "element": "phys", "weak": mult >= 2.0,
                            "resisted": mult <= 0.5, "target_id": id(target)})
        self._after_action()
        return True

    def demon_skill(self, demon, skill_name, target_idx=None, ally_idx=None):
        """That demon uses one of its own skills, spending its own MP.
        For Dia, ally_idx picks who is healed (0 = Hero, 1+ = demons);
        with no ally_idx it heals the most-hurt ally, as before."""
        if not self._is_demons_turn(demon):
            return False
        if skill_name == "Attack":
            return self.demon_attack(demon, target_idx)
        skill = SKILLS.get(skill_name)
        if not skill or skill_name not in demon.skills:
            self.log.append(f"{demon.name} doesn't know {skill_name}.")
            return False
        if skill_needs_ally_target(skill_name) and ally_idx is not None:
            if not 0 <= ally_idx < len(self.living_allies()):
                self.log.append("No such ally.")
                return False
        if demon.mp < skill["cost"]:
            self.log.append("Not enough MP!")
            return False
        demon.mp -= skill["cost"]
        if skill["element"] == "heal":
            if skill_name == "Media":
                healed = skill["power"]
                self._heal_event(demon.name, None, healed)
                for ally in self.party.demons:
                    if ally.is_alive():
                        self._heal_event(demon.name, ally, healed)
                self.log.append(f"{demon.name} casts Media, healing the party for {healed} HP.")
            else:  # Dia: heal the chosen ally, or the most-hurt by HP fraction
                if ally_idx is not None:
                    ally = self.living_allies()[ally_idx]
                else:
                    candidates = [(self.party.hp / self.party.max_hp, None)]
                    candidates += [(d.hp / d.max_hp, d)
                                   for d in self.party.demons if d.is_alive()]
                    _frac, ally = min(candidates, key=lambda c: c[0])
                healed = skill["power"]
                self._heal_event(demon.name, ally, healed)
                self.log.append(f"{demon.name} casts {skill_name}, restoring {healed} HP to {self.ally_name(ally)}.")
            self._after_action()
            return True
        target = self._target(target_idx)
        if target is None:
            return False
        dmg, mult = skill_damage(demon.attack, skill_name, target)
        target.take_damage(dmg)
        msg = f"{demon.name}'s {skill_name} hits {target.name} for {dmg}."
        if mult >= 2.0:
            msg += " WEAK!"
        elif mult <= 0.5:
            msg += " Resisted."
        self.log.append(msg)
        self.events.append({"kind": "hit", "attacker": demon.name,
                            "target": target.name, "damage": dmg,
                            "element": skill["element"],
                            "weak": mult >= 2.0, "resisted": mult <= 0.5,
                            "target_id": id(target)})
        self._after_action()
        return True

    def demon_defend(self, demon):
        """That demon guards until after the enemy turn (halved damage)."""
        if not self._is_demons_turn(demon):
            return False
        demon.guarding = True
        self.log.append(f"{demon.name} takes a defensive stance.")
        self.events.append({"kind": "defend", "actor": demon.name,
                            "slot": self._ally_slot_index(demon)})
        self._after_action()
        return True

    # -- negotiation -----------------------------------------------------
    def talk(self, choice, target_idx=0):
        """choice: 'friendly' | 'gift' | 'threaten'.

        friendly: +1 mood. gift: spend 20 Macca, +2 mood.
        threaten: 50% extort Macca (mood -1, may anger), 50% anger.
        At mood >= 2 the demon joins (if room) -> state 'recruited'.
        A demon whose species is already in the party never joins:
        it heals the party or gives Macca, then departs instead.
        Hero-only: talking is the Hero's action.
        """
        if self.state != "menu":
            return
        if self.current_actor() != "Hero":
            self.log.append("Only the Hero can negotiate.")
            return
        enemies = self.living_enemies()
        if not enemies:
            return
        target = enemies[min(target_idx, len(enemies) - 1)]
        if self.is_boss:
            # Bosses refuse negotiation (like fleeing): without this a
            # single gift recruited the Minotaur for 20 Macca, the
            # battle ended as 'recruited' instead of 'win', and the
            # game could never be won from that path.
            self.log.append(f"{target.name} will not listen!")
            self.state = "menu"
            return
        if choice == "friendly":
            self.mood += 1
            self.log.append(f'You speak kindly. "{target.talk}"')
        elif choice == "gift":
            if self.party.macca < 20:
                self.log.append("Not enough Macca to offer.")
                return
            self.party.macca -= 20
            self.mood += 2
            self.log.append(f"You offer 20 Macca. {target.name} looks pleased!")
        elif choice == "threaten":
            if self.rng.random() < 0.5:
                gained = 10 + self.rng.randrange(30)
                self.party.macca += gained
                self.mood -= 1
                self.log.append(f"{target.name} hands over {gained} Macca, trembling.")
            else:
                self.mood = -1
                self.log.append(f"{target.name} is enraged! It attacks!")
                self._enemy_turn()
                return
        else:
            self.log.append("...")
            return

        if self.mood >= 2:
            if any(d.name == target.name for d in self.party.demons):
                # No duplicates: a demon whose species already travels
                # with you will not join. It leaves a parting gift
                # instead — healing for the whole party, or Macca —
                # then departs, exactly like the party-full case.
                # (Checked before recruit, so a duplicate gets the
                # gift even when the party is also full.)
                if self.rng.random() < 0.5:
                    self._heal_event(target.name, None, 30)
                    for ally in self.party.demons:
                        if ally.is_alive():
                            self._heal_event(target.name, ally, 30)
                    self.log.append(f"{target.name} already travels with you! It heals your party and departs.")
                else:
                    gained = 30 + self.rng.randrange(31)
                    self.party.macca += gained
                    self.log.append(f"{target.name} already travels with you! It gives you {gained} Macca and departs.")
                self.enemies = [e for e in self.enemies if e is not target]
                if not self.living_enemies():
                    self.state = "recruited"
                else:
                    self.state = "menu"
                    self.actor_idx = 0
                self.mood = 0
            elif self.party.recruit(target):
                self.enemies = [e for e in self.enemies if e is not target]
                self.log.append(f"{target.name} joined your party!")
                if not self.living_enemies():
                    self.state = "recruited"
                    exp = sum(e.exp_value for e in self.enemies)
                    self.party.gain_exp(exp)
                else:
                    self.state = "menu"
                    self.actor_idx = 0
                self.mood = 0
            else:
                self.log.append("Your party is full! The demon leaves.")
                self.enemies = [e for e in self.enemies if e is not target]
                if not self.living_enemies():
                    self.state = "recruited"
                self.mood = 0
        else:
            self.log.append(f"{target.name} is listening... (mood {self.mood}/2)")
            self.state = "menu"


# =====================================================================
# SECTION 8 — first-person raycaster (DDA, fisheye-corrected)
# =====================================================================
"""First-person raycaster (SNES SMT style).

Classic DDA raycasting: for each vertical strip of the screen we cast
one ray from the player, walk the grid with DDA until we hit a wall,
then draw a textured vertical slice whose height is inversely
proportional to the *perpendicular* distance.  Using the perpendicular
distance (not the raw ray length) removes the fisheye distortion that
would otherwise make straight walls look curved.

Distance shading darkens far walls; the floor/ceiling are flat shaded
rects, like the SNES originals.
"""
import math

FOV = math.pi / 3  # 60 degrees

# Billboard markers for special tiles (chests / stairs) drawn over the
# raycast view. A marker is a floor-standing billboard centred on its
# tile: its size scales with the wall height at its perpendicular
# distance (like a wall slice), and it is occluded per screen column
# by the z-buffer recorded during render().
MARKER_RANGE = 10.0  # tiles; markers farther away are not drawn
# kind -> (width, height) as fractions of the wall height at that range
MARKER_SIZES = {
    "chest": (0.55, 0.38),
    "stairs_down": (0.70, 0.80),
    "stairs_up": (0.70, 0.80),
    "heal": (0.60, 0.70),
}

# Per-floor colour palettes: every floor gets its own wall tint and
# floor/ceiling colours, so descending feels like going somewhere
# new. The wall tint is multiplied into the wall texture once at
# load (AssetManager.wall_texture_for_floor); "floor"/"ceiling" are
# the flat bands render() fills; "map_wall" is the automap colour
# for revealed wall tiles, matched to the floor's look. Floor 1
# keeps the original look (neutral tint, original band colours).
# Extra custom floors cycle palettes with modulo (floor_palette()).
FLOOR_PALETTES = [
    {"wall_tint": (255, 255, 255), "floor": (38, 28, 22),
     "ceiling": (18, 12, 28), "map_wall": (70, 60, 110)},   # Floor 1: cool grey-violet stone
    {"wall_tint": (255, 190, 135), "floor": (58, 38, 20),
     "ceiling": (28, 17, 10), "map_wall": (150, 95, 55)},    # Floor 2: warm amber / rust
    {"wall_tint": (195, 170, 255), "floor": (36, 24, 48),
     "ceiling": (12, 9, 24), "map_wall": (100, 80, 160)},    # Floor 3: cold violet
]


def floor_palette(floor_index):
    """Palette dict for a floor index, cycling if beyond the list."""
    return FLOOR_PALETTES[floor_index % len(FLOOR_PALETTES)]


def marker_tiles(floor_map):
    """Special tiles that get a billboard marker: (kind, x, y) list.

    Unopened chests, the stairs down ('D'), the healing spring(s)
    ('H'), and — on floors 2+ only — the start tile ('S'), which is
    the stairs back up. Floor 1's 'S' is the dungeon entrance and
    gets no marker. Opened chests draw nothing."""
    tiles = []
    for i, c in enumerate(floor_map.chests):
        if i not in floor_map.opened_chests:
            tiles.append(("chest", c["x"], c["y"]))
    for hx, hy in getattr(floor_map, "heal_tiles", ()):
        tiles.append(("heal", hx, hy))
    if floor_map.stairs:
        tiles.append(("stairs_down", floor_map.stairs[0], floor_map.stairs[1]))
    if floor_map.floor_index > 0:
        tiles.append(("stairs_up", floor_map.start[0], floor_map.start[1]))
    return tiles


def _angle_delta(a, b):
    """Signed smallest angle from b to a, in (-pi, pi]."""
    return (a - b + math.pi) % (2 * math.pi) - math.pi


def visible_markers(floor_map, player, view_w, view_h, zbuffer=None):
    """Project the floor's special tiles into the current view.

    Returns a list of dicts {kind, tile, dist, cx, w, h, bottom}
    sorted far-to-near (draw order), where dist is the perpendicular
    distance (same measure as wall slices), cx the screen centre x,
    w/h the billboard size in pixels and bottom the y of its base
    (the floor line at that distance). Tiles outside the FOV, beyond
    MARKER_RANGE, fully off-screen, or hidden behind a wall at their
    centre column (per zbuffer, a list of per-column perpendicular
    wall distances indexed by screen_x // 2) are omitted. Uses the
    player's *view* position/angle, so markers track the camera
    smoothly during turn/step transitions."""
    base_angle = getattr(player, "view_angle",
                         {0: -math.pi / 2, 1: 0.0, 2: math.pi / 2, 3: math.pi}[player.direction])
    px = getattr(player, "view_x", player.x + 0.5)
    py = getattr(player, "view_y", player.y + 0.5)
    out = []
    for kind, tx, ty in marker_tiles(floor_map):
        dx, dy = tx + 0.5 - px, ty + 0.5 - py
        dist = math.hypot(dx, dy)
        if dist > MARKER_RANGE or dist < 0.1:
            continue
        rel = _angle_delta(math.atan2(dy, dx), base_angle)
        perp = dist * math.cos(rel)
        if perp <= 0.05:
            continue
        # Same screen mapping as render(): camera_x -1..1 across the
        # screen corresponds to -FOV/2..+FOV/2 from the view angle.
        cx = (rel / (FOV / 2) + 1) / 2 * view_w
        line_h = view_h / perp
        wf, hf = MARKER_SIZES[kind]
        w = max(2, int(line_h * wf))
        h = max(2, int(line_h * hf))
        if cx + w / 2 < 0 or cx - w / 2 > view_w:
            continue
        if zbuffer:
            col = min(len(zbuffer) - 1, max(0, int(cx) // 2))
            if zbuffer[col] < perp - 0.2:
                continue  # a wall stands between viewer and marker
        out.append({"kind": kind, "tile": (tx, ty), "dist": perp,
                    "cx": cx, "w": w, "h": h,
                    "bottom": view_h // 2 + int(line_h) // 2})
    out.sort(key=lambda m: -m["dist"])
    return out


class Raycaster:
    def __init__(self, assets=None):
        self.assets = assets
        # Per-column perpendicular wall distances from the last
        # render(), indexed by screen_x // 2 (render casts one ray
        # per 2 pixels). Used to occlude billboard markers.
        self.zbuffer = []

    def cast(self, floor_map, px, py, angle):
        """DDA: return (perpendicular distance, side, map_x, map_y).

        px, py are the player's position in *tile* coordinates
        (tile centre = x + 0.5).  angle is in radians.
        """
        dx, dy = math.cos(angle), math.sin(angle)
        map_x, map_y = int(px), int(py)
        # distance to the next x / y grid line
        delta_x = abs(1 / dx) if dx != 0 else 1e30
        delta_y = abs(1 / dy) if dy != 0 else 1e30
        if dx < 0:
            step_x, side_x = -1, (px - map_x) * delta_x
        else:
            step_x, side_x = 1, (map_x + 1 - px) * delta_x
        if dy < 0:
            step_y, side_y = -1, (py - map_y) * delta_y
        else:
            step_y, side_y = 1, (map_y + 1 - py) * delta_y
        side = 0
        for _ in range(64):  # safety cap
            if side_x < side_y:
                side_x += delta_x
                map_x += step_x
                side = 0
            else:
                side_y += delta_y
                map_y += step_y
                side = 1
            if floor_map.is_wall(map_x, map_y):
                break
        # Perpendicular distance: project onto the camera plane.
        if side == 0:
            dist = (map_x - px + (1 - step_x) / 2) / dx if dx != 0 else 1e30
        else:
            dist = (map_y - py + (1 - step_y) / 2) / dy if dy != 0 else 1e30
        return max(0.05, abs(dist)), side, map_x, map_y

    def render(self, surface, floor_map, player):
        """Draw the 3D view onto `surface` (a pygame Surface)."""
        import pygame
        w, h = surface.get_size()
        pal = floor_palette(floor_map.floor_index)
        # Ceiling / floor (flat bands in the floor's palette colours)
        surface.fill(pal["ceiling"], (0, 0, w, h // 2))
        surface.fill(pal["floor"], (0, h // 2, w, h - h // 2))
        # Render from the player's *view* angle/position, which sweep
        # smoothly during a turn/step. Fall back to the logical
        # facing/tile for players without view state.
        base_angle = getattr(player, "view_angle",
                             {0: -math.pi / 2, 1: 0.0, 2: math.pi / 2, 3: math.pi}[player.direction])
        px = getattr(player, "view_x", player.x + 0.5)
        py = getattr(player, "view_y", player.y + 0.5)
        # One ray per 2 screen pixels is fast enough and looks smooth.
        step = 2
        tex = self.assets.wall_texture_for_floor(floor_map.floor_index) if self.assets else None
        self.zbuffer = []
        for screen_x in range(0, w, step):
            # -FOV/2 .. +FOV/2 across the screen
            camera_x = 2 * screen_x / w - 1
            angle = base_angle + camera_x * (FOV / 2)
            dist, side, _, _ = self.cast(floor_map, px, py, angle)
            self.zbuffer.append(dist)
            # Correct fisheye: dist is already perpendicular, so no
            # extra cos() factor is needed here.
            line_h = int(h / dist)
            y0 = max(0, h // 2 - line_h // 2)
            y1 = min(h, h // 2 + line_h // 2)
            shade = max(0.25, min(1.0, 1.4 / (dist + 0.4)))
            if side == 1:
                shade *= 0.75  # y-facing walls are darker
            if tex is not None:
                # Sample one vertical column of the texture.
                # (Wall hit position is approximated by the ray angle;
                #  a full texture-coordinate calc is in the README notes.)
                col = int((angle % 1.0) * 64) % 64
                try:
                    strip = tex.subsurface((col, 0, 1, 64))
                    strip = pygame.transform.scale(strip, (step, max(1, y1 - y0)))
                    # Shade by blitting a translucent black overlay.
                    surface.blit(strip, (screen_x, y0))
                    if shade < 1.0:
                        overlay = pygame.Surface((step, max(1, y1 - y0)), pygame.SRCALPHA)
                        overlay.fill((0, 0, 0, int((1 - shade) * 255)))
                        surface.blit(overlay, (screen_x, y0))
                    continue
                except Exception:
                    pass  # fall through to flat shading
            tint = pal["wall_tint"]
            color = (int(120 * shade * tint[0] / 255),
                     int(90 * shade * tint[1] / 255),
                     int(150 * shade * tint[2] / 255))
            pygame.draw.line(surface, color, (screen_x, y0), (screen_x, y1), step)


# =====================================================================
# SECTION 9 — assets: import system (files next to this script win)
# =====================================================================
"""Asset loading — the import system.

Scans assets/ at startup:
  assets/textures/walls/*.png|jpg   wall textures (64x64 recommended)
  assets/textures/floors/*.png|jpg  floor textures
  assets/sprites/demons/*.png       demon / enemy sprites (transparent PNG)
  assets/sprites/items/*.png        item sprites
  assets/audio/music/*.ogg|mp3|wav  background music
  assets/audio/sfx/*.wav|ogg|mp3    sound effects
  assets/data/demons.json           demon definitions (overrides builtins)
  assets/maps/floor1.json ...       floor maps (overrides builtins)

Enemy sprites — how importing works:
  * Drop a file in assets/sprites/demons/ and name it after the demon,
    e.g. ``pixie.png`` for Pixie, ``jack_frost.png`` for Jack Frost.
    The name match is case-insensitive and ``-`` / spaces are treated
    as ``_``, so ``Jack-Frost.PNG`` also works.
  * Or point a demon at any file with the ``sprite`` field in
    assets/data/demons.json, e.g. ``"sprite": "my_pixie.png"`` or
    ``"sprite": "boss/minotaur.png"`` (subfolders are scanned).
  * Sprites are *not* stretched: they are fitted inside a 128x128 box
    preserving aspect ratio, horizontally centred and bottom-anchored
    on a transparent canvas (after cropping to the art's
    non-transparent pixels). A tall 64x192 sprite stays tall; a wide
    192x64 sprite stays wide; a short sprite's visible bottom sits on
    the same ground line as a tall one's.
  * Per-demon size: set ``"sprite_scale": 1.5`` (0.25–3.0) and
    optionally ``"sprite_offset_y": -10`` in demons.json to make one
    enemy bigger / sit higher in battle without re-drawing the art.
  * Use ``python tools/import_enemy_sprite.py my_art.png --demon Pixie``
    to copy + validate + register a sprite in one step, or
    ``--new --floor 3`` to create a brand-new enemy from a sprite.

Rule: a missing or invalid user asset NEVER crashes the game. It is
logged as a warning and a procedurally generated placeholder is used.
See tools/import_assets.py for validation, tools/import_enemy_sprite.py
for enemy imports, and README.md for the "Importing Your Own Assets" guide.
"""
import json
import logging
import os
import re
import random

log = logging.getLogger("smt.assets")

IMAGE_EXTS = {".png", ".jpg", ".jpeg"}
AUDIO_EXTS = {".wav", ".ogg", ".mp3"}
WALL_COLORS = [(90, 70, 110), (70, 90, 70), (110, 80, 60), (60, 70, 110)]


def _is_image(name):
    return os.path.splitext(name)[1].lower() in IMAGE_EXTS


def _is_audio(name):
    return os.path.splitext(name)[1].lower() in AUDIO_EXTS


def slugify(name):
    """Demon name -> sprite stem: 'Jack Frost' -> 'jack_frost'.

    Lower-cases, turns spaces / hyphens into underscores, drops any
    other punctuation. Used for every sprite lookup so the filename
    does not have to match the demon name character-for-character.
    """
    name = (name or "").strip().lower()
    name = re.sub(r"[\s\-]+", "_", name)
    name = re.sub(r"[^a-z0-9_]", "", name)
    return name.strip("_")


def _crop_to_content(surf):
    """Crop a surface to the bounding box of its non-transparent pixels.

    A sprite whose art occupies only the top of its image (or floats
    in the middle) would otherwise sit above the ground line in battle
    even though the render bottom-anchors the canvas. Cropping first
    makes the visible bottom of the art the bottom of the canvas.
    Fully opaque images crop to themselves; fully transparent ones
    (or any failure) fall back to the uncropped surface.
    """
    try:
        rect = surf.get_bounding_rect(min_alpha=1)
        if rect.width > 0 and rect.height > 0:
            return surf.subsurface(rect).copy()
    except Exception:
        pass
    return surf


class AssetManager:
    def __init__(self, base_dir=None):
        self.base = base_dir or ASSETS_DIR
        self.base = os.path.abspath(self.base)
        self.warnings = []
        self.wall_textures = {}   # name -> pygame.Surface
        self.floor_textures = {}
        self.demon_sprites = {}  # slug -> Surface (128x128 transparent canvas)
        self.demon_sprite_files = {}  # slug -> full path on disk
        self.demon_sprite_sizes = {}  # slug -> (orig_w, orig_h) before fitting
        self.item_sprites = {}
        self.music = {}           # stem -> path
        self.sfx = {}             # stem -> path
        self.demon_defs = {}      # raw JSON dict
        self.map_defs = {}        # floor_index (0-based) -> dict
        self._pygame = None
        self._tinted_wall_cache = {}  # (texture name, palette idx) -> Surface

    # -- helpers ---------------------------------------------------------
    def warn(self, msg):
        self.warnings.append(msg)
        log.warning(msg)

    def _scan(self, subdir, predicate):
        folder = os.path.join(self.base, subdir)
        out = {}
        if not os.path.isdir(folder):
            return out
        for name in sorted(os.listdir(folder)):
            if predicate(name):
                out[os.path.splitext(name)[0]] = os.path.join(folder, name)
        return out

    def _scan_recursive(self, subdir, predicate):
        """Scan a folder and its subfolders; key is the file stem.

        Lets enemy sprites live in subfolders, e.g.
        assets/sprites/demons/boss/minotaur.png — the lookup still
        finds it as ``minotaur``. First file wins on a stem clash.
        """
        folder = os.path.join(self.base, subdir)
        out = {}
        if not os.path.isdir(folder):
            return out
        for root, _dirs, files in os.walk(folder):
            for name in sorted(files):
                if predicate(name):
                    stem = os.path.splitext(name)[0]
                    out.setdefault(stem, os.path.join(root, name))
        return out

    def _load_image(self, path, size=(64, 64), preserve_aspect=False):
        """Load an image, or return a procedural placeholder on failure.

        With preserve_aspect=True (enemy sprites) the image is first
        cropped to its non-transparent content, then scaled to *fit
        inside* ``size`` without stretching, then placed on a
        transparent canvas of ``size`` — horizontally centred,
        vertically bottom-anchored, so the art's visible bottom sits
        on the ground line in battle no matter how tall the art is.
        Without it (wall/floor textures) it is scaled to exactly
        ``size``, as before.
        """
        try:
            import pygame
            surf = pygame.image.load(path)
            if pygame.display.get_surface() is not None:
                surf = surf.convert_alpha()
            if preserve_aspect:
                surf = _crop_to_content(surf)
                orig_w, orig_h = surf.get_size()
                if orig_w <= 0 or orig_h <= 0:
                    raise ValueError("image has no size")
                scale = min(size[0] / orig_w, size[1] / orig_h)
                new_w = max(1, int(orig_w * scale))
                new_h = max(1, int(orig_h * scale))
                # Plain scale, not smoothscale: this is pixel art, and
                # smoothing blurs it (and bleeds alpha at the edges).
                fitted = pygame.transform.scale(surf, (new_w, new_h)) if scale != 1.0 else surf
                canvas = pygame.Surface(size, pygame.SRCALPHA)
                canvas.blit(fitted, ((size[0] - new_w) // 2, size[1] - new_h))
                return canvas
            return pygame.transform.scale(surf, size)
        except Exception as exc:  # noqa: BLE001 - any bad file must not crash
            self.warn(f"Could not load image {path}: {exc}; using placeholder.")
            return self.placeholder_surface(size, path)

    def _original_size(self, path):
        """Original (w, h) of an image file, without loading it in pygame."""
        try:
            from PIL import Image
            with Image.open(path) as im:
                return im.size
        except Exception:
            pass
        try:
            import pygame
            return pygame.image.load(path).get_size()
        except Exception:
            return (128, 128)

    def placeholder_surface(self, size, seed_text=""):
        """Procedural brick / noise texture, deterministic per filename."""
        import pygame
        rng = random.Random(seed_text)
        surf = pygame.Surface(size)
        base = WALL_COLORS[rng.randrange(len(WALL_COLORS))]
        surf.fill(base)
        # brick lines
        for y in range(0, size[1], 16):
            pygame.draw.line(surf, (0, 0, 0), (0, y), (size[0], y), 1)
            for x in range(0, size[0], 32):
                off = 16 if (y // 16) % 2 else 0
                pygame.draw.line(surf, (0, 0, 0), (x + off, y), (x + off, y + 16), 1)
        for _ in range(40):
            x, y = rng.randrange(size[0]), rng.randrange(size[1])
            shade = rng.randrange(-20, 21)
            c = tuple(max(0, min(255, v + shade)) for v in base)
            surf.set_at((x, y), c)
        return surf

    def demon_placeholder(self, name, color, size=(128, 128)):
        """Simple ghost-like sprite for a demon with no custom art.

        The ghost is drawn in the middle of the canvas, then cropped
        to its content and bottom-anchored — the same treatment loaded
        sprites get — so placeholders also stand on the ground line.
        """
        import pygame
        surf = pygame.Surface(size, pygame.SRCALPHA)
        r, g, b = color
        pygame.draw.ellipse(surf, (r, g, b), (size[0] // 4, size[1] // 4, size[0] // 2, size[1] // 2))
        pygame.draw.circle(surf, (255, 255, 255), (size[0] // 2 - 14, size[1] // 2 - 8), 6)
        pygame.draw.circle(surf, (255, 255, 255), (size[0] // 2 + 14, size[1] // 2 - 8), 6)
        pygame.draw.circle(surf, (0, 0, 0), (size[0] // 2 - 14, size[1] // 2 - 8), 3)
        pygame.draw.circle(surf, (0, 0, 0), (size[0] // 2 + 14, size[1] // 2 - 8), 3)
        art = _crop_to_content(surf)
        canvas = pygame.Surface(size, pygame.SRCALPHA)
        canvas.blit(art, ((size[0] - art.get_width()) // 2, size[1] - art.get_height()))
        return canvas

    # -- loading ---------------------------------------------------------
    def load_all(self):
        import pygame  # local import: assets.py is importable without pygame for tests
        self._pygame = pygame
        for stem, path in self._scan("textures/walls", _is_image).items():
            self.wall_textures[stem] = self._load_image(path, (64, 64))
        for stem, path in self._scan("textures/floors", _is_image).items():
            self.floor_textures[stem] = self._load_image(path, (64, 64))
        # Enemy sprites: recursive scan, aspect preserved, keyed by slug.
        for stem, path in self._scan_recursive("sprites/demons", _is_image).items():
            key = slugify(stem)
            self.demon_sprites[key] = self._load_image(path, (128, 128), preserve_aspect=True)
            self.demon_sprite_files[key] = path
            self.demon_sprite_sizes[key] = self._original_size(path)
        for stem, path in self._scan("sprites/items", _is_image).items():
            self.item_sprites[stem] = self._load_image(path, (32, 32))
        self.music = self._scan("audio/music", _is_audio)
        self.sfx = self._scan("audio/sfx", _is_audio)
        # No audio files next to the single file? Synthesised audio
        # (Section 1) stands in; AudioManager recognises "synth:*".
        if not self.music:
            self.music = {"dungeon": "synth:dungeon"}
        for _name in ("chest", "encounter"):
            self.sfx.setdefault(_name, f"synth:{_name}")
        self.demon_defs = self._load_json("data/demons.json", required=False)
        if not self.demon_defs:
            self.demon_defs = copy.deepcopy(EMBEDDED_DEMON_JSON)
        for i in range(1, 10):
            data = self._load_json(f"maps/floor{i}.json", required=False)
            if data:
                self.map_defs[i - 1] = data
            elif i - 1 < len(EMBEDDED_MAPS):
                self.map_defs[i - 1] = copy.deepcopy(EMBEDDED_MAPS[i - 1])
        if not self.wall_textures:
            self.wall_textures["stone"] = self.placeholder_surface((64, 64), "stone")
        # Precompute the per-floor tinted wall textures (one copy per
        # texture per palette) so rendering never tints per column.
        for _name in list(self.wall_textures):
            for _idx in range(len(FLOOR_PALETTES)):
                self.wall_texture_for_floor(_idx, _name)
        return self

    def _load_json(self, rel, required=True):
        path = os.path.join(self.base, rel)
        if not os.path.exists(path):
            if required:
                self.warn(f"Missing {rel}; using built-in defaults.")
            return {}
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("top level must be a JSON object")
            return data
        except Exception as exc:  # noqa: BLE001
            self.warn(f"Invalid JSON in {rel}: {exc}; using built-in defaults.")
            return {}

    # -- lookups ---------------------------------------------------------
    def wall_texture(self, name="stone"):
        return self.wall_textures.get(name) or next(iter(self.wall_textures.values()))

    def wall_texture_for_floor(self, floor_index, name="stone"):
        """Wall texture tinted for a floor's palette (cached).

        The palette tint (FLOOR_PALETTES in raycaster.py) is
        multiplied into a copy of the base texture once — precomputed
        for every texture/palette in load_all, built lazily here if
        needed — so render() never pays a per-column tint cost. A
        neutral tint returns the base texture itself. Shipped,
        procedural and user-supplied textures all go through the
        same path, so floors stay distinct whatever art is loaded.
        """
        pal_idx = floor_index % len(FLOOR_PALETTES)
        key = (name, pal_idx)
        if key not in self._tinted_wall_cache:
            base = self.wall_texture(name)
            tint = FLOOR_PALETTES[pal_idx]["wall_tint"]
            if base is None or tint == (255, 255, 255):
                self._tinted_wall_cache[key] = base
            else:
                import pygame
                tinted = base.copy()
                tinted.fill(tint + (255,), special_flags=pygame.BLEND_MULT)
                self._tinted_wall_cache[key] = tinted
        return self._tinted_wall_cache[key]

    def demon_sprite(self, demon):
        """Surface for a demon, or a placeholder if it has no art.

        Lookup order: the ``sprite`` field in its definition (stem,
        slugified, so ``Jack-Frost.PNG`` / ``boss/minotaur.png`` both
        work), then the slug of the demon name. Matching is
        case-insensitive throughout.
        """
        surf = self._find_demon_sprite(demon)
        if surf is not None:
            return surf
        return self.demon_placeholder(demon.name, demon.color)

    def _find_demon_sprite(self, demon):
        candidates = []
        sprite_field = getattr(demon, "sprite", "") or ""
        if sprite_field:
            # "boss/minotaur.png" -> "minotaur"; "my_pixie.PNG" -> "my_pixie"
            base = sprite_field.replace("\\", "/").rsplit("/", 1)[-1]
            candidates.append(slugify(os.path.splitext(base)[0]))
            candidates.append(slugify(sprite_field))
        candidates.append(slugify(getattr(demon, "name", "")))
        for key in candidates:
            if key and key in self.demon_sprites:
                return self.demon_sprites[key]
        # Last resort: case-insensitive scan (covers odd filenames).
        wanted = {c for c in candidates if c}
        for key, surf in self.demon_sprites.items():
            if key.lower() in wanted:
                return surf
        return None

    def demon_sprite_info(self, demon):
        """Details for battle rendering: surface, original size, scale.

        Returns ``{"surface": ..., "original_size": (w, h),
        "scale": float, "offset_y": int, "has_custom_sprite": bool}``.
        ``scale`` / ``offset_y`` come from the demon's definition
        (``sprite_scale`` / ``sprite_offset_y`` in demons.json).
        """
        surf = self._find_demon_sprite(demon)
        has_custom = surf is not None
        if surf is None:
            surf = self.demon_placeholder(demon.name, demon.color)
        key = None
        sprite_field = getattr(demon, "sprite", "") or ""
        if sprite_field:
            base = sprite_field.replace("\\", "/").rsplit("/", 1)[-1]
            key = slugify(os.path.splitext(base)[0])
        if key not in self.demon_sprite_sizes:
            key = slugify(getattr(demon, "name", ""))
        return {
            "surface": surf,
            "original_size": self.demon_sprite_sizes.get(key, (128, 128)),
            "scale": float(getattr(demon, "sprite_scale", 1.0) or 1.0),
            "offset_y": int(getattr(demon, "sprite_offset_y", 0) or 0),
            "has_custom_sprite": has_custom,
        }

    def list_inventory(self):
        return {
            "wall_textures": sorted(self.wall_textures),
            "floor_textures": sorted(self.floor_textures),
            "demon_sprites": sorted(self.demon_sprites),
            "demon_sprite_sizes": dict(self.demon_sprite_sizes),
            "item_sprites": sorted(self.item_sprites),
            "music": sorted(self.music),
            "sfx": sorted(self.sfx),
            "custom_demons": sorted(self.demon_defs),
            "custom_maps": sorted(self.map_defs),
            "warnings": list(self.warnings),
        }


# =====================================================================
# SECTION 10 — audio (pygame.mixer wrapper; synth fallback, never crashes)
# =====================================================================
log = logging.getLogger("smt.audio")


class AudioManager:
    def __init__(self, assets=None):
        self.assets = assets
        self.enabled = False
        self._sounds = {}
        try:
            import pygame
            if pygame.mixer.get_init() is None:
                pygame.mixer.init()
            self.enabled = True
        except Exception as exc:  # noqa: BLE001
            log.warning("Audio disabled: %s", exc)

    def _music_source(self, name):
        """Return ('file', path) or ('synth', BytesIO) for a music track."""
        path = None
        if self.assets:
            path = self.assets.music.get(name) or next(iter(self.assets.music.values()), None)
        if not path:
            return None
        if isinstance(path, str) and path.startswith("synth:"):
            return ("synth", _SYNTH_MUSIC[path.split(":", 1)[1]]())
        return ("file", path)

    def play_music(self, name="dungeon"):
        if not self.enabled or not self.assets:
            return
        src = self._music_source(name)
        if not src:
            return
        kind, obj = src
        try:
            import pygame
            pygame.mixer.music.load(obj)
            pygame.mixer.music.play(-1)
        except Exception as exc:  # noqa: BLE001
            # The browser (pygbag) build cannot load music from an
            # in-memory BytesIO; writing the synth WAV to a real file
            # and loading by path works there. Desktop never reaches
            # this fallback (BytesIO load succeeds), so desktop
            # behaviour is unchanged.
            if kind != "synth":
                log.warning("Could not play music %s: %s", name, exc)
                return
            try:
                import pygame
                obj.seek(0)
                # Extension built dynamically: pygbag rewrites ".wav"
                # literals to ".ogg" when packaging, which would
                # mislabel these WAV bytes in the browser build.
                tmp_music = "synth_music" + ".w" + "av"
                with open(tmp_music, "wb") as fh:
                    fh.write(obj.read())
                pygame.mixer.music.load(tmp_music)
                pygame.mixer.music.play(-1)
            except Exception as exc2:  # noqa: BLE001
                log.warning("Could not play music %s: %s", name, exc2)

    def play_sfx(self, name):
        if not self.enabled or not self.assets:
            return
        path = self.assets.sfx.get(name)
        if not path:
            return
        try:
            import pygame
            if name not in self._sounds:
                if isinstance(path, str) and path.startswith("synth:"):
                    self._sounds[name] = pygame.mixer.Sound(_SYNTH_SFX[path.split(":", 1)[1]]())
                else:
                    self._sounds[name] = pygame.mixer.Sound(path)
            self._sounds[name].play()
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not play sfx %s: %s", path, exc)

    def stop_music(self):
        if self.enabled:
            try:
                import pygame
                pygame.mixer.music.stop()
            except Exception:
                pass



# =====================================================================
# SECTION 11 — save / load (save.json next to this file)
# =====================================================================
"""Save / load: plain JSON in the project folder (save.json)."""
import json
import os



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


# =====================================================================
# SECTION 12 — game orchestration (title/explore/battle/win)
# =====================================================================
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
import logging
import random

import pygame


log = logging.getLogger("smt.game")
SCREEN_W, SCREEN_H = 960, 540
BATTLE_MENU = ["FIGHT", "SKILL", "TALK", "ITEM", "ANALYZE", "FLEE"]
DEMON_MENU = ["FIGHT", "SKILL", "DEFEND"]
TALK_MENU = ["Be friendly", "Offer 20 Macca", "Threaten"]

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
            self._stash_opened()
            self._stash_visited()
            save_game(self.party, self.floor_index, self.player,
                      opened_chests=self._opened_by_floor,
                      visited_tiles=self._visited_by_floor)
            self.log_lines.append("Game saved.")
            return
        elif key in (pygame.K_F9, pygame.K_9):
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

    # -- main loop ---------------------------------------------------------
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


# =====================================================================
# SECTION 13 — CLI: import enemy sprites, check / list assets
# =====================================================================
# Adapted from tools/import_enemy_sprite.py and tools/import_assets.py
# in the multi-file project, re-pointed at this single file:
#   sprites -> <this dir>/assets/sprites/demons/<slug>.png
#   demons.json -> <this dir>/assets/data/demons.json (created if needed)
#   --new also edits ENCOUNTER_TABLE in *this file* (like the old tool
#   edited src/battle.py), so the new demon can actually appear.
# Sprites are fitted, not stretched (see AssetManager._load_image).

_CLI_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}
_CLI_SPRITES_DIR = os.path.join(ASSETS_DIR, "sprites", "demons")
_CLI_DEMONS_JSON = os.path.join(ASSETS_DIR, "data", "demons.json")


def _cli_load_demon_defs():
    if not os.path.exists(_CLI_DEMONS_JSON):
        return {}
    try:
        with open(_CLI_DEMONS_JSON, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001
        print(f"Warning: could not read {_CLI_DEMONS_JSON}: {exc}")
        return {}


def _cli_known_demon_names():
    return set(_cli_load_demon_defs()) | set(BUILTIN_DEMONS)


def _cli_check_image(path):
    warnings, info = [], {}
    if not os.path.isfile(path):
        return False, [f"Not a file: {path}"], info
    ext = os.path.splitext(path)[1].lower()
    if ext not in _CLI_IMAGE_EXTS:
        return False, [f"Unsupported extension {ext!r} — use .png (best), .jpg, .bmp or .gif"], info
    try:
        from PIL import Image
    except ImportError:
        warnings.append("Pillow not installed — image contents not verified (install it for full checks).")
        return True, warnings, info
    try:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            info["size"] = im.size
            info["mode"] = im.mode
            info["has_alpha"] = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
            w, h = im.size
            if w > 512 or h > 512:
                warnings.append(f"Large image ({w}x{h}) — will be scaled down to fit; 128–256px is ideal.")
            if w < 32 or h < 32:
                warnings.append(f"Small image ({w}x{h}) — will look blurry scaled up; 128x128+ is ideal.")
            if not info["has_alpha"]:
                warnings.append("No transparency (opaque background). For a clean look, save as a transparent PNG.")
            if w != h:
                warnings.append(f"Non-square ({w}x{h}) — fine, the game fits it without stretching.")
    except Exception as exc:  # noqa: BLE001
        return False, [f"Unreadable image: {exc}"], info
    return True, warnings, info


def _cli_copy_sprite(src, demon_name, force=False):
    slug = slugify(demon_name)
    if not slug:
        raise SystemExit("Could not work out a filename from the demon name — give --demon 'Name'.")
    os.makedirs(_CLI_SPRITES_DIR, exist_ok=True)
    dest = os.path.join(_CLI_SPRITES_DIR, f"{slug}.png")
    if os.path.exists(dest) and not force:
        backup = dest + ".bak"
        shutil.copy2(dest, backup)
        print(f"Backed up existing sprite to {os.path.relpath(backup, BASE_DIR)}")
    ext = os.path.splitext(src)[1].lower()
    if ext == ".png":
        shutil.copy2(src, dest)
    else:
        try:
            from PIL import Image
            with Image.open(src) as im:
                im.convert("RGBA").save(dest)
            print(f"Converted {ext} -> PNG (transparency preserved where present).")
        except ImportError:
            shutil.copy2(src, dest)
            print(f"Pillow not installed — copied {ext} as-is; rename to .png for best results.")
    return dest


def _cli_ensure_demon_entry(demon_name, sprite_file, args):
    defs = _cli_load_demon_defs()
    entry = dict(defs.get(demon_name, {}))
    entry["sprite"] = sprite_file
    if args.new or demon_name not in defs:
        entry.setdefault("level", args.level)
        entry.setdefault("hp", args.hp)
        entry.setdefault("mp", args.mp)
        entry.setdefault("attack", args.attack)
        entry.setdefault("defense", args.defense)
        entry.setdefault("exp", args.exp)
        entry.setdefault("macca", args.macca)
        entry.setdefault("skills", args.skills)
        entry.setdefault("weak", args.weak)
        entry.setdefault("resist", args.resist)
        entry.setdefault("color", args.color)
        entry.setdefault("talk", args.talk)
    if getattr(args, "scale", None) is not None:
        entry["sprite_scale"] = args.scale
    if getattr(args, "offset_y", None) is not None:
        entry["sprite_offset_y"] = args.offset_y
    if entry == defs.get(demon_name):
        return False
    defs[demon_name] = entry
    os.makedirs(os.path.dirname(_CLI_DEMONS_JSON), exist_ok=True)
    with open(_CLI_DEMONS_JSON, "w", encoding="utf-8") as f:
        json.dump(defs, f, indent=2, sort_keys=True)
        f.write("\n")
    return True


def _cli_add_to_encounters(demon_name, floor):
    """Add demon_name to ENCOUNTER_TABLE[floor-1] in *this* file."""
    path = os.path.abspath(__file__)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if f'"{demon_name}"' in text:
        return False
    idx = floor - 1
    pattern = re.compile(rf"^(\s*{idx}:\s*\[)([^\]]*)(\],)", re.MULTILINE)
    m = pattern.search(text)
    if not m:
        print(f"Warning: could not find floor {floor} in ENCOUNTER_TABLE — add it by hand.")
        return False
    inner = m.group(2).strip()
    new_inner = f'{inner}, "{demon_name}"' if inner else f'"{demon_name}"'
    text = text[: m.start()] + f"{m.group(1)}{new_inner}{m.group(3)}" + text[m.end():]
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return True


def _cli_scan_assets():
    found, missing, problems = {}, [], []
    for sub in ["textures/walls", "textures/floors", "sprites/demons",
                "sprites/items", "audio/music", "audio/sfx"]:
        folder = os.path.join(ASSETS_DIR, sub)
        files = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
        found[sub] = files
        if sub == "textures/walls" and not files:
            missing.append("No wall textures — procedural placeholders will be used")
        if sub == "sprites/demons" and not files:
            missing.append("No demon sprites — procedural placeholders will be used")
    for rel in ["data/demons.json", "maps/floor1.json", "maps/floor2.json", "maps/floor3.json"]:
        path = os.path.join(ASSETS_DIR, rel)
        if not os.path.exists(path):
            missing.append(f"Missing {rel} (embedded defaults will be used)")
            continue
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if rel.endswith("demons.json") and not isinstance(data, dict):
                problems.append(f"{rel}: top level must be a JSON object")
            if "maps/" in rel and "grid" not in data:
                problems.append(f"{rel}: missing 'grid'")
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{rel}: invalid JSON: {exc}")
    try:
        from PIL import Image
        for sub in ["textures/walls", "sprites/demons"]:
            for name in found.get(sub, []):
                try:
                    with Image.open(os.path.join(ASSETS_DIR, sub, name)) as im:
                        im.verify()
                except Exception as exc:  # noqa: BLE001
                    problems.append(f"{sub}/{name}: unreadable image: {exc}")
    except ImportError:
        problems.append("Pillow not installed — image contents not verified (filenames only).")
    return found, missing, problems


def _cli_check_or_list_assets(check=False):
    found, missing, problems = _cli_scan_assets()
    print("== Assets found ==")
    for sub, files in found.items():
        print(f"  {sub}/: {', '.join(files) if files else '(empty — embedded/synthesised defaults will be used)'}")
    if missing:
        print("\n== Missing (embedded defaults will be used) ==")
        for m in missing:
            print(f"  - {m}")
    if problems:
        print("\n== Problems ==")
        for p in problems:
            print(f"  ! {p}")
    else:
        print("\nNo problems found.")
    # Missing files are NOT failures here: embedded defaults cover them.
    return 1 if (check and problems) else 0


def _cli_import_sprite(argv):
    ap = argparse.ArgumentParser(description="Import an enemy sprite into the single-file game.")
    ap.add_argument("source", nargs="?", help="image file to import")
    ap.add_argument("--import-sprite", dest="import_sprite", default=None,
                    help="image file to import (same as the positional source)")
    ap.add_argument("--demon", help="demon name, e.g. 'Pixie' or 'Jack Frost' (default: filename stem)")
    ap.add_argument("--new", action="store_true", help="create a new demon entry (with --level/--hp/... if given)")
    ap.add_argument("--floor", type=int, default=3, choices=[1, 2, 3],
                    help="floor to add a new demon's encounters to (default 3)")
    ap.add_argument("--level", type=int, default=4)
    ap.add_argument("--hp", type=int, default=40)
    ap.add_argument("--mp", type=int, default=10)
    ap.add_argument("--attack", type=int, default=12)
    ap.add_argument("--defense", type=int, default=5)
    ap.add_argument("--exp", type=int, default=25)
    ap.add_argument("--macca", type=int, default=30)
    ap.add_argument("--skills", nargs="*", default=["Attack"])
    ap.add_argument("--weak", nargs="*", default=[])
    ap.add_argument("--resist", nargs="*", default=[])
    ap.add_argument("--color", nargs=3, type=int, default=[200, 200, 200])
    ap.add_argument("--talk", default="...")
    ap.add_argument("--scale", type=float, default=None, help="sprite_scale in demons.json, e.g. 1.5")
    ap.add_argument("--offset-y", type=int, default=None, dest="offset_y")
    ap.add_argument("--force", action="store_true", help="overwrite without keeping a .bak backup")
    ap.add_argument("--check", action="store_true", help="validate only, do not import")
    ap.add_argument("--list", action="store_true", help="list known demons and their sprites")
    args = ap.parse_args(argv)

    if args.list:
        for name in sorted(_cli_known_demon_names()):
            slug = slugify(name)
            path = os.path.join(_CLI_SPRITES_DIR, f"{slug}.png")
            print(f"  {name:<14} {'FOUND ' + slug + '.png' if os.path.exists(path) else 'no sprite yet'}")
        return 0

    source = args.import_sprite or args.source
    if not source:
        ap.print_help()
        return 1
    ok, warnings, info = _cli_check_image(source)
    if info.get("size"):
        print(f"Image: {info['size'][0]}x{info['size'][1]}  mode={info.get('mode')}  "
              f"transparent={'yes' if info.get('has_alpha') else 'no'}")
    for w in warnings:
        print(f"  ! {w}")
    if not ok:
        return 1
    if args.check:
        print("Check passed — nothing imported (--check).")
        return 0

    demon_name = args.demon
    if not demon_name:
        stem = os.path.splitext(os.path.basename(source))[0]
        known = {slugify(n): n for n in _cli_known_demon_names()}
        demon_name = known.get(slugify(stem), stem.replace("_", " ").title())

    dest = _cli_copy_sprite(source, demon_name, force=args.force)
    print(f"Imported {source} -> {os.path.relpath(dest, BASE_DIR)}  (enemy: {demon_name})")
    changed = _cli_ensure_demon_entry(demon_name, os.path.basename(dest), args)
    if changed:
        print(f"Updated assets/data/demons.json: {demon_name} now points at {os.path.basename(dest)}"
              + (f" with sprite_scale={args.scale}" if args.scale is not None else ""))
    else:
        print(f"assets/data/demons.json already points at {os.path.basename(dest)} for {demon_name}.")
    if args.new:
        if _cli_add_to_encounters(demon_name, args.floor):
            print(f"Added {demon_name} to Floor {args.floor} encounters (ENCOUNTER_TABLE in this file).")
        else:
            print(f"{demon_name} is already in ENCOUNTER_TABLE — check its encounter floor there.")
    print("\nDone. Restart the game to see it in battle.")
    return 0


def _is_cli_invocation(argv):
    return bool(argv) and (argv[0] in ("--import-sprite", "--check-assets", "--list-assets")
                           or "--import-sprite" in argv or "--check-assets" in argv
                           or "--list-assets" in argv or "--list" in argv)


# =====================================================================
# SECTION 14 — entry point
# =====================================================================

async def main():
    argv = sys.argv[1:]
    if _is_cli_invocation(argv):
        if "--check-assets" in argv or "--list-assets" in argv:
            check = "--check-assets" in argv
            sys.exit(_cli_check_or_list_assets(check=check))
        # --import-sprite / --list / positional sprite import
        sys.exit(_cli_import_sprite(argv))
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    assets = AssetManager().load_all()
    if assets.warnings:
        for w in assets.warnings:
            logging.warning(w)
    print("Loaded assets:", assets.list_inventory())
    game = Game(assets=assets)
    await game.run()


if __name__ == "__main__":
    asyncio.run(main())
