"""Demon definitions, skills and elemental affinities.

Data is data-driven: see assets/data/demons.json.  The BUILTIN_DEMONS
below are the fallback used when that file is missing or invalid, so
the game never crashes because of a bad user asset.
"""
from __future__ import annotations
import copy

# Element names used everywhere: fire, ice, elec, light, dark, phys
SKILLS = {
    "Agi":    {"element": "fire", "power": 14, "cost": 4, "desc": "Small fire damage"},
    "Bufu":   {"element": "ice",  "power": 14, "cost": 4, "desc": "Small ice damage"},
    "Zio":    {"element": "elec", "power": 14, "cost": 4, "desc": "Small elec damage"},
    "Hama":   {"element": "light","power": 18, "cost": 6, "desc": "Light damage, strong vs dark"},
    "Mudo":   {"element": "dark", "power": 18, "cost": 6, "desc": "Dark damage, strong vs light"},
    "Dia":    {"element": "heal", "power": 25, "cost": 5, "desc": "Restore HP"},
    "Media":  {"element": "heal", "power": 18, "cost": 8, "desc": "Heal the whole party"},
    "Attack": {"element": "phys", "power": 10, "cost": 0, "desc": "A plain physical attack"},
}

# affinity: 2.0 = weak (takes double), 0.5 = resist, 0 = null/absorb-ish, 1.0 = normal
BUILTIN_DEMONS = {
    "Pixie":   {"level": 2, "hp": 28, "mp": 18, "attack": 8,  "defense": 4, "exp": 14, "macca": 22,
                "skills": ["Dia", "Zio"], "weak": ["fire"], "resist": ["elec"], "sprite": "pixie.png",
                "color": [255, 170, 220], "talk": "Hee-hee! I'm Pixie, fairy of the forest!"},
    "Kodama":  {"level": 2, "hp": 32, "mp": 10, "attack": 9,  "defense": 5, "exp": 15, "macca": 18,
                "skills": ["Attack", "Dia"], "weak": ["fire"], "resist": ["ice"], "sprite": "kodama.png",
                "color": [170, 230, 140], "talk": "Kodo... kodo... the trees whisper."},
    "Slime":   {"level": 3, "hp": 38, "mp": 8,  "attack": 10, "defense": 3, "exp": 18, "macca": 15,
                "skills": ["Attack", "Mudo"], "weak": ["ice"], "resist": ["phys"], "sprite": "slime.png",
                "color": [120, 200, 255], "talk": "Blub... blub..."},
    "Jack Frost": {"level": 4, "hp": 42, "mp": 22, "attack": 11, "defense": 6, "exp": 26, "macca": 35,
                "skills": ["Bufu", "Dia"], "weak": ["fire"], "resist": ["ice"], "sprite": "jack_frost.png",
                "color": [190, 225, 255], "talk": "Hee-ho! Jack Frost is here, ho!"},
    "Zombie":  {"level": 5, "hp": 55, "mp": 6,  "attack": 14, "defense": 5, "exp": 32, "macca": 20,
                "skills": ["Attack", "Mudo"], "weak": ["light"], "resist": ["dark"], "sprite": "zombie.png",
                "color": [140, 180, 120], "talk": "Urrrgh... brains... Macca..."},
    "Angel":   {"level": 6, "hp": 50, "mp": 30, "attack": 13, "defense": 8, "exp": 42, "macca": 55,
                "skills": ["Hama", "Dia", "Media"], "weak": ["dark"], "resist": ["light"], "sprite": "angel.png",
                "color": [255, 240, 180], "talk": "I am a messenger of the light. Show respect."},
    "Minotaur": {"level": 10, "hp": 180, "mp": 20, "attack": 22, "defense": 10, "exp": 200, "macca": 300,
                "skills": ["Attack", "Agi"], "weak": ["ice"], "resist": ["fire"], "sprite": "minotaur.png",
                "color": [200, 90, 70], "talk": "MOOO! None shall pass the third floor!"},
    "Ukobach": {"level": 5, "hp": 48, "mp": 15, "attack": 13, "defense": 6, "exp": 35, "macca": 40,
                "skills": ["Agi"], "weak": ["ice"], "resist": ["fire"], "sprite": "ukobach.png",
                "color": [240, 105, 35], "talk": "Hee! Ukobach keeps the fire burning!"},
    # Fusion results (see party.fuse_demons)
    "Pyro Jack": {"level": 7, "hp": 70, "mp": 35, "attack": 17, "defense": 8, "exp": 60, "macca": 70,
                "skills": ["Agi", "Bufu"], "weak": ["ice"], "resist": ["fire"], "sprite": "pyro_jack.png",
                "color": [255, 150, 60], "talk": "Hee-ho, but hotter!"},
    "High Pixie": {"level": 8, "hp": 75, "mp": 45, "attack": 18, "defense": 9, "exp": 70, "macca": 80,
                "skills": ["Dia", "Media", "Zio"], "weak": ["dark"], "resist": ["elec"], "sprite": "high_pixie.png",
                "color": [255, 120, 200], "talk": "I am High Pixie now. Bow, little human."},
}

