"""Turn-based battles + demon negotiation (the SMT signature).

Battle is a small state machine, decoupled from pygame rendering so
tests can drive it headlessly:
  - state: 'menu' -> 'fight' / 'skill' / 'talk' / 'item' / 'flee'
           -> 'enemy_turn' -> 'win' / 'lose' / 'recruited' / 'fled'
  - Turn order per round: Hero, then each living recruited demon in
    party order, then each living enemy.  Demons are controlled by
    the player (FIGHT / SKILL / DEFEND), not auto-attacking.
    Enemies spend their own MP: they heal a hurt ally (Dia/Media),
    cast damaging skills at demons weak to them (or sometimes at
    random), and otherwise attack physically.
    Tracked by actor_idx (0 = Hero, 1+ = demons in party order);
    current_actor() returns "Hero" or the Demon whose turn it is.
  - Skills use the SKILLS table; damage = power * affinity, reduced
    by the target's defense.  Weakness (x2) prints "WEAK!".
  - TALK: negotiation (hero only).  Each demon has a mood.  Offering
    Macca (or being friendly) raises it; threatening can extort Macca
    but may anger the demon.  At mood >= 2 the demon may join if
    there is room in the party; a species already in the party
    leaves a gift (healing or Macca) and departs instead.
"""
from __future__ import annotations
import random
from .demon import Demon, SKILLS

ENCOUNTER_TABLE = {
    0: ["Pixie", "Kodama", "Slime"],
    1: ["Jack Frost", "Slime", "Zombie"],
    2: ["Angel", "Zombie", "Jack Frost", "Ukobach"],
}


def roll_encounter(floor_index, rng=None, data=None):
    rng = rng or random
    pool = ENCOUNTER_TABLE.get(floor_index, ENCOUNTER_TABLE[0])
    count = 1 if rng.random() < 0.7 else 2
    return [Demon(rng.choice(pool), data=data) for _ in range(count)]


def skill_damage(attacker_attack, skill_name, target):
    skill = SKILLS.get(skill_name, SKILLS["Attack"])
    if skill["element"] == "heal":
        return 0
    mult = target.affinity(skill["element"])
    raw = skill["power"] + attacker_attack * 0.6 - target.defense * 0.5
    return max(1, int(raw * mult)), mult


def skill_needs_ally_target(skill_name):
    """True for single-target heals (Dia): the caster picks who to heal.
    Media heals the whole party, so it needs no target."""
    skill = SKILLS.get(skill_name)
    return bool(skill) and skill["element"] == "heal" and skill_name != "Media"


