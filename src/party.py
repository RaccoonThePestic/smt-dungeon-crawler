"""Party: the hero + recruited demons, EXP, Macca, items, fusion."""
from __future__ import annotations
from .demon import Demon, FUSION_TABLE

ITEMS = {
    "Medicine":   {"heal": 40, "desc": "Restores 40 HP to one ally"},
    "Life Stone": {"heal": 999, "desc": "Fully restores one ally"},
    "Bead":       {"heal": 80, "desc": "Restores 80 HP to one ally"},
    "Chakra Drop": {"mp": 20, "desc": "Restores 20 MP"},
}

# Level thresholds: EXP needed to reach the next level (cumulative).
def exp_for_level(level):
    return 20 * level * level


class Party:
    MAX_DEMONS = 4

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

    def is_alive(self):
        return self.hp > 0

    def gain_exp(self, amount):
        self.exp += int(amount)
        leveled = False
        while self.exp >= exp_for_level(self.level):
            self.exp -= exp_for_level(self.level)
            self.level += 1
            self.max_hp += 10
            self.max_mp += 4
            self.attack += 2
            self.defense += 1
            self.hp = self.max_hp
            self.mp = self.max_mp
            leveled = True
            if self.level == 3 and "Bufu" not in self.skills:
                self.skills.append("Bufu")
            if self.level == 5 and "Zio" not in self.skills:
                self.skills.append("Zio")
            if self.level == 7 and "Hama" not in self.skills:
                self.skills.append("Hama")
        return leveled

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
        self.items[name] -= 1
        info = ITEMS.get(name, {"heal": 30})
        if target == "hero":
            self.hp = min(self.max_hp, self.hp + info.get("heal", 0))
            self.mp = min(self.max_mp, self.mp + info.get("mp", 0))
            return True, f"Used {name} on Hero."
        # Demon target: a Demon object (by identity), or a demon name.
        # A name heals only the first match — never every same-name
        # demon in the party.
        demon = target if isinstance(target, Demon) else next(
            (d for d in self.demons if d.name == target), None)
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
        if not a or not b or a is b:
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
                "items": dict(self.items), "skills": list(self.skills),
                "demons": [d.to_dict() for d in self.demons]}

    @classmethod
    def from_dict(cls, d, demon_data=None):
        p = cls()
        p.level = d.get("level", 1); p.exp = d.get("exp", 0)
        p.hp = d.get("hp", p.max_hp); p.max_hp = d.get("max_hp", 60)
        p.mp = d.get("mp", p.max_mp); p.max_mp = d.get("max_mp", 25)
        # Older saves have no attack/defense: rebuild them from the
        # level (gain_exp adds +2 attack / +1 defense per level), so a
        # levelled hero doesn't load back with level-1 stats.
        p.attack = d.get("attack", 12 + 2 * (p.level - 1))
        p.defense = d.get("defense", 6 + (p.level - 1))
        p.macca = d.get("macca", 0); p.items = dict(d.get("items", {}))
        p.skills = list(d.get("skills", ["Agi", "Dia"]))
        p.demons = [Demon.from_dict(x, data=demon_data) for x in d.get("demons", [])]
        return p
