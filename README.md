# SMT-Style First-Person Dungeon Crawler

A short but full-scale, fan-made tribute to the SNES *Shin Megami Tensei*
games — first-person, grid-based dungeon crawling, turn-based battles,
demon negotiation, recruitment and fusion. A full run takes ~15–20 minutes.

> Not affiliated with Atlus. All included art is procedurally generated
> placeholder art — no copyrighted SMT assets are used or downloaded.

## How to run

**In your browser (no install):** the published site has a playable
browser version at `play/` (e.g.
`https://<your-username>.github.io/smt-dungeon-crawler/play/`). It's
the single-file game compiled to WebAssembly with
[pygbag](https://pygame-web.github.io/). First load fetches the
Python runtime (about 10–20 MB, then cached); click the canvas and
press Enter to start. A keyboard is required — there are no touch
controls. Saves (F5/F9, or 5/9) live in the browser's storage, not a file.
One known gap: the synthesised music doesn't play in the browser
(the mixer can't load the in-memory track there) — the game runs
silently; everything else works.

**On your computer:**

```bash
pip install -r requirements.txt
python main.py
```

On Debian/Ubuntu, system pip may refuse with "externally-managed-environment".
Use a virtual environment instead:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

Tested with Python 3.12 and pygame 2.6.1.

## How to play

| Key | Action |
|---|---|
| W / Up | Step forward |
| S / Down | Step back |
| A / Left, D / Right | Turn 90° |
| Q / E | Strafe left / right |
| M | Toggle automap |
| F | Demon fusion (needs 2+ demons) |
| Tab | Ally status screen (stats, skills, affinities; Del releases the selected demon) |
| F5 / F9 (or 5 / 9) | Save / load (`save.json`) |
| Enter / Space | Confirm |
| Esc | Back / quit (in exploration) |
| R | Restart after win / game over |

**Goal:** descend through 3 floors (stairs `D`), open chests, recruit demons,
and defeat the **Minotaur** boss on Floor 3 (`B` on the map). Hurt? Floor 1
has a **healing spring** (`H`, near the entrance): step on it to fully restore
the whole party's HP and MP for 50 Macca at Hero level 1, +20 Macca per
level after that. (A demon that falls in battle is gone for good — the
spring only heals the living.)

**Battle — turn order:** Hero first, then each recruited demon in party
order, then the enemies. You control every actor, like the main character.

- **Hero's turn:** FIGHT · SKILL · TALK · ITEM · ANALYZE · FLEE. TALK
  (negotiation) and FLEE are hero-only; ITEM uses the hero's inventory.
  ANALYZE scans the targeted enemy — name, level, current HP/MP,
  weaknesses and resistances — and costs no turn and no MP (Up/Down
  switches enemy, Enter/Esc closes the panel).
- **A demon's turn:** FIGHT · SKILL · DEFEND. FIGHT attacks with the
  demon's own attack; SKILL lists that demon's own skills with MP costs
  and spends that demon's MP. Picking Dia opens a "Heal whom?" picker
  (Hero + each living demon, with their HP); Media heals the whole party
  with no picker. DEFEND guards that demon until after the enemy turn
  (damage taken is halved).
- **Battle screen:** battles happen right in the dungeon — the raycast
  view stays behind the enemies (frozen while you fight), with a row of
  boxed command buttons (FIGHT · SKILL · TALK · ITEM · ANALYZE · FLEE for
  the Hero, FIGHT · SKILL · DEFEND for a demon), a "What will you do?" prompt bar,
  and a 3×2 party grid across the
  bottom — each member in their own square with red HP and blue MP bars
  (and the numbers), a colour swatch by their name, and EMPTY in the
  unoccupied slots. The current actor's square gets a gold border.
- **Attack animations:** every hit plays out as a short effect over the
  next turn's menu — a white slash, a shaking/flashing enemy, and a
  rising damage number (gold and bigger on a weakness, with a small
  shake of the enemy layer). Elemental skills burst in their element's
  colour (fire orange, ice cyan, elec yellow, light gold-white, dark
  purple). Attacking enemies lunge toward you and the hurt ally's party
  square flashes red; healing shows green sparkles and a "+N" number,
  and defending shimmers a blue shield on that demon's square. The
  animations never block input — you can act while one is playing.
- **Controls:** Left/Right moves across the command row, Up/Down cycles
  the target between living enemies (the gold marker shows the current
  one), Enter confirms, Esc closes a submenu (submenus keep Up/Down
  navigation).

**Negotiation (TALK):** be friendly (+1 mood), offer 20 Macca (+2 mood), or
threaten (50% chance to extort Macca, 50% chance to enrage the demon).
At mood 2+ the demon joins you — if your party has room.

**Fusion (F):** pick two party demons. Known recipes:
Pixie + Jack Frost → Pyro Jack · Pixie + Kodama → High Pixie ·
Jack Frost + Slime → Pyro Jack · Kodama + Angel → High Pixie ·
Pixie + Zombie → Ukobach · Pixie + Ukobach → High Pixie.

## Project structure

```
smt-dungeon-crawler/
  main.py                  Entry point
  requirements.txt         pygame, Pillow (tools only)
  README.md                This file
  src/
    game.py                Game states: title / explore / battle / fusion / win / gameover
    raycaster.py           DDA raycaster, fisheye correction, distance shading
    map.py                 Floor maps (builtin + JSON)
    player.py              Grid position + facing, step/strafe/turn
                           (turns sweep 90° over 0.22s, steps slide over
                           0.18s — logical tile/facing change instantly,
                           only the camera view animates; tune
                           TURN_DURATION / MOVE_DURATION in player.py)
    battle.py              Turn-based battles + negotiation state machine
    demon.py               Demon + skill definitions, affinities, fusion table
    party.py               Hero, EXP/levelling, Macca, items, fusion
    assets.py              Asset loader (see below) — never crashes on bad assets
    audio.py               Safe pygame.mixer wrapper
    ui.py                  Text, panels, menus, automap, status panel
    save.py                JSON save / load
  assets/                  Your assets live here (see below)
  tools/
    import_assets.py       Scan, validate and import assets
    import_enemy_sprite.py  Import an enemy sprite (validate + register)
    generate_placeholders.py  Regenerate the procedural placeholder art
    generate_starter_audio.py  Regenerate the starter music / SFX
  tests/
    smoke_test.py          Headless test suite (42 tests)
```

## Importing Your Own Assets

This is the heart of the project: everything visual, audible and
data-driven lives in `assets/` and is scanned at startup. Drop a file
in the right folder, restart the game, and it is used. **If a file is
missing or invalid, the game logs a warning and uses a procedural
placeholder — it never crashes.**

Run `python tools/import_assets.py` at any time to see what was found,
what is missing, and what is invalid. To copy a file into place:

```bash
python tools/import_assets.py path/to/my_pixie.png --kind demon
python tools/import_assets.py path/to/dungeon.ogg --kind music
```

| Asset type | Folder | Filename convention | Recommended size / format |
|---|---|---|---|
| Wall texture | `assets/textures/walls/` | `<name>.png` or `.jpg`, e.g. `stone.png` | 64×64 or 128×128 PNG/JPG |
| Floor texture | `assets/textures/floors/` | `<name>.png`, e.g. `wood.png` | 64×64 PNG/JPG |
| Demon / enemy sprite | `assets/sprites/demons/` | `<demon>.png`, e.g. `pixie.png`, `jack_frost.png` | Transparent PNG, any size (fitted, not stretched); 128×128–256×256 ideal |
| Item sprite | `assets/sprites/items/` | `<item>.png`, e.g. `medicine.png` | 32×32 transparent PNG |
| Music | `assets/audio/music/` | `<name>.ogg` / `.mp3` / `.wav`, e.g. `dungeon.ogg` | OGG preferred |
| Sound effect | `assets/audio/sfx/` | `<name>.wav` / `.ogg`, e.g. `hit.wav` | WAV |
| Demon data | `assets/data/demons.json` | one JSON object, demon name → definition | see example below |
| Floor map | `assets/maps/floor<N>.json` | `floor1.json`, `floor2.json`, `floor3.json` | see format below |

### Importing enemy sprites

The easiest way — one command does copy, validation and registration:

```bash
# Replace Pixie's sprite with your own art
python tools/import_enemy_sprite.py my_pixie.png --demon Pixie

# Same, but make the sprite 1.5x bigger in battle (a boss, say)
python tools/import_enemy_sprite.py my_boss.png --demon Minotaur --scale 1.5

# Create a brand-new enemy from a sprite, in one step:
# copies the art, adds a Goblin entry to demons.json, and puts Goblin
# in the Floor 3 encounter table — then it can actually appear in battle
python tools/import_enemy_sprite.py goblin.png --new --floor 3 --level 4 --hp 40 --attack 12

# Just check a file first, or see every sprite at once
python tools/import_enemy_sprite.py my_art.png --check
python tools/import_enemy_sprite.py --preview   # writes preview_enemies.png
python tools/import_enemy_sprite.py --list      # which demons have art, which don't
```

Or do it by hand — drop the file in place and restart:

1. Save your art as `assets/sprites/demons/<demon>.png`, e.g.
   `pixie.png` for Pixie, `jack_frost.png` for Jack Frost.
   Matching is case-insensitive and `-` / spaces count as `_`, so
   `Jack-Frost.PNG` works too. Subfolders work as well:
   `assets/sprites/demons/boss/minotaur.png` is found as `minotaur`.
2. If the filename doesn't match the demon name, point at it in
   `assets/data/demons.json` instead: `"sprite": "my_pixie.png"`.
3. Restart the game. The sprite appears in battle, fitted inside a
   128×128 box **without stretching** — a tall sprite stays tall,
   a wide one stays wide — cropped to the art's non-transparent pixels
   and bottom-anchored on the same ground line as the other enemies
   (a short sprite stands at the same level as a tall one), with no
   shadow underneath.

Per-enemy size, in `demons.json` (no re-drawing needed):

```json
"Minotaur": { "sprite": "minotaur.png", "sprite_scale": 1.5, "sprite_offset_y": -10, "...": "..." }
```

`sprite_scale` is 0.25–3.0 (1.0 = normal); `sprite_offset_y` shifts
the sprite up (negative) or down in pixels. The importer sets these
with `--scale` / `--offset-y`.

Tips: transparent PNG is best — an opaque background will show as a
box in battle, and the importer warns you about it. JPGs are accepted
and converted to PNG. If a sprite is missing or unreadable, the game
uses the ghost placeholder for that demon and logs a warning — it
never crashes. Run `python tools/import_assets.py` to see warnings
for every sprite at once.

### Concrete example — add a new demon

1. Draw it and save it as `assets/sprites/demons/ukobach.png`
   (128×128 transparent PNG).
2. Add an entry to `assets/data/demons.json` (a working example,
   Ukobach, is already in the file):

```json
"Ukobach": {
  "level": 5, "hp": 48, "mp": 15, "attack": 13, "defense": 6,
  "exp": 35, "macca": 40,
  "skills": ["Agi"],
  "weak": ["ice"], "resist": ["fire"],
  "sprite": "ukobach.png",
  "color": [240, 105, 35],
  "talk": "Hee! Ukobach keeps the fire burning!"
}
```

3. Restart the game. Ukobach now appears in encounters on Floor 3
   (it is in `ENCOUNTER_TABLE` in `src/battle.py`, with its own
   placeholder sprite at `assets/sprites/demons/ukobach.png` — replace
   that file with your own art to use it instead). To add a different
   demon of your own, use the importer — `python
   tools/import_enemy_sprite.py my_demon.png --new --floor 3` — which
   adds it to `demons.json` *and* to `ENCOUNTER_TABLE` for you.
   Random encounters use the merged definitions, so its stats from
   `demons.json` are honoured.

### Add a new wall texture

Drop `assets/textures/walls/obsidian.png` (64×64) into the folder and
restart. It is loaded automatically; the raycaster currently uses the
`stone` texture by default, so to use a new texture for a whole floor,
edit the `tex` lookup in `src/raycaster.py` or name your file `stone.png`
to replace the default.

### Add a new floor map

Create `assets/maps/floor1.json` (overrides the builtin Floor 1):

```json
{
  "name": "Floor 1",
  "grid": [
    "##############",
    "#S...#......#",
    "#....#..C...#",
    "#.##...##...#",
    "#.....#..D..#",
    "##############"
  ],
  "chests": [{"x": 8, "y": 2, "item": "Medicine"}]
}
```

Grid characters: `#` wall, `.` floor, `S` start, `D` stairs down,
`B` boss, `C` chest, `H` healing spring (step on it to fully restore
the party; 50 Macca at Hero level 1, +20 per level). All rows must be
the same length. Keep the map
enclosed in walls and make sure `S` and `D` (or `B` on Floor 3) exist.

### Add custom music

Drop `assets/audio/music/dungeon.ogg` into the folder. The game plays
the first music file it finds on entering the dungeon; name it
`dungeon.ogg` to be sure it is picked up. SFX are looked up by name
in `src/game.py` / `src/audio.py` (`encounter`, `chest`).

### Regenerate placeholders

```bash
python tools/generate_placeholders.py          # only fills missing files
python tools/generate_placeholders.py --force  # overwrite everything
```

## Tests

```bash
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m tests.smoke_test
```

The suite covers startup/title, movement/turning, rendering a frame,
a full battle, recruitment via Talk, fusion, the boss-to-win path,
maps/chests (including chest coordinates matching their `C` tiles
and every floor being fully reachable from its start tile),
asset loading, Ukobach encounters on Floor 3, enemy
sprite importing (aspect preservation, per-demon scale, and the
import tool's new-demon registration), and a drift guard that fails
if the single-file build's embedded tables differ from `src/`.

## Known limitations

- One wall texture is used for all walls in the raycaster (texture
  column sampling is approximate); per-wall-type textures are a
  natural next step.
- Starter audio ships with the project: a looping 32 s dungeon theme
  (`assets/audio/music/dungeon.ogg`) and `chest` / `encounter` SFX,
  all synthesized in `tools/generate_starter_audio.py` — re-run it
  (with `--force` to overwrite) to restore them, or drop in your own
  files to replace them.
- Encounters are a fixed per-floor table; adding a demon to
  `demons.json` alone does not add it to encounters — use
  `tools/import_enemy_sprite.py --new --floor N`, which adds it to
  `ENCOUNTER_TABLE` in `src/battle.py` for you (its `demons.json`
  stats are then used, since encounters use the merged definitions).
- Save is a single slot (`save.json`); no multiple save slots.
- The game is keyboard-only; there is no mouse / gamepad support.

## Publish it on GitHub Pages

This repo is ready to become a website. GitHub Pages hosts static
sites; the site is a landing/download page for the game, plus a
playable browser version under `docs/play/` (the single-file game
compiled to WebAssembly with pygbag — see "Rebuilding the browser
version" below). Visitors can play right in the browser, or download
the game and run it on their own computer (about a minute:
`pip install pygame`, then run it).

1. Create a **new empty repo** on GitHub (don't add a README or
   license there — this repo already has both).
2. From this folder:
   ```bash
   git init
   git add .
   git commit -m "SMT-style dungeon crawler"
   git branch -M main
   git remote add origin https://github.com/<your-username>/smt-dungeon-crawler.git
   git push -u origin main
   ```
   (The first three commands are already done for you in this folder
   if you received it with a `.git` directory.)
3. On GitHub: **Settings → Pages → Build and deployment → Source:
   GitHub Actions**. The workflow in `.github/workflows/pages.yml`
   deploys the `docs/` folder automatically on every push to `main`.
4. Your site is live at
   `https://<your-username>.github.io/smt-dungeon-crawler/`.

The site (`docs/index.html`) has screenshots, features, controls, a
"Play in your browser" button (serving `docs/play/`), and download
buttons. The single-file game is served directly from
`docs/downloads/smt-dungeon-crawler.py`, and the "view the code" /
".zip" buttons work out where the repo lives from the site's own URL,
so there is nothing to edit when you publish it under your own name.

### Rebuilding the browser version

`docs/play/` is a **snapshot**: it does NOT update itself when the
game code changes. After changing the single-file game, rebuild it
with pygbag and commit the refreshed `docs/play/`:

```bash
pip install pygbag
# Stage the single file as main.py (pygbag expects that name; the
# staging folder's name becomes the .apk name, so keep it stable):
mkdir -p /tmp/smt-dungeon-crawler
cp single-file/smt-dungeon-crawler.py /tmp/smt-dungeon-crawler/main.py
# Stage user assets too (custom sprites etc. under single-file/assets/;
# everything else falls back to the game's built-ins):
cp -r single-file/assets /tmp/smt-dungeon-crawler/
python -m pygbag --build --title "SMT-style Dungeon Crawler" \
    --package smt-dungeon-crawler /tmp/smt-dungeon-crawler
cp /tmp/smt-dungeon-crawler/build/web/index.html \
   /tmp/smt-dungeon-crawler/build/web/favicon.png \
   /tmp/smt-dungeon-crawler/build/web/smt-dungeon-crawler.apk \
   /tmp/smt-dungeon-crawler/build/web/smt-dungeon-crawler.tar.gz \
   docs/play/
```

The generated page loads the Python/pygame runtime from the pygbag
CDN at load time, so `docs/play/` stays small (the game package is
~50 KB). The game's main loop is async (`await asyncio.sleep(0)` once
per frame in `Game.run()`), which is what pygbag needs; on desktop it
behaves exactly as before. Two browser-compatibility details in the
single file: it writes WAV headers by hand instead of using the
stdlib `wave` module (missing from pygbag's Python build), and it
carries a PEP 723 block (`# /// script` … `!PIL`) telling pygbag not
to install Pillow — the browser never runs the sprite-import CLI,
and Pillow's WebAssembly wheel breaks SDL video initialisation
there. Keep both if you edit the file.
