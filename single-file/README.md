# SMT-style Dungeon Crawler — Single File

A fan-made Shin Megami Tensei-style first-person dungeon crawler in **one
Python file**. Not affiliated with Atlus.

## Run

```bash
pip install pygame
python smt-dungeon-crawler.py
```

(On Debian/Ubuntu you may need a venv first:
`python -m venv .venv && .venv/bin/pip install -r requirements.txt`
— there is no `requirements.txt` here; the only dependency is `pygame`.
Pillow is optional, used only for fuller sprite validation.)

That's it — no `src/`, `tools/`, or `assets/` folder is needed. The game
runs on its own from any folder.

## What's in the file

- **Exploration:** raycast 3D corridors with fisheye correction and
  distance shading, grid step movement, 90° turns, automap (M), status
  panel (HP/MP, EXP, Macca, level, demons, items).
- **Battles:** random encounters, turn order Hero → each recruited demon
  in party order → enemies. You control every actor, like the main
  character. Hero: FIGHT / SKILL / TALK / ITEM / FLEE. A demon's turn:
  FIGHT / SKILL / DEFEND — skills spend that demon's own MP. Picking Dia
  opens a "Heal whom?" picker (Hero + each living demon, with their HP);
  Media heals the whole party with no picker. DEFEND halves damage taken
  until after the enemy turn. Up/Down cycles the target (gold marker).
  Skills: Agi, Bufu, Zio, Hama, Mudo, Dia, Media, with 2× weaknesses
  and 0.5× resistances.
- **Demon negotiation:** talk to demons — be friendly, offer 20 Macca,
  or threaten to extort Macca. Mood ≥ 2 recruits them (max 5 in party).
- **Fusion:** press F — Pixie + Jack Frost → Pyro Jack, Pixie + Kodama →
  High Pixie, and more.
- **Progression:** EXP and levelling (new skills at Lv. 3/5/7), Macca,
  treasure chests, Medicine / Life Stone / Bead items, 3 floors with
  stairs down, harder encounters per floor, and a Minotaur boss to win.
- **Save/load:** F5 saves, F9 loads — a single `save.json` next to the
  file. R restarts after win / game over.

## Controls

| Context | Keys |
|---|---|
| Explore | W/S forward/back, A/D turn 90°, Q/E strafe, M automap, F fusion, Tab ally status (Del releases a demon), F5 save, F9 load, Esc quit |
| Battle | Left/Right choose command, Up/Down choose target, Enter confirm, Esc close submenu |
| Battle (submenu) | Up/Down choose, Enter confirm, Esc back |

**Battle screen:** battles happen right in the dungeon — the raycast view stays behind the enemies (frozen while you fight), with a row of boxed command buttons (FIGHT · SKILL · TALK · ITEM · FLEE for the Hero, FIGHT · SKILL · DEFEND for a demon), a "What will you do?" prompt bar, and a 3×2 party grid across the bottom — each member in their own square with red HP and blue MP bars (and the numbers), a colour swatch by their name, and EMPTY in the unoccupied slots. The current actor's square gets a gold border. Enemy sprites are cropped to their art and bottom-anchored, so a short sprite stands on the same ground line as a tall one, with no shadows. The same grid shows in exploration, under the 3D view, with a Lv/EXP/Macca/Floor info line beneath it.

**Attack animations:** every hit plays out as a short effect over the next turn's menu — a white slash, a shaking/flashing enemy, and a rising damage number (gold and bigger on a weakness, with a small shake of the enemy layer). Elemental skills burst in their element's colour (fire orange, ice cyan, elec yellow, light gold-white, dark purple). Attacking enemies lunge toward you and the hurt ally's party square flashes red; healing shows green sparkles and a "+N" number, and defending shimmers a blue shield on that demon's square. The animations never block input — you can act while one is playing.

Turns and steps are animated, not instant cuts: the view sweeps 90° over 0.22s (smoothstep) and slides one tile over 0.18s (ease-out). The logical tile/facing still change instantly, so encounters, chests, and the automap are unaffected — only what you see moves smoothly. Tune `TURN_DURATION` / `MOVE_DURATION` in the file to change the feel.

| Title / win / game over | Enter to start, R to restart |

## What's embedded vs. what's still loaded from alongside files

Everything needed to play is embedded in the file:

| Thing | Embedded | If present next to the file, it wins |
|---|---|---|
| Demon data | `BUILTIN_DEMONS` + the `demons.json` entries (Pixie, Jack Frost, Ukobach) | `assets/data/demons.json` |
| Floor maps | All 3 floor grids + chests | `assets/maps/floor1.json`, `floor2.json`, `floor3.json` |
| Fusion recipes | `FUSION_TABLE` | — (in the file) |
| Encounter tables | Floor 1/2/3 pools, incl. Ukobach on Floor 3 | — (in the file; `--new` edits it) |
| Wall/floor textures | Procedural brick/noise placeholders | `assets/textures/walls/*.png`, `assets/textures/floors/*.png` |
| Demon sprites | Procedural ghost placeholders, colour-coded per demon | `assets/sprites/demons/*.png` (recursive, subfolders OK) |
| Music | Synthesised 32 s A-minor loop (in memory) | `assets/audio/music/dungeon.ogg` (or any music file) |
| SFX | Synthesised chest chime + encounter sting (in memory) | `assets/audio/sfx/chest.wav`, `encounter.wav` |