# Simple fusion table: frozenset of two names -> result name.
FUSION_TABLE = {
    frozenset({"Pixie", "Jack Frost"}): "Pyro Jack",
    frozenset({"Pixie", "Kodama"}): "High Pixie",
    frozenset({"Jack Frost", "Slime"}): "Pyro Jack",
    frozenset({"Kodama", "Angel"}): "High Pixie",
    frozenset({"Zombie", "Slime"}): "Pyro Jack",
    # Ukobach: Pixie's fairy spark + Zombie's restless soul -> Ukobach,
    # the little furnace imp, obtainable from Floor 2 onwards (Pixie
    # is Floor 1, Zombie Floor 2), and a recruited Ukobach fuses with
    # Pixie into High Pixie.
    frozenset({"Pixie", "Zombie"}): "Ukobach",
    frozenset({"Pixie", "Ukobach"}): "High Pixie",
}


class Demon:
    """One demon instance (an enemy, or a party member)."""

    def __init__(self, name, data=None, level=None):
        defs = data if data is not None else BUILTIN_DEMONS
        base = defs.get(name)
        if base is None:
            # Unknown name: fall back to a generic Slime-shaped demon.
            base = BUILTIN_DEMONS["Slime"]
            name = "Slime"
        self.name = name
        self.level = level if level is not None else int(base.get("level", 1))
        self.max_hp = int(base.get("hp", 30))
        self.hp = self.max_hp
        self.max_mp = int(base.get("mp", 10))
        self.mp = self.max_mp
        self.attack = int(base.get("attack", 8))
        self.defense = int(base.get("defense", 4))
        self.exp_value = int(base.get("exp", 15))
        self.macca_value = int(base.get("macca", 20))
        self.skills = list(base.get("skills", ["Attack"]))
        self.weak = list(base.get("weak", []))
        self.resist = list(base.get("resist", []))
        self.sprite = base.get("sprite", f"{name.lower().replace(' ', '_')}.png")
        # Battle display size for this enemy's sprite, set in demons.json:
        #   "sprite_scale": 1.5   (0.25–3.0, 1.0 = normal)
        #   "sprite_offset_y": -10  (pixels; negative = sits higher)
        # Lets a boss loom large or a small imp sit low without
        # re-drawing the art. Clamped so a typo can't hide the sprite.
        try:
            self.sprite_scale = float(base.get("sprite_scale", 1.0) or 1.0)
        except (TypeError, ValueError):
            self.sprite_scale = 1.0
        self.sprite_scale = max(0.25, min(3.0, self.sprite_scale))
        try:
            self.sprite_offset_y = int(base.get("sprite_offset_y", 0) or 0)
        except (TypeError, ValueError):
            self.sprite_offset_y = 0
        self.sprite_offset_y = max(-80, min(80, self.sprite_offset_y))
        self.color = list(base.get("color", [200, 200, 200]))
        self.talk = base.get("talk", "...")
        # Transient battle flag: set by DEFEND, halving damage taken
        # until the enemy turn ends. Not saved (see to_dict).
        self.guarding = False

    def affinity(self, element):
        """Damage multiplier for an incoming element."""
        if element in self.weak:
            return 2.0
        if element in self.resist:
            return 0.5
        return 1.0

    def is_alive(self):
        return self.hp > 0

    def take_damage(self, amount):
        self.hp = max(0, self.hp - int(amount))
        return self.hp

    def heal(self, amount):
        self.hp = min(self.max_hp, self.hp + int(amount))

    def to_dict(self):
        return {"name": self.name, "level": self.level, "hp": self.hp,
                "max_hp": self.max_hp, "mp": self.mp, "max_mp": self.max_mp}

    @classmethod
    def from_dict(cls, d, data=None):
        defs = data if data is not None else BUILTIN_DEMONS
        if d["name"] not in defs:
            # A demon that no longer exists (removed/renamed since the
            # save was written): keep the saved name/level/HP/MP and
            # fill the rest with sane defaults, instead of crashing
            # or silently turning into a Slime (Demon.__init__'s
            # unknown-name fallback renames it).
            defs = {**defs, d["name"]: {
                "level": d.get("level", 1), "hp": d.get("max_hp", 30),
                "mp": d.get("max_mp", 10), "attack": 8, "defense": 4,
                "exp": 15, "macca": 20, "skills": ["Attack"],
                "weak": [], "resist": [],
                "sprite": f"{d['name'].lower().replace(' ', '_')}.png",
                "color": [200, 200, 200], "talk": "..."}}
        demon = cls(d["name"], data=defs, level=d.get("level", 1))
        demon.hp = d.get("hp", demon.max_hp)
        demon.max_hp = d.get("max_hp", demon.max_hp)
        demon.mp = d.get("mp", demon.max_mp)
        demon.max_mp = d.get("max_mp", demon.max_mp)
        return demon


def merged_demon_defs(custom):
    """Merge user JSON definitions over the builtins (user wins per-demon)."""
    merged = copy.deepcopy(BUILTIN_DEMONS)
    if isinstance(custom, dict):
        for name, entry in custom.items():
            if isinstance(entry, dict):
                merged[name] = {**merged.get(name, {}), **entry}
    return merged
