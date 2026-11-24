#!/usr/bin/env python3
"""Import an enemy sprite — the one-command way to add / replace enemy art.

Usage:
  # Replace an existing enemy's sprite (Pixie, Jack Frost, Mothman, ...)
  python tools/import_enemy_sprite.py my_pixie.png --demon Pixie

  # Import art for an enemy defined in assets/data/demons.json already
  python tools/import_enemy_sprite.py goblin.png --demon Goblin

  # Create a brand-new enemy from a sprite, in one step:
  #   - copies the art to assets/sprites/demons/goblin.png
  #   - adds a Goblin entry to assets/data/demons.json (with your stats)
  #   - adds Goblin to the Floor 3 encounter table in src/battle.py
  python tools/import_enemy_sprite.py goblin.png --new --floor 3 \\
      --level 4 --hp 40 --attack 12 --scale 1.2

  # Just check a file without importing it
  python tools/import_enemy_sprite.py my_art.png --check

  # Make a contact sheet of every enemy sprite, to eyeball your imports
  python tools/import_enemy_sprite.py --preview
  python tools/import_enemy_sprite.py --preview --preview-out preview.png

What it does for you:
  * Validates the image (readable, size, transparency). A JPG or an
    opaque-background PNG gets a warning — enemy sprites should be
    transparent PNGs — but it still imports, converting JPGs to PNG.
  * Normalises the filename from the demon name: "Jack Frost" ->
    jack_frost.png, whatever the source file was called. Existing
    files are backed up to <name>.png.bak instead of being lost.
  * Never touches your other assets. Run it again to replace a sprite.
  * Sprites are fitted (not stretched) in-game: a tall sprite stays
    tall. See src/assets.py and the README "Importing Enemy Sprites".
"""
from __future__ import annotations
import argparse
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
SPRITES_DIR = os.path.join(ASSETS, "sprites", "demons")
DEMONS_JSON = os.path.join(ASSETS, "data", "demons.json")
BATTLE_PY = os.path.join(ROOT, "src", "battle.py")

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}


def slugify(name):
    name = (name or "").strip().lower()
    name = re.sub(r"[\s\-]+", "_", name)
    name = re.sub(r"[^a-z0-9_]", "", name)
    return name.strip("_")