So: drop the file anywhere and it plays. Drop an `assets/` folder next
to it and your art, music, demon definitions and maps take priority —
exactly like the multi-file project. Missing or invalid user files never
crash the game; a placeholder is used and a warning is logged.

## Importing an enemy sprite

The separate `tools/import_enemy_sprite.py` is built into this file:

```bash
# Replace an existing enemy's sprite (Pixie, Jack Frost, Ukobach, ...)
python smt-dungeon-crawler.py --import-sprite my_pixie.png --demon Pixie

# Bigger boss art
python smt-dungeon-crawler.py --import-sprite my_boss.png --demon Minotaur --scale 1.5

# Create a brand-new enemy in one step (sprite + demons.json + encounters)
python smt-dungeon-crawler.py --import-sprite goblin.png --new --floor 3 --level 4 --hp 40 --attack 12

# Just validate a file, without importing it
python smt-dungeon-crawler.py --import-sprite my_art.png --check

# Scan / list the assets folder next to the file
python smt-dungeon-crawler.py --check-assets
python smt-dungeon-crawler.py --list-assets
```

What it does:

- Validates the image (readable, size, transparency). JPGs are converted
  to PNG; opaque backgrounds get a warning but still import.
- Normalises the filename from the demon name (`Jack Frost` →
  `jack_frost.png`), whatever the source file was called. Existing
  sprites are backed up to `<name>.png.bak` instead of being lost.
- Updates `assets/data/demons.json` (created if needed) with the sprite
  name, plus `--scale` (`sprite_scale`, 0.25–3.0) and `--offset-y`
  (`sprite_offset_y`) when given.
- With `--new`, also adds the demon to the Floor N encounter table in
  *this file*, so it can actually appear.

Sprites are **fitted, not stretched**: a tall 64×192 sprite is scaled to
fit inside a 128×128 box preserving aspect ratio, so it stays tall.
Lookup is case-insensitive (`JACK_FROST.PNG` finds `jack_frost.png`),
the `sprite` field in `demons.json` is honoured (including subfolders
like `boss/minotaur.png`), and battle rendering crops each sprite to
its art and bottom-anchors it on the same ground line with no shadow,
scaled by `sprite_scale`.

## Adding a demon by hand

1. Save art as `assets/sprites/demons/ukobach.png` (128×128 transparent
   PNG), or use `--import-sprite` above.
2. Add it to `assets/data/demons.json` (Ukobach is already in the
   embedded copy as a working example):
   ```json
   "Ukobach": {"level": 5, "hp": 48, "mp": 15, "attack": 13, "defense": 6,
     "exp": 35, "macca": 40, "skills": ["Agi"], "weak": ["ice"], "resist": ["fire"],
     "sprite": "ukobach.png", "color": [240, 105, 35], "talk": "Hee! Ukobach keeps the fire burning!"}
   ```
3. Add its name to the encounter table for a floor — use
   `--import-sprite … --new --floor 3`, which does it for you. (Encounters
   use the merged demon definitions, so `demons.json` stats are honoured
   and never silently fall back to a Slime.)

## Verification

Verified 2026-11-23 against the multi-file project:

- `python -m py_compile smt-dungeon-crawler.py` — OK.
- Headless suite (dummy video/audio drivers, pygame 2.6.1, fresh venv,
  **only the single file** in an empty folder): title → explore, music
  playing, movement/turning, rendering, full battle, recruitment via
  Talk, fusion (Pixie + Jack Frost → Pyro Jack), boss-to-win path with
  the boss sting, Ukobach on Floor 3 (48 HP, Agi), chest + encounter
  SFX, save/load — all pass.
- `--import-sprite` CLI tested in the same empty folder with a tall
  64×192 test sprite: aspect ratio preserved (centre opaque, edges
  transparent), JPG → PNG conversion, `.bak` backup, and a `--new`
  Goblin (Floor 3, 40 HP, scale 1.2) that then actually rolls in
  encounters.
- Same suite re-run with the file placed alongside the original
  `assets/` folder: real sprites, textures and `dungeon.ogg` are loaded
  instead of the embedded/synthesised defaults.

## Known limitations

- One wall texture is used for all walls in the raycaster (texture-column
  sampling is approximate); per-wall-type textures are a natural next step.
- The synthesised music/SFX are starter sounds — drop in your own
  `dungeon.ogg` / SFX files to replace them.
- Single save slot (`save.json`); keyboard-only, no mouse/gamepad.
- The file is ~3,100 lines; it is organised in numbered sections with
  comments where the merged code is non-obvious.
