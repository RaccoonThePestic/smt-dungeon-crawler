"""Party: the hero + recruited demons, EXP, Macca, items, fusion."""
from __future__ import annotations
from .demon import Demon, FUSION_TABLE, SKILLS

ITEMS = {
    "Medicine":   {"heal": 40, "desc": "Restores 40 HP to one ally"},
    "Life Stone": {"heal": 999, "desc": "Fully restores one ally"},
    "Bead":       {"heal": 80, "desc": "Restores 80 HP to one ally"},
    "Chakra Drop": {"mp": 20, "desc": "Restores 20 MP"},
}

# Level thresholds: EXP needed to reach the next level (cumulative).
def exp_for_level(level):
    return 20 * level * level


# Stat points: levelling no longer raises stats automatically. Each
# level awards POINTS_PER_LEVEL points the player spends on the
# level-up screen (Game 'levelup' state). Per-point gains are
# calibrated against the old automatic gains (+2 attack, +1 defense,
# +10 max HP, +4 max MP per level): at these values 5 points is
# worth roughly the same total (e.g. 2 attack + 1 defense + 1 HP +
# 1 MP = +2/+1/+8/+4, a touch less HP than the old +10).
POINTS_PER_LEVEL = 5
STAT_POINT_GAINS = {"attack": 1, "defense": 1, "max_hp": 8, "max_mp": 4}
STAT_POINT_ORDER = ["attack", "defense", "max_hp", "max_mp"]
STAT_POINT_LABELS = {"attack": "Attack", "defense": "Defense",
                     "max_hp": "Max HP", "max_mp": "Max MP"}