class Battle:
    def __init__(self, party, enemies, rng=None, is_boss=False):
        self.party = party
        self.enemies = list(enemies)
        self.rng = rng or random.Random()
        self.is_boss = is_boss
        self.state = "menu"       # menu, win, lose, recruited, fled, enemy_turn
        self.log = ["A demon appears!"]
        self.talk_target = 0
        self.mood = 0             # negotiation mood for talk_target
        self.selected_skill = None
        self.actor_idx = 0        # 0 = Hero, 1+ = party demons in order
        self.target_idx = 0       # shared target, cycles through living enemies
        self.events = []          # battle fx events (see drain_events)

    # -- turn order ------------------------------------------------------
    def _actors(self):
        """Actors for this round: "Hero", then living recruited demons."""
        return ["Hero"] + [d for d in self.party.demons if d.is_alive()]

    def current_actor(self):
        """Return "Hero" or the Demon whose turn it is."""
        actors = self._actors()
        if not 0 <= self.actor_idx < len(actors):
            return "Hero"
        return actors[self.actor_idx]

    def current_actor_name(self):
        actor = self.current_actor()
        return "Hero" if actor == "Hero" else actor.name

    def _advance_actor(self):
        """Move to the next actor; after the last one, enemies act."""
        if self._check_end():
            return
        self.actor_idx += 1
        actors = self._actors()
        while (self.actor_idx < len(actors)
               and isinstance(actors[self.actor_idx], Demon)
               and not actors[self.actor_idx].is_alive()):
            self.actor_idx += 1
        if self.actor_idx >= len(actors):
            self._enemy_turn()  # resets actor_idx to 0, state to menu
        else:
            self.state = "menu"

    def _after_action(self):
        """After one actor acts (and the battle hasn't ended), advance."""
        if self._check_end():
            return
        self._advance_actor()

    # Kept for callers of the old name; identical behaviour.
    def _after_hero_action(self):
        self._after_action()

    def drain_events(self):
        """Return the battle fx events since the last drain, and clear.

        Events are purely additive reporting for the Game's animation
        layer — they never change damage, turn order, or state:
          hit:    {"kind": "hit", "attacker", "target", "damage",
                   "element", "weak", "resisted", "target_id" and/or
                   "attacker_id" + "slot" for enemy hits on allies}
          heal:   {"kind": "heal", "caster", "target", "amount", "slot"}
          defend: {"kind": "defend", "actor", "slot"}
        Damage is the amount after resistances / guard halving; healing
        is the HP actually restored (clamped to the target's max HP).
        """
        events, self.events = self.events, []
        return events

    def _ally_slot_index(self, ally):
        """Party-grid slot for a heal/hit target: Hero 0, demons 1+."""
        if ally is None:
            return 0
        for i, d in enumerate(self.party.demons):
            if d is ally:
                return 1 + i
        return None

    def cycle_target(self, direction):
        """Move the shared target -1/+1 through living enemies."""
        living = self.living_enemies()
        if not living:
            return self.target_idx
        self.target_idx = (self.target_idx + direction) % len(living)
        return self.target_idx

    def _target(self, target_idx=None):
        living = self.living_enemies()
        if not living:
            return None
        idx = self.target_idx if target_idx is None else target_idx
        return living[min(max(idx, 0), len(living) - 1)]

    # -- helpers ---------------------------------------------------------
    def living_enemies(self):
        return [e for e in self.enemies if e.is_alive()]

    def enemy_info(self, target_idx=None):
        """Analysis readout for one enemy (default: the current
        target): name, level, current/max HP and MP, weaknesses and
        resistances. Live values, so damage dealt and MP spent so
        far in the battle show up. None when no enemy is alive."""
        enemy = self._target(target_idx)
        if enemy is None:
            return None
        return {"name": enemy.name, "level": enemy.level,
                "hp": enemy.hp, "max_hp": enemy.max_hp,
                "mp": enemy.mp, "max_mp": enemy.max_mp,
                "weak": list(enemy.weak), "resist": list(enemy.resist)}

    def living_allies(self):
        """Heal targets: the Hero (None) + each living recruited demon."""
        return [None] + [d for d in self.party.demons if d.is_alive()]

    @staticmethod
    def ally_name(ally):
        return "Hero" if ally is None else ally.name

    def _heal_ally(self, ally, amount):
        """Heal an ally (None = Hero); return the HP actually restored."""
        if ally is None:
            before = self.party.hp
            self.party.hp = min(self.party.max_hp, self.party.hp + amount)
            return self.party.hp - before
        before = ally.hp
        ally.heal(amount)
        return ally.hp - before

    def _heal_event(self, caster, ally, amount):
        """Heal an ally and, if any HP was actually restored, report a
        heal event for the animation layer."""
        actual = self._heal_ally(ally, amount)
        if actual > 0:
            self.events.append({"kind": "heal", "caster": caster,
                                "target": self.ally_name(ally),
                                "amount": actual,
                                "slot": self._ally_slot_index(ally)})
        return actual

    def _check_end(self):
        if not self.living_enemies():
            self.state = "win"
            exp = sum(e.exp_value for e in self.enemies)
            macca = sum(e.macca_value for e in self.enemies)
            self.party.macca += macca
            leveled = self.party.gain_exp(exp)
            self.log.append(f"Victory! +{exp} EXP, +{macca} Macca.")
            if leveled:
                self.log.append(f"Hero reached Lv.{self.party.level}!")
            return True
        if not self.party.is_alive():
            self.state = "lose"
            self.log.append("The party fell...")
            return True
        return False

    # -- enemy actions ---------------------------------------------------
    def _enemy_turn(self):
        for enemy in self.living_enemies():
            if not self.party.is_alive():
                break
            if self._enemy_heal(enemy):
                continue
            if self._enemy_cast(enemy):
                continue
            self._enemy_physical(enemy)
        # Guarding only lasts until the enemy turn is over.
        for d in self.party.demons:
            d.guarding = False
        self.actor_idx = 0
        if self._check_end():
            return
        self.state = "menu"

    def _enemy_skills(self, enemy, heal):
        """Affordable non-Attack skills the enemy knows: heals when
        heal is True, damaging skills otherwise."""
        names = []
        for name in enemy.skills:
            skill = SKILLS.get(name)
            if name == "Attack" or not skill:
                continue
            if (skill["element"] == "heal") != heal:
                continue
            if enemy.mp >= skill["cost"]:
                names.append(name)
        return names

    def _enemy_heal_event(self, caster, ally, amount):
        """Heal a fellow enemy and report a heal event. Enemies have
        no party-grid slot (slot None); target_id lets the fx layer
        put the +N over the healed enemy's sprite."""
        before = ally.hp
        ally.heal(amount)
        actual = ally.hp - before
        if actual > 0:
            self.events.append({"kind": "heal", "caster": caster,
                                "target": ally.name, "amount": actual,
                                "slot": None, "target_id": id(ally)})
        return actual

    def _enemy_heal(self, enemy):
        """Cast Dia/Media if the enemy or a fellow enemy is below
        40% HP: Media when two or more are hurt (or it is the only
        heal known), otherwise Dia on the most-hurt enemy. Returns
        True if the enemy spent its turn healing."""
        heals = self._enemy_skills(enemy, heal=True)
        if not heals:
            return False
        hurt = [e for e in self.living_enemies() if e.hp < 0.4 * e.max_hp]
        if not hurt:
            return False
        if "Media" in heals and (len(hurt) >= 2 or "Dia" not in heals):
            skill_name = "Media"
        else:
            skill_name = "Dia" if "Dia" in heals else heals[0]
        skill = SKILLS[skill_name]
        enemy.mp -= skill["cost"]
        healed = skill["power"]
        if skill_name == "Media":
            for ally in self.living_enemies():
                self._enemy_heal_event(enemy.name, ally, healed)
            self.log.append(f"{enemy.name} casts Media, healing the enemies for {healed} HP.")
        else:
            ally = min(hurt, key=lambda e: e.hp / e.max_hp)
            self._enemy_heal_event(enemy.name, ally, healed)
            self.log.append(f"{enemy.name} casts {skill_name}, restoring {healed} HP to {ally.name}.")
        return True

    def _enemy_cast(self, enemy):
        """Cast a damaging skill: always at a demon weak to one of
        its elements, otherwise sometimes (~35%, ~45% for the boss,
        which prefers Agi) at a random party member. Returns True
        if the enemy spent its turn casting."""
        skills = self._enemy_skills(enemy, heal=False)
        if not skills:
            return False
        demons = [d for d in self.party.demons if d.is_alive()]
        # Exploit a weakness whenever one is on offer.
        weak = [(name, d) for name in skills for d in demons
                if SKILLS[name]["element"] in d.weak]
        if weak:
            skill_name, target = self.rng.choice(weak)
            self._enemy_skill_hit(enemy, skill_name, target)
            return True
        chance = 0.45 if self.is_boss else 0.35
        if self.rng.random() >= chance:
            return False
        if self.is_boss and "Agi" in skills:
            skill_name = "Agi"
        else:
            skill_name = self.rng.choice(skills)
        # Same targeting flavour as a physical hit.
        target = None
        if demons and self.rng.random() < 0.4:
            target = self.rng.choice(demons)
        self._enemy_skill_hit(enemy, skill_name, target)
        return True

    def _enemy_skill_hit(self, enemy, skill_name, target):
        """Resolve one enemy skill cast. target None = the Hero
        (neutral to every element). Guarding halves the damage,
        exactly as for a physical hit."""
        skill = SKILLS[skill_name]
        enemy.mp -= skill["cost"]
        if target is None:
            mult = 1.0
            defense = self.party.defense
            target_name = "Hero"
            slot = 0
        else:
            mult = target.affinity(skill["element"])
            defense = target.defense
            target_name = target.name
            slot = self._ally_slot_index(target)
        raw = skill["power"] + enemy.attack * 0.6 - defense * 0.5
        dmg = max(1, int(raw * mult))
        guarded = target is not None and getattr(target, "guarding", False)
        if guarded:
            dmg = max(1, dmg // 2)
        if target is None:
            self.party.hp = max(0, self.party.hp - dmg)
        else:
            target.take_damage(dmg)
        msg = f"{enemy.name}'s {skill_name} hits {target_name} for {dmg}"
        if guarded:
            msg += " (guarded)"
        msg += "."
        if mult >= 2.0:
            msg += " WEAK!"
        elif mult <= 0.5:
            msg += " Resisted."
        self.log.append(msg)
        self.events.append({"kind": "hit", "attacker": enemy.name,
                            "attacker_id": id(enemy),
                            "target": target_name, "damage": dmg,
                            "element": skill["element"],
                            "weak": mult >= 2.0, "resisted": mult <= 0.5,
                            "slot": slot})
        if target is not None and not target.is_alive():
            self.log.append(f"{target.name} was defeated!")
            target.guarding = False  # fallen: stays in party at 0 HP

    def _enemy_physical(self, enemy):
        # Enemies sometimes target a demon instead (they soak damage).
        # A demon target takes the hit against its own Defense and
        # phys affinity, exactly as for a skill; the Hero is neutral.
        living = [d for d in self.party.demons if d.is_alive()]
        if living and self.rng.random() < 0.4:
            target = self.rng.choice(living)
            mult = target.affinity("phys")
            dmg = max(1, int((enemy.attack * 0.9 - target.defense * 0.4) * mult))
            guarded = getattr(target, "guarding", False)
            if guarded:
                dmg = max(1, dmg // 2)
            target.take_damage(dmg)
            msg = f"{enemy.name} hits {target.name} for {dmg}"
            if guarded:
                msg += " (guarded)"
            msg += "."
            if mult >= 2.0:
                msg += " WEAK!"
            elif mult <= 0.5:
                msg += " Resisted."
            self.log.append(msg)
            self.events.append({"kind": "hit", "attacker": enemy.name,
                                "attacker_id": id(enemy),
                                "target": target.name, "damage": dmg,
                                "element": "phys", "weak": mult >= 2.0,
                                "resisted": mult <= 0.5,
                                "slot": self._ally_slot_index(target)})
            if not target.is_alive():
                self.log.append(f"{target.name} was defeated!")
                target.guarding = False  # fallen: stays in party at 0 HP
        else:
            dmg = max(1, int(enemy.attack * 0.9 - self.party.defense * 0.4))
            self.party.hp = max(0, self.party.hp - dmg)
            self.log.append(f"{enemy.name} hits Hero for {dmg}.")
            self.events.append({"kind": "hit", "attacker": enemy.name,
                                "attacker_id": id(enemy),
                                "target": "Hero", "damage": dmg,
                                "element": "phys", "weak": False,
                                "resisted": False, "slot": 0})

    # -- hero actions ----------------------------------------------------
    def hero_attack(self, target_idx=None):
        if self.state != "menu":
            return
        if self.current_actor() != "Hero":
            self.log.append("It is not the Hero's turn.")
            return
        target = self._target(target_idx)
        if target is None:
            return
        mult = target.affinity("phys")
        dmg = max(1, int((self.party.attack * 1.0 - target.defense * 0.5) * mult))
        target.take_damage(dmg)
        msg = f"Hero attacks {target.name} for {dmg}."
        if mult >= 2.0:
            msg += " WEAK!"
        elif mult <= 0.5:
            msg += " Resisted."
        self.log.append(msg)
        self.events.append({"kind": "hit", "attacker": "Hero",
                            "target": target.name, "damage": dmg,
                            "element": "phys", "weak": mult >= 2.0,
                            "resisted": mult <= 0.5, "target_id": id(target)})
        self._after_action()

    def hero_skill(self, skill_name, target_idx=None, ally_idx=None):
        """Hero skill. For Dia, ally_idx picks who is healed (0 = Hero,
        1+ = demons in party order); with no ally_idx it heals the Hero,
        as before. Media heals the whole party."""
        if self.state != "menu":
            return
        if self.current_actor() != "Hero":
            self.log.append("It is not the Hero's turn.")
            return
        skill = SKILLS.get(skill_name)
        if not skill:
            self.log.append("Unknown skill.")
            return
        if skill_needs_ally_target(skill_name) and ally_idx is not None:
            if not 0 <= ally_idx < len(self.living_allies()):
                self.log.append("No such ally.")
                return
        if self.party.mp < skill["cost"]:
            self.log.append("Not enough MP!")
            self.state = "menu"
            return
        self.party.mp -= skill["cost"]
        if skill["element"] == "heal":
            healed = skill["power"]
            if skill_name == "Media":
                self._heal_event("Hero", None, healed)
                for ally in self.party.demons:
                    if ally.is_alive():
                        self._heal_event("Hero", ally, healed)
                self.log.append(f"{skill_name} heals the whole party for {healed} HP.")
            else:
                ally = self.living_allies()[ally_idx] if ally_idx is not None else None
                self._heal_event("Hero", ally, healed)
                self.log.append(f"{skill_name} restores {healed} HP to {self.ally_name(ally)}.")
            self._after_action()
            return
        target = self._target(target_idx)
        if target is None:
            return
        dmg, mult = skill_damage(self.party.attack, skill_name, target)
        target.take_damage(dmg)
        msg = f"{skill_name} hits {target.name} for {dmg}."
        if mult >= 2.0:
            msg += " WEAK!"
        elif mult <= 0.5:
            msg += " Resisted."
        self.log.append(msg)
        self.events.append({"kind": "hit", "attacker": "Hero",
                            "target": target.name, "damage": dmg,
                            "element": skill["element"],
                            "weak": mult >= 2.0, "resisted": mult <= 0.5,
                            "target_id": id(target)})
        self._after_action()

    def hero_item(self, item_name, ally_idx=None):
        """Hero uses an item. ally_idx picks who it is used on (0 = Hero,
        1+ = demons in party order, same convention as Dia); with no
        ally_idx it targets the Hero, as before."""
        if self.state != "menu":
            return
        if self.current_actor() != "Hero":
            self.log.append("It is not the Hero's turn.")
            return
        target = "hero"
        if ally_idx is not None:
            allies = self.living_allies()
            if not 0 <= ally_idx < len(allies):
                self.log.append("No such ally.")
                return
            ally = allies[ally_idx]
            target = "hero" if ally is None else ally
        ok, msg = self.party.use_item(item_name, target)
        self.log.append(msg)
        if ok:
            self._after_action()
        else:
            self.state = "menu"

    def hero_flee(self):
        if self.state != "menu":
            return
        if self.current_actor() != "Hero":
            self.log.append("It is not the Hero's turn.")
            return
        if self.is_boss:
            self.log.append("You cannot flee from the boss!")
            self.state = "menu"
            return
        if self.rng.random() < 0.65:
            self.state = "fled"
            self.log.append("Escaped successfully!")
        else:
            self.log.append("Could not escape!")
            self._enemy_turn()

    # -- demon actions ---------------------------------------------------
    def demon_skill_options(self, demon):
        """Usable skills for a demon's SKILL submenu (no plain Attack)."""
        return [s for s in demon.skills if s != "Attack" and s in SKILLS]

    def _is_demons_turn(self, demon):
        if self.state != "menu":
            return False
        actor = self.current_actor()
        if actor == "Hero" or actor is not demon:
            self.log.append(f"It is not {demon.name}'s turn.")
            return False
        if not demon.is_alive():
            return False
        return True

    def demon_attack(self, demon, target_idx=None):
        """That demon attacks the selected target with its own attack."""
        if not self._is_demons_turn(demon):
            return False
        target = self._target(target_idx)
        if target is None:
            return False
        mult = target.affinity("phys")
        dmg = max(1, int((demon.attack * 0.9 - target.defense * 0.4) * mult))
        target.take_damage(dmg)
        msg = f"{demon.name} attacks {target.name} for {dmg}."
        if mult >= 2.0:
            msg += " WEAK!"
        elif mult <= 0.5:
            msg += " Resisted."
        self.log.append(msg)
        self.events.append({"kind": "hit", "attacker": demon.name,
                            "target": target.name, "damage": dmg,
                            "element": "phys", "weak": mult >= 2.0,
                            "resisted": mult <= 0.5, "target_id": id(target)})
        self._after_action()
        return True

    def demon_skill(self, demon, skill_name, target_idx=None, ally_idx=None):
        """That demon uses one of its own skills, spending its own MP.
        For Dia, ally_idx picks who is healed (0 = Hero, 1+ = demons);
        with no ally_idx it heals the most-hurt ally, as before."""
        if not self._is_demons_turn(demon):
            return False
        if skill_name == "Attack":
            return self.demon_attack(demon, target_idx)
        skill = SKILLS.get(skill_name)
        if not skill or skill_name not in demon.skills:
            self.log.append(f"{demon.name} doesn't know {skill_name}.")
            return False
        if skill_needs_ally_target(skill_name) and ally_idx is not None:
            if not 0 <= ally_idx < len(self.living_allies()):
                self.log.append("No such ally.")
                return False
        if demon.mp < skill["cost"]:
            self.log.append("Not enough MP!")
            return False
        demon.mp -= skill["cost"]
        if skill["element"] == "heal":
            if skill_name == "Media":
                healed = skill["power"]
                self._heal_event(demon.name, None, healed)
                for ally in self.party.demons:
                    if ally.is_alive():
                        self._heal_event(demon.name, ally, healed)
                self.log.append(f"{demon.name} casts Media, healing the party for {healed} HP.")
            else:  # Dia: heal the chosen ally, or the most-hurt by HP fraction
                if ally_idx is not None:
                    ally = self.living_allies()[ally_idx]
                else:
                    candidates = [(self.party.hp / self.party.max_hp, None)]
                    candidates += [(d.hp / d.max_hp, d)
                                   for d in self.party.demons if d.is_alive()]
                    _frac, ally = min(candidates, key=lambda c: c[0])
                healed = skill["power"]
                self._heal_event(demon.name, ally, healed)
                self.log.append(f"{demon.name} casts {skill_name}, restoring {healed} HP to {self.ally_name(ally)}.")
            self._after_action()
            return True
        target = self._target(target_idx)
        if target is None:
            return False
        dmg, mult = skill_damage(demon.attack, skill_name, target)
        target.take_damage(dmg)
        msg = f"{demon.name}'s {skill_name} hits {target.name} for {dmg}."
        if mult >= 2.0:
            msg += " WEAK!"
        elif mult <= 0.5:
            msg += " Resisted."
        self.log.append(msg)
        self.events.append({"kind": "hit", "attacker": demon.name,
                            "target": target.name, "damage": dmg,
                            "element": skill["element"],
                            "weak": mult >= 2.0, "resisted": mult <= 0.5,
                            "target_id": id(target)})
        self._after_action()
        return True

    def demon_defend(self, demon):
        """That demon guards until after the enemy turn (halved damage)."""
        if not self._is_demons_turn(demon):
            return False
        demon.guarding = True
        self.log.append(f"{demon.name} takes a defensive stance.")
        self.events.append({"kind": "defend", "actor": demon.name,
                            "slot": self._ally_slot_index(demon)})
        self._after_action()
        return True

    # -- negotiation -----------------------------------------------------
    def talk(self, choice, target_idx=0):
        """choice: 'friendly' | 'gift' | 'threaten'.

        friendly: +1 mood. gift: spend 20 Macca, +2 mood.
        threaten: 50% extort Macca (mood -1, may anger), 50% anger.
        At mood >= 2 the demon joins (if room) -> state 'recruited'.
        A demon whose species is already in the party never joins:
        it heals the party or gives Macca, then departs instead.
        Hero-only: talking is the Hero's action.
        """
        if self.state != "menu":
            return
        if self.current_actor() != "Hero":
            self.log.append("Only the Hero can negotiate.")
            return
        enemies = self.living_enemies()
        if not enemies:
            return
        target = enemies[min(target_idx, len(enemies) - 1)]
        if self.is_boss:
            # Bosses refuse negotiation (like fleeing): without this a
            # single gift recruited the Minotaur for 20 Macca, the
            # battle ended as 'recruited' instead of 'win', and the
            # game could never be won from that path.
            self.log.append(f"{target.name} will not listen!")
            self.state = "menu"
            return
        if choice == "friendly":
            self.mood += 1
            self.log.append(f'You speak kindly. "{target.talk}"')
        elif choice == "gift":
            if self.party.macca < 20:
                self.log.append("Not enough Macca to offer.")
                return
            self.party.macca -= 20
            self.mood += 2
            self.log.append(f"You offer 20 Macca. {target.name} looks pleased!")
        elif choice == "threaten":
            if self.rng.random() < 0.5:
                gained = 10 + self.rng.randrange(30)
                self.party.macca += gained
                self.mood -= 1
                self.log.append(f"{target.name} hands over {gained} Macca, trembling.")
            else:
                self.mood = -1
                self.log.append(f"{target.name} is enraged! It attacks!")
                self._enemy_turn()
                return
        else:
            self.log.append("...")
            return

        if self.mood >= 2:
            if any(d.name == target.name for d in self.party.demons):
                # No duplicates: a demon whose species already travels
                # with you will not join. It leaves a parting gift
                # instead — healing for the whole party, or Macca —
                # then departs, exactly like the party-full case.
                # (Checked before recruit, so a duplicate gets the
                # gift even when the party is also full.)
                if self.rng.random() < 0.5:
                    self._heal_event(target.name, None, 30)
                    for ally in self.party.demons:
                        if ally.is_alive():
                            self._heal_event(target.name, ally, 30)
                    self.log.append(f"{target.name} already travels with you! It heals your party and departs.")
                else:
                    gained = 30 + self.rng.randrange(31)
                    self.party.macca += gained
                    self.log.append(f"{target.name} already travels with you! It gives you {gained} Macca and departs.")
                self.enemies = [e for e in self.enemies if e is not target]
                if not self.living_enemies():
                    self.state = "recruited"
                else:
                    self.state = "menu"
                    self.actor_idx = 0
                self.mood = 0
            elif self.party.recruit(target):
                self.enemies = [e for e in self.enemies if e is not target]
                self.log.append(f"{target.name} joined your party!")
                if not self.living_enemies():
                    self.state = "recruited"
                    exp = sum(e.exp_value for e in self.enemies)
                    self.party.gain_exp(exp)
                else:
                    self.state = "menu"
                    self.actor_idx = 0
                self.mood = 0
            else:
                self.log.append("Your party is full! The demon leaves.")
                self.enemies = [e for e in self.enemies if e is not target]
                if not self.living_enemies():
                    self.state = "recruited"
                self.mood = 0
        else:
            self.log.append(f"{target.name} is listening... (mood {self.mood}/2)")
            self.state = "menu"
