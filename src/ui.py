"""UI helpers: text, panels, menus, automap, status panel."""
from __future__ import annotations
import pygame

from .party import STAT_POINT_GAINS, STAT_POINT_LABELS, STAT_POINT_ORDER
from .raycaster import floor_palette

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

