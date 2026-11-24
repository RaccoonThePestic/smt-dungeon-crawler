"""The hero: grid position + facing, SMT-style step movement.

Movement is still grid-based underneath — the logical tile (x, y) and
facing (direction 0..3) change the instant a key is pressed, so
encounters, chests, stairs and the automap all see the new tile
immediately.  What the player *sees* is smoothed on top of that:
``view_angle`` sweeps from the old facing to the new one over
TURN_DURATION instead of cutting, and ``view_x`` / ``view_y`` slide
from the old tile centre to the new one over MOVE_DURATION.
The raycaster renders from the view values, never the logical ones,
so a turn or step animates instead of snapping.
"""
from __future__ import annotations
import math

# Directions: 0 = north (-y), 1 = east (+x), 2 = south (+y), 3 = west (-x)
DIR_VECTORS = [(0, -1), (1, 0), (0, 1), (-1, 0)]
DIR_NAMES = ["North", "East", "South", "West"]
DIR_ANGLES = {0: -math.pi / 2, 1: 0.0, 2: math.pi / 2, 3: math.pi}

TURN_DURATION = 0.22  # seconds to sweep 90 degrees
MOVE_DURATION = 0.18  # seconds to slide one tile


def _smoothstep(t):
    """Ease in-out: slow at both ends, fastest in the middle."""
    return t * t * (3 - 2 * t)


def _ease_out(t):
    """Ease out: fast start, gentle stop (good for a step)."""
    return 1 - (1 - t) ** 3


def _shortest_delta(from_angle, to_angle):
    """Signed angle delta in (-pi, pi], so turning West -> North
    sweeps +90 degrees instead of spinning -270."""
    return (to_angle - from_angle + math.pi) % (2 * math.pi) - math.pi


class Player:
    def __init__(self, x=1, y=1, direction=1):
        self.x = x
        self.y = y
        self.direction = direction  # 0..3
        self.steps = 0
        # Visual state: what the camera actually shows right now.
        self.view_angle = DIR_ANGLES[direction]
        self.view_x = x + 0.5
        self.view_y = y + 0.5
        self._turn_from = self.view_angle
        self._turn_delta = 0.0
        self._turn_t = 1.0  # 1.0 == turn finished
        self._move_from = (self.view_x, self.view_y)
        self._move_to = (self.view_x, self.view_y)
        self._move_t = 1.0  # 1.0 == step finished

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
        # so pressing turn twice sweeps a smooth 180 degrees instead
        # of jumping or dropping the second press.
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
            # Slide from the camera's current spot, even mid-step.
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