def load_demon_defs():
    if not os.path.exists(DEMONS_JSON):
        return {}
    try:
        with open(DEMONS_JSON, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001
        print(f"Warning: could not read {DEMONS_JSON}: {exc}")
        return {}


def builtin_demon_names():
    try:
        sys.path.insert(0, ROOT)
        from src.demon import BUILTIN_DEMONS
        return set(BUILTIN_DEMONS)
    except Exception:
        return set()


def known_demon_names():
    return set(load_demon_defs()) | builtin_demon_names()


def check_image(path):
    """Return (ok, warnings, info). info has size/mode/has_alpha."""
    warnings = []
    info = {}
    if not os.path.isfile(path):
        return False, [f"Not a file: {path}"], info
    ext = os.path.splitext(path)[1].lower()
    if ext not in IMAGE_EXTS:
        return False, [f"Unsupported extension {ext!r} — use .png (best), .jpg, .bmp or .gif"], info
    try:
        from PIL import Image
    except ImportError:
        # Without Pillow, only check the extension; pygame validates at load.
        warnings.append("Pillow not installed — image contents not verified (install it for full checks).")
        return True, warnings, info
    try:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            info["size"] = im.size
            info["mode"] = im.mode
            info["has_alpha"] = im.mode in ("RGBA", "LA") or (
                im.mode == "P" and "transparency" in im.info
            )
            w, h = im.size
            if w > 512 or h > 512:
                warnings.append(f"Large image ({w}x{h}) — will be scaled down to fit; 128–256px is ideal.")
            if w < 32 or h < 32:
                warnings.append(f"Small image ({w}x{h}) — will look blurry scaled up; 128x128+ is ideal.")
            if not info["has_alpha"]:
                warnings.append(
                    "No transparency (opaque background). For a clean look, save as a "
                    "transparent PNG — otherwise the background box will show in battle."
                )
            if w != h:
                warnings.append(
                    f"Non-square ({w}x{h}) — fine, the game fits it without stretching, "
                    "it just won't fill the full 128x128 box."
                )
    except Exception as exc:  # noqa: BLE001
        return False, [f"Unreadable image: {exc}"], info
    return True, warnings, info


def copy_sprite(src, demon_name, force=False):
    """Copy/convert src to assets/sprites/demons/<slug>.png. Returns dest path."""
    slug = slugify(demon_name)
    if not slug:
        raise SystemExit("Could not work out a filename from the demon name — give --demon 'Name'.")
    os.makedirs(SPRITES_DIR, exist_ok=True)
    dest = os.path.join(SPRITES_DIR, f"{slug}.png")
    if os.path.exists(dest) and not force:
        backup = dest + ".bak"
        shutil.copy2(dest, backup)
        print(f"Backed up existing sprite to {os.path.relpath(backup, ROOT)}")
    ext = os.path.splitext(src)[1].lower()
    if ext == ".png":
        shutil.copy2(src, dest)
    else:
        # Convert JPG/BMP/GIF to PNG so the game always loads a transparent PNG.
        try:
            from PIL import Image
            with Image.open(src) as im:
                im.convert("RGBA").save(dest)
            print(f"Converted {ext} -> PNG (transparency preserved where present).")
        except ImportError:
            shutil.copy2(src, dest)
            print(f"Pillow not installed — copied {ext} as-is; rename to .png for best results.")
    return dest


def ensure_demon_entry(demon_name, sprite_file, args):
    """Create/update demons.json entry for this demon. Returns True if changed."""
    defs = load_demon_defs()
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
    if args.scale is not None:
        entry["sprite_scale"] = args.scale
    if args.offset_y is not None:
        entry["sprite_offset_y"] = args.offset_y
    if entry == defs.get(demon_name):
        return False
    defs[demon_name] = entry
    os.makedirs(os.path.dirname(DEMONS_JSON), exist_ok=True)
    with open(DEMONS_JSON, "w", encoding="utf-8") as f:
        json.dump(defs, f, indent=2, sort_keys=True)
        f.write("\n")
    return True


def add_to_encounters(demon_name, floor):
    """Add demon_name to ENCOUNTER_TABLE[floor-1] in src/battle.py."""
    if not os.path.exists(BATTLE_PY):
        print(f"Warning: {BATTLE_PY} not found — add {demon_name} to ENCOUNTER_TABLE by hand.")
        return False
    with open(BATTLE_PY, encoding="utf-8") as f:
        text = f.read()
    if f'"{demon_name}"' in text:
        # Already mentioned somewhere in battle.py — assume it's in the table.
        return False
    idx = floor - 1
    # Match e.g.  2: ["Angel", "Zombie", "Jack Frost", "Mothman"],
    pattern = re.compile(rf"^(\s*{idx}:\s*\[)([^\]]*)(\],)", re.MULTILINE)
    m = pattern.search(text)
    if not m:
        print(f"Warning: could not find floor {floor} in ENCOUNTER_TABLE — add it by hand.")
        return False
    inner = m.group(2).strip()
    new_inner = f'{inner}, "{demon_name}"' if inner else f'"{demon_name}"'
    text = text[: m.start()] + f"{m.group(1)}{new_inner}{m.group(3)}" + text[m.end():]
    with open(BATTLE_PY, "w", encoding="utf-8") as f:
        f.write(text)
    return True


def make_preview(out_path):
    """Contact sheet of all demon sprites on a battle-like background."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        print("Pillow is required for --preview.")
        return 1
    files = sorted(
        f for f in os.listdir(SPRITES_DIR)
        if os.path.splitext(f)[1].lower() in IMAGE_EXTS
    ) if os.path.isdir(SPRITES_DIR) else []
    if not files:
        print("No demon sprites found.")
        return 1
    cols, cell, label_h = 4, 160, 24
    rows = (len(files) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell, rows * (cell + label_h)), (12, 8, 24))
    draw = ImageDraw.Draw(sheet)
    for i, name in enumerate(files):
        x, y = (i % cols) * cell, (i // cols) * (cell + label_h)
        try:
            with Image.open(os.path.join(SPRITES_DIR, name)) as im:
                sprite = im.convert("RGBA")
                sprite.thumbnail((cell - 16, cell - 16))
                sheet.paste(sprite, (x + (cell - sprite.width) // 2, y + (cell - sprite.height) // 2), sprite)
        except Exception as exc:  # noqa: BLE001
            print(f"  ! {name}: {exc}")
        draw.text((x + 8, y + cell), os.path.splitext(name)[0], fill=(235, 235, 245))
    sheet.save(out_path)
    print(f"Preview saved to {out_path} ({len(files)} sprites). Open it to check your imports.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", nargs="?", help="image file to import")
    ap.add_argument("--demon", help="demon name, e.g. 'Pixie' or 'Jack Frost' (default: filename stem)")
    ap.add_argument("--new", action="store_true",
                    help="create a new demon entry in demons.json (with --level/--hp/... if given)")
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
    ap.add_argument("--color", nargs=3, type=int, default=[200, 200, 200],
                    help="placeholder colour, e.g. --color 120 200 255")
    ap.add_argument("--talk", default="...")
    ap.add_argument("--scale", type=float, default=None, help="sprite_scale in demons.json, e.g. 1.5 for a boss")
    ap.add_argument("--offset-y", type=int, default=None, dest="offset_y",
                    help="sprite_offset_y in demons.json, e.g. -10 to sit higher")
    ap.add_argument("--force", action="store_true", help="overwrite without keeping a .bak backup")
    ap.add_argument("--check", action="store_true", help="validate only, do not import")
    ap.add_argument("--preview", action="store_true", help="make a contact sheet of all demon sprites")
    ap.add_argument("--preview-out", default=os.path.join(ROOT, "preview_enemies.png"))
    ap.add_argument("--list", action="store_true", help="list known demons and their sprites")
    args = ap.parse_args(argv)

    if args.list:
        for name in sorted(known_demon_names()):
            slug = slugify(name)
            path = os.path.join(SPRITES_DIR, f"{slug}.png")
            print(f"  {name:<14} {'FOUND ' + slug + '.png' if os.path.exists(path) else 'no sprite yet'}")
        return 0

    if args.preview:
        return make_preview(args.preview_out)

    if not args.source:
        ap.print_help()
        return 1

    ok, warnings, info = check_image(args.source)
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

    demon_name = args.demon or os.path.splitext(os.path.basename(args.source))[0].replace("_", " ").title()
    # "jack_frost" as a filename -> "Jack Frost", not "Jack Frost" mangled.
    if not args.demon:
        stem = os.path.splitext(os.path.basename(args.source))[0]
        known = {slugify(n): n for n in known_demon_names()}
        demon_name = known.get(slugify(stem), stem.replace("_", " ").title())

    dest = copy_sprite(args.source, demon_name, force=args.force)
    print(f"Imported {args.source} -> {os.path.relpath(dest, ROOT)}  (enemy: {demon_name})")

    changed = ensure_demon_entry(demon_name, os.path.basename(dest), args)
    if changed:
        print(f"Updated assets/data/demons.json: {demon_name} now points at {os.path.basename(dest)}"
              + (f" with sprite_scale={args.scale}" if args.scale is not None else ""))
    else:
        print(f"assets/data/demons.json already points at {os.path.basename(dest)} for {demon_name}.")

    if args.new:
        if add_to_encounters(demon_name, args.floor):
            print(f"Added {demon_name} to Floor {args.floor} encounters (src/battle.py).")
        else:
            print(f"{demon_name} is already in src/battle.py — check its encounter floor there.")

    print("\nDone. Restart the game (or run the game again) to see it in battle.")
    print("Tip: python tools/import_enemy_sprite.py --preview  to see all sprites at once.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