class Party:
    MAX_DEMONS = 5

    def __init__(self):
        self.hero_name = "Hero"
        self.level = 1
        self.exp = 0
        self.max_hp = 60
        self.hp = self.max_hp
        self.max_mp = 25
        self.mp = self.max_mp
        self.attack = 12
        self.defense = 6
        self.macca = 100
        self.items = {"Medicine": 2, "Life Stone": 1}
        self.demons = []  # list[Demon], recruited allies
        self.skills = ["Agi", "Dia"]
        self.pending_points = 0  # unspent stat points from level-ups
        self.new_skills = []  # skills learned by the latest gain_exp

    def is_alive(self):
        return self.hp > 0

    def gain_exp(self, amount):
        self.exp += int(amount)
        leveled = False
        self.new_skills = []
        while self.exp >= exp_for_level(self.level):
            self.exp -= exp_for_level(self.level)
            self.level += 1
            # No automatic stat gains: the player spends stat points
            # on the level-up screen instead (see spend_point). The
            # full HP/MP restore on level-up stays.
            self.pending_points += POINTS_PER_LEVEL
            self.hp = self.max_hp
            self.mp = self.max_mp
            leveled = True
            if self.level == 3 and "Bufu" not in self.skills:
                self.skills.append("Bufu")
                self.new_skills.append("Bufu")
            if self.level == 5 and "Zio" not in self.skills:
                self.skills.append("Zio")
                self.new_skills.append("Zio")
            if self.level == 7 and "Hama" not in self.skills:
                self.skills.append("Hama")
                self.new_skills.append("Hama")
        return leveled

    def spend_point(self, stat):
        """Spend one pending stat point on `stat` (a STAT_POINT_GAINS
        key). Raising max HP/MP raises current HP/MP by the same
        amount. Returns True if a point was spent."""
        if self.pending_points <= 0 or stat not in STAT_POINT_GAINS:
            return False
        gain = STAT_POINT_GAINS[stat]
        if stat == "max_hp":
            self.max_hp += gain
            self.hp += gain
        elif stat == "max_mp":
            self.max_mp += gain
            self.mp += gain
        else:
            setattr(self, stat, getattr(self, stat) + gain)
        self.pending_points -= 1
        return True

    def ally_count(self):
        """Number of allies the status screen lists: the Hero plus
        each recruited demon, fallen (0 HP) ones included — a fallen
        demon stays in the party until released or revived at the
        healing spring."""
        return 1 + len(self.demons)

    def ally_info(self, idx):
        """Status readout for one ally: idx 0 = Hero, 1+ = recruited
        demons in party order — the same convention as
        Battle.living_allies / ally_idx. Live values, so damage
        taken and MP spent show up. Skills are the usable ones
        (the plain 'Attack' placeholder is filtered out, exactly
        like Battle.demon_skill_options). The Hero has no elemental
        affinities. None when idx is out of range."""
        if idx == 0:
            return {"name": self.hero_name, "level": self.level,
                    "exp": self.exp, "exp_next": exp_for_level(self.level),
                    "hp": self.hp, "max_hp": self.max_hp,
                    "mp": self.mp, "max_mp": self.max_mp,
                    "attack": self.attack, "defense": self.defense,
                    "skills": [s for s in self.skills if s in SKILLS],
                    "weak": [], "resist": [],
                    "color": (255, 210, 90)}  # matches ui.GOLD
        demons = self.demons  # fallen (0 HP) demons are listed too
        if not 1 <= idx <= len(demons):
            return None
        demon = demons[idx - 1]
        return {"name": demon.name, "level": demon.level,
                "hp": demon.hp, "max_hp": demon.max_hp,
                "mp": demon.mp, "max_mp": demon.max_mp,
                "attack": demon.attack, "defense": demon.defense,
                "skills": [s for s in demon.skills
                           if s != "Attack" and s in SKILLS],
                "weak": list(demon.weak), "resist": list(demon.resist),
                "color": tuple(demon.color)}

    def add_item(self, name, count=1):
        if name.startswith("Macca"):
            try:
                self.macca += int(name.split("x")[1])
            except Exception:
                self.macca += 50
            return
        self.items[name] = self.items.get(name, 0) + count

    def use_item(self, name, target="hero"):
        if self.items.get(name, 0) <= 0:
            return False, "No such item."
        info = ITEMS.get(name, {"heal": 30})
        if target == "hero":
            self.items[name] -= 1
            self.hp = min(self.max_hp, self.hp + info.get("heal", 0))
            self.mp = min(self.max_mp, self.mp + info.get("mp", 0))
            return True, f"Used {name} on Hero."
        # Demon target: a Demon object (by identity), or a demon name.
        # A name heals only the first match — never every same-name
        # demon in the party. Resolved before the item is consumed:
        # a fallen demon can't be helped by an item (only the
        # healing spring revives), so refuse without spending it.
        demon = target if isinstance(target, Demon) else next(
            (d for d in self.demons if d.name == target), None)
        if demon is not None and not demon.is_alive():
            return False, f"{demon.name} has fallen."
        self.items[name] -= 1
        if demon is not None:
            demon.heal(info.get("heal", 0))
            demon.mp = min(demon.max_mp, demon.mp + info.get("mp", 0))
            return True, f"Used {name} on {demon.name}."
        return True, f"Used {name}."

    def recruit(self, demon):
        """Return True if the demon joined, False if the party is full."""
        if len(self.demons) >= self.MAX_DEMONS:
            return False
        self.demons.append(demon)
        return True

    def release(self, idx):
        """Release one recruited demon from the party (no fusion
        needed), freeing its slot so another demon can be
        recruited. idx uses the ally_info convention: 0 = Hero
        (refused — the Hero can't be released), 1+ = recruited
        demons in party order, fallen included. Returns the
        released Demon, or None when refused / out of range."""
        if idx < 1:
            return None
        demons = self.demons
        if idx > len(demons):
            return None
        demon = demons[idx - 1]
        self.demons.remove(demon)
        return demon

    def fuse(self, name_a, name_b, data=None):
        """Combine two party demons into a stronger one, or None.

        ``data`` is the merged demon definitions (custom demons.json
        over builtins), same as encounters/boss/save-load use. Without
        it the result silently fell back to builtin stats, so a fused
        demon ignored the player's own demons.json until a save/load
        rebuilt it with the custom stats.
        """
        result_name = FUSION_TABLE.get(frozenset({name_a, name_b}))
        if not result_name:
            return None
        a = next((d for d in self.demons if d.name == name_a), None)
        b = next((d for d in self.demons if d.name == name_b), None)
        if not a or not b or a is b or not a.is_alive() or not b.is_alive():
            return None
        # No duplicates: fusion must not create a second copy of a
        # species already in the party (the two ingredients being
        # consumed don't count — they are about to leave).
        if any(d.name == result_name for d in self.demons if d not in (a, b)):
            return None
        self.demons = [d for d in self.demons if d not in (a, b)]
        level = max(a.level, b.level) + 1
        result = Demon(result_name, data=data, level=level)
        result.max_hp += (level - result.level) * 5
        result.hp = result.max_hp
        self.demons.append(result)
        return result

    def all_fighters(self):
        """Hero (as a pseudo-demon) + demons, for battle damage."""
        return self.demons

    def to_dict(self):
        return {"level": self.level, "exp": self.exp, "hp": self.hp, "max_hp": self.max_hp,
                "mp": self.mp, "max_mp": self.max_mp, "attack": self.attack,
                "defense": self.defense, "macca": self.macca,
                "pending_points": self.pending_points,
                "items": dict(self.items), "skills": list(self.skills),
                "demons": [d.to_dict() for d in self.demons]}

    @classmethod
    def from_dict(cls, d, demon_data=None):
        p = cls()
        p.level = d.get("level", 1); p.exp = d.get("exp", 0)
        p.hp = d.get("hp", p.max_hp); p.max_hp = d.get("max_hp", 60)
        p.mp = d.get("mp", p.max_mp); p.max_mp = d.get("max_mp", 25)
        # Older saves have no attack/defense: rebuild them from the
        # level using the old automatic gains (+2 attack / +1 defense
        # per level, from before stat points existed), so a levelled
        # hero doesn't load back with level-1 stats.
        p.attack = d.get("attack", 12 + 2 * (p.level - 1))
        p.defense = d.get("defense", 6 + (p.level - 1))
        # Unspent stat points (older saves have none). Points are
        # normally spent on the level-up screen before explore
        # resumes, but persist them so they can never be lost.
        p.pending_points = d.get("pending_points", 0)
        p.macca = d.get("macca", 0); p.items = dict(d.get("items", {}))
        p.skills = list(d.get("skills", ["Agi", "Dia"]))
        p.demons = [Demon.from_dict(x, data=demon_data) for x in d.get("demons", [])]
        return p
