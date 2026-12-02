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
from __future__ import annotations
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
        # smoothly during a turn/step (see player.py). Fall back to the
        # logical facing/tile for players without view state.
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
