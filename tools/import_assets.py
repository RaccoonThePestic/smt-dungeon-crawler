#!/usr/bin/env python3
"""Import / validate your own assets.

Usage:
  python tools/import_assets.py                 # scan + report only
  python tools/import_assets.py --check         # same, exit 1 if problems
  python tools/import_assets.py path/to/art.png # copy a file into the right folder
  python tools/import_assets.py path/to/song.ogg --kind music
  python tools/import_assets.py --list          # list everything found

Rules (also in README.md "Importing Your Own Assets"):
  * wall texture  -> assets/textures/walls/<name>.png   64x64 (or 128x128)
  * demon sprite  -> assets/sprites/demons/<demon>.png  transparent PNG, any
                     size (fitted, not stretched); 128x128–256x256 ideal.
                     For enemy sprites, tools/import_enemy_sprite.py is
                     the better entry point — it validates and registers.
  * music         -> assets/audio/music/<name>.ogg|mp3|wav
  * sfx           -> assets/audio/sfx/<name>.wav|ogg
  * demon data    -> assets/data/demons.json (validated as JSON)
  * map           -> assets/maps/floor<N>.json (validated as JSON, needs "grid")

A file is placed by its extension + --kind, or by its filename:
  pixie.png / jack_frost.png -> demons,  stone.png -> walls,
  *.ogg in music -> music.  Use --kind to override.
Unknown / invalid files are reported, never copied silently.
"""
import argparse
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
IMAGE_EXTS = {".png", ".jpg", ".jpeg"}
AUDIO_EXTS = {".wav", ".ogg", ".mp3"}
DEST = {
    "wall": "textures/walls", "floor": "textures/floors",
    "demon": "sprites/demons", "item": "sprites/items",
    "music": "audio/music", "sfx": "audio/sfx",
}
def _slug(name):
    import re
    name = (name or "").strip().lower()
    name = re.sub(r"[\s\-]+", "_", name)
    return re.sub(r"[^a-z0-9_]", "", name).strip("_")


def demon_names():
    """All known demon slugs: builtins + anything in demons.json.

    Previously this was a hardcoded set, so Mothman — and any demon
    a user added in demons.json — was mis-guessed as a wall texture.
    For enemy sprites, prefer tools/import_enemy_sprite.py, which
    also registers the demon; this stays in sync with it.
    """
    names = set()
    try:
        sys.path.insert(0, ROOT)
        from src.demon import BUILTIN_DEMONS
        names.update(_slug(n) for n in BUILTIN_DEMONS)
    except Exception:
        pass
    try:
        with open(os.path.join(ASSETS, "data", "demons.json"), encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            names.update(_slug(n) for n in data)
    except Exception:
        pass
    return names


# Backwards-compatible name; now computed, not hardcoded.
DEMON_NAMES = demon_names()


def scan():
    found, missing, problems = {}, [], []
    for sub in ["textures/walls", "textures/floors", "sprites/demons",
                "sprites/items", "audio/music", "audio/sfx"]:
        folder = os.path.join(ASSETS, sub)
        files = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
        found[sub] = files
        if sub == "textures/walls" and not files:
            missing.append("No wall textures — run tools/generate_placeholders.py")
        if sub == "sprites/demons" and not files:
            missing.append("No demon sprites — run tools/generate_placeholders.py")
    for rel in ["data/demons.json", "maps/floor1.json", "maps/floor2.json", "maps/floor3.json"]:
        path = os.path.join(ASSETS, rel)
        if not os.path.exists(path):
            missing.append(f"Missing {rel} (builtin defaults will be used)")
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
    # Validate image sizes with PIL when available.
    try:
        from PIL import Image
        for sub in ["textures/walls", "sprites/demons"]:
            for name in found.get(sub, []):
                try:
                    with Image.open(os.path.join(ASSETS, sub, name)) as im:
                        im.verify()
                    with Image.open(os.path.join(ASSETS, sub, name)) as im:
                        w, h = im.size
                        if sub == "sprites/demons":
                            if w > 512 or h > 512:
                                problems.append(f"{sub}/{name}: very large ({w}x{h}) — will be scaled down")
                            if im.mode not in ("RGBA", "LA") and "transparency" not in im.info:
                                problems.append(
                                    f"{sub}/{name}: no transparency — opaque background "
                                    "will show in battle; save as transparent PNG")
                except Exception as exc:  # noqa: BLE001
                    problems.append(f"{sub}/{name}: unreadable image: {exc}")
    except ImportError:
        problems.append("Pillow not installed — image contents not verified (filenames only).")
    return found, missing, problems


def guess_kind(path, kind):
    if kind:
        return kind
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    ext = os.path.splitext(path)[1].lower()
    if _slug(stem) in demon_names():
        return "demon"
    if ext in AUDIO_EXTS:
        return "music" if "music" in path.lower() else "sfx"
    if ext in IMAGE_EXTS:
        return "wall"
    return None


def import_file(src, kind):
    if not os.path.isfile(src):
        print(f"Not a file: {src}")
        return 1
    kind = guess_kind(src, kind)
    if kind not in DEST:
        print(f"Cannot tell where {src} belongs. Use --kind wall|demon|music|sfx|floor|item")
        print("Example: python tools/import_assets.py my_pixie.png --kind demon")
        return 1
    dest_dir = os.path.join(ASSETS, DEST[kind])
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, os.path.basename(src))
    shutil.copy2(src, dest)
    print(f"Copied {src} -> {os.path.relpath(dest, ROOT)}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", nargs="?", help="file to import")
    ap.add_argument("--kind", choices=list(DEST), help="override destination kind")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.source:
        return import_file(args.source, args.kind)
    found, missing, problems = scan()
    print("== Assets found ==")
    for sub, files in found.items():
        print(f"  {sub}/: {', '.join(files) if files else '(empty)'}")
    if missing:
        print("\n== Missing (builtins will be used) ==")
        for m in missing:
            print(f"  - {m}")
    if problems:
        print("\n== Problems ==")
        for p in problems:
            print(f"  ! {p}")
    else:
        print("\nNo problems found.")
    if args.check and (missing or problems):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
