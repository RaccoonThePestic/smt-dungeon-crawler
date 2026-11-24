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


class Raycaster:
    def __init__(self, assets=None):
        self.assets = assets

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
        # Ceiling / floor
        surface.fill((18, 12, 28), (0, 0, w, h // 2))
        surface.fill((38, 28, 22), (0, h // 2, w, h - h // 2))
        # Render from the player's *view* angle/position, which sweep
        # smoothly during a turn/step (see player.py). Fall back to the
        # logical facing/tile for players without view state.
        base_angle = getattr(player, "view_angle",
                             {0: -math.pi / 2, 1: 0.0, 2: math.pi / 2, 3: math.pi}[player.direction])
        px = getattr(player, "view_x", player.x + 0.5)
        py = getattr(player, "view_y", player.y + 0.5)
        # One ray per 2 screen pixels is fast enough and looks smooth.
        step = 2
        tex = self.assets.wall_texture() if self.assets else None
        for screen_x in range(0, w, step):
            # -FOV/2 .. +FOV/2 across the screen
            camera_x = 2 * screen_x / w - 1
            angle = base_angle + camera_x * (FOV / 2)
            dist, side, _, _ = self.cast(floor_map, px, py, angle)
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
            color = (int(120 * shade), int(90 * shade), int(150 * shade))
            pygame.draw.line(surface, color, (screen_x, y0), (screen_x, y1), step)
