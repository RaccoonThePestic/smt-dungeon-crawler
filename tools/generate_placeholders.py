#!/usr/bin/env python3
"""Generate procedural placeholder assets (no copyrighted art).

Creates brick wall textures, floor textures and simple ghost-like
demon sprites with PIL, so the game runs out of the box.  Re-run
any time to restore defaults:
    python tools/generate_placeholders.py
User files are NOT overwritten unless --force is passed.
"""
import argparse
import os
import random

try:
    from PIL import Image, ImageDraw
except ImportError as exc:
    raise SystemExit(f"Pillow is required for this tool: {exc}")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WALLS = {"stone": (90, 70, 110), "moss": (70, 90, 70), "brick": (110, 80, 60), "dark": (60, 70, 110)}
DEMONS = {
    "pixie": (255, 170, 220), "kodama": (170, 230, 140), "slime": (120, 200, 255),
    "jack_frost": (190, 225, 255), "zombie": (140, 180, 120), "angel": (255, 240, 180),
    "minotaur": (200, 90, 70), "pyro_jack": (255, 150, 60), "high_pixie": (255, 120, 200),
    "mothman": (120, 100, 180),
}
ITEMS = {"medicine": (255, 80, 80), "life_stone": (120, 255, 120), "bead": (120, 180, 255)}


def wall(path, base):
    rng = random.Random(path)
    img = Image.new("RGB", (64, 64), base)
    d = ImageDraw.Draw(img)
    for y in range(0, 64, 16):
        d.line([(0, y), (64, y)], fill=(0, 0, 0))
        for x in range(0, 64, 32):
            off = 16 if (y // 16) % 2 else 0
            d.line([(x + off, y), (x + off, y + 16)], fill=(0, 0, 0))
    for _ in range(80):
        x, y = rng.randrange(64), rng.randrange(64)
        shade = rng.randrange(-25, 26)
        img.putpixel((x, y), tuple(max(0, min(255, v + shade)) for v in base))
    img.save(path)


def demon_sprite(path, color):
    img = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([32, 32, 96, 96], fill=color + (255,))
    d.ellipse([50, 50, 62, 62], fill=(255, 255, 255, 255))
    d.ellipse([66, 50, 78, 62], fill=(255, 255, 255, 255))
    d.ellipse([53, 53, 59, 59], fill=(0, 0, 0, 255))
    d.ellipse([69, 53, 75, 59], fill=(0, 0, 0, 255))
    d.arc([48, 70, 80, 90], 0, 180, fill=(0, 0, 0, 255), width=3)
    img.save(path)


def item_sprite(path, color):
    img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle([10, 4, 22, 28], fill=color + (255,), outline=(0, 0, 0, 255))
    d.rectangle([13, 12, 19, 20], fill=(255, 255, 255, 255))
    img.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="overwrite existing files")
    args = ap.parse_args()
    made = []
    for name, color in WALLS.items():
        p = os.path.join(ROOT, "assets", "textures", "walls", f"{name}.png")
        if args.force or not os.path.exists(p):
            wall(p, color); made.append(p)
    for name in ("stone", "wood"):
        p = os.path.join(ROOT, "assets", "textures", "floors", f"{name}.png")
        if args.force or not os.path.exists(p):
            wall(p, (60, 50, 40) if name == "wood" else (70, 70, 80)); made.append(p)
    for name, color in DEMONS.items():
        p = os.path.join(ROOT, "assets", "sprites", "demons", f"{name}.png")
        if args.force or not os.path.exists(p):
            demon_sprite(p, color); made.append(p)
    for name, color in ITEMS.items():
        p = os.path.join(ROOT, "assets", "sprites", "items", f"{name}.png")
        if args.force or not os.path.exists(p):
            item_sprite(p, color); made.append(p)
    print(f"Generated {len(made)} placeholder asset(s).")
    for p in made:
        print(" ", os.path.relpath(p, ROOT))


if __name__ == "__main__":
    main()
