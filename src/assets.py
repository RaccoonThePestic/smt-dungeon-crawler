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
from __future__ import annotations
import json
import logging
import os
import re
import random

from .raycaster import FLOOR_PALETTES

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
        self.base = base_dir or os.path.join(os.path.dirname(__file__), "..", "assets")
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
        self.demon_defs = self._load_json("data/demons.json")
        for i in range(1, 10):
            data = self._load_json(f"maps/floor{i}.json", required=False)
            if data:
                self.map_defs[i - 1] = data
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
