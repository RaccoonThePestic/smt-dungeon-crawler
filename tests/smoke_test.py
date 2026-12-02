#!/usr/bin/env python3
"""Headless smoke test: run with
    SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m tests.smoke_test
from the project root, or: python tests/smoke_test.py

Covers: startup/title, movement/turning, rendering a frame,
a full battle, demon recruitment via Talk, fusion, and the
boss-to-win path (simulated by fighting the Minotaur with a
strong party in the test harness).
"""
import importlib.util
import json
import os
import random
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pygame  # noqa: E402

from src.assets import AssetManager  # noqa: E402
from src.battle import Battle, roll_encounter  # noqa: E402
from src.demon import Demon, merged_demon_defs  # noqa: E402
from src.game import Game  # noqa: E402
from src.map import BUILTIN_CHESTS, BUILTIN_MAPS, FloorMap  # noqa: E402
from src.party import ITEMS, POINTS_PER_LEVEL, STAT_POINT_GAINS, Party  # noqa: E402
from src.player import Player  # noqa: E402
from src.raycaster import FLOOR_PALETTES, Raycaster, floor_palette  # noqa: E402


class SmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.init()
        pygame.display.set_mode((960, 540))

    def test_assets_load_without_crash(self):
        assets = AssetManager().load_all()
        inv = assets.list_inventory()
        self.assertIn("stone", inv["wall_textures"])
        self.assertIn("pixie", inv["demon_sprites"])
        # Ukobach now ships with a placeholder sprite and real stats,
        # so it loads as itself instead of falling back to a ghost.
        self.assertIn("ukobach", inv["demon_sprites"])
        sprite = assets.demon_sprite(Demon("Ukobach", data=merged_demon_defs(assets.demon_defs)))
        self.assertIsNotNone(sprite)

    def test_title_movement_and_render(self):
        game = Game(rng=random.Random(1))
        self.assertEqual(game.state, "title")
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.state, "explore")
        start = game.player.pos
        # Turn first (turning cannot trigger an encounter).
        game.handle_key(pygame.K_d)  # turn right
        self.assertEqual(game.player.direction, 2)
        game.handle_key(pygame.K_a)
        self.assertEqual(game.player.direction, 1)
        # Automap toggle (before moving, so we are still in explore).
        game.handle_key(pygame.K_m)
        self.assertTrue(game.show_map)
        # Then move; a random encounter may start a battle, which is fine.
        game.handle_key(pygame.K_w)
        self.assertIn(game.state, ("explore", "battle"))
        # Render one frame without error, in either state.
        surf = pygame.Surface((960, 540))
        game.render(surf)

    def test_key_repeat_guard(self):
        # Browsers auto-repeat held keys; desktop pygame does not.
        # handle_event must act once per physical press for action
        # keys (M toggles once even if KEYDOWN repeats while held —
        # the "minimap doesn't work on Mac" report), while movement
        # keys may repeat (hold W to keep walking).
        def ev(type_, key):
            return pygame.event.Event(type_, key=key)
        game = Game(rng=random.Random(1))
        game.handle_event(ev(pygame.KEYDOWN, pygame.K_RETURN))
        game.handle_event(ev(pygame.KEYUP, pygame.K_RETURN))
        self.assertEqual(game.state, "explore")
        # Press M and hold it: repeat KEYDOWNs must not re-toggle.
        game.handle_event(ev(pygame.KEYDOWN, pygame.K_m))
        self.assertTrue(game.show_map)
        game.handle_event(ev(pygame.KEYDOWN, pygame.K_m))  # auto-repeat
        game.handle_event(ev(pygame.KEYDOWN, pygame.K_m))  # auto-repeat
        self.assertTrue(game.show_map)
        # Release and press again: toggles off.
        game.handle_event(ev(pygame.KEYUP, pygame.K_m))
        game.handle_event(ev(pygame.KEYDOWN, pygame.K_m))
        self.assertFalse(game.show_map)
        game.handle_event(ev(pygame.KEYUP, pygame.K_m))
        # Movement repeats: two W KEYDOWNs without a KEYUP move twice
        # (resetting any random encounter between them).
        start_x = game.player.x
        game.handle_event(ev(pygame.KEYDOWN, pygame.K_w))
        game.state = "explore"
        game.battle = None
        game.handle_event(ev(pygame.KEYDOWN, pygame.K_w))  # auto-repeat
        self.assertEqual(game.player.x, start_x + 2)
        game.handle_event(ev(pygame.KEYUP, pygame.K_w))

    def test_digit_keys_save_and_load(self):
        # Mac laptops send media keys for F5/F9, so 5/9 are accepted
        # as save/load alternates.
        import src.save as save_mod
        with tempfile.TemporaryDirectory() as tmp:
            old_path = save_mod.SAVE_PATH
            save_mod.SAVE_PATH = os.path.join(tmp, "save.json")
            try:
                game = Game(rng=random.Random(1))
                game.state = "explore"
                game.player.x, game.player.y = 3, 1
                game.handle_key(pygame.K_5)
                self.assertTrue(os.path.exists(save_mod.SAVE_PATH))
                game2 = Game(rng=random.Random(1))
                game2.state = "explore"
                game2.handle_key(pygame.K_9)
                self.assertEqual((game2.player.x, game2.player.y), (3, 1))
            finally:
                save_mod.SAVE_PATH = old_path

    def test_audio_music_and_sfx(self):
        # Verifies the starter audio end-to-end through the game, not
        # just by decoding the files: music starts on leaving the
        # title screen, stays playing into battle, and both SFX load
        # and play via the game's own chest / encounter paths.
        game = Game(rng=random.Random(1))
        self.assertTrue(game.audio.enabled)
        self.assertIn("dungeon", game.assets.music)
        self.assertIn("chest", game.assets.sfx)
        self.assertIn("encounter", game.assets.sfx)
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.state, "explore")
        self.assertTrue(pygame.mixer.music.get_busy())
        # Chest path: stand on the first chest tile and step.
        chest = game.floor_map.chests[0]
        game.player.x, game.player.y = chest["x"], chest["y"]
        game._after_step(True)
        self.assertIn(0, game.floor_map.opened_chests)
        self.assertIn("chest", game.audio._sounds)
        # Encounter path: starting a battle plays the encounter sting
        # and the music keeps looping underneath it.
        game.start_battle()
        self.assertEqual(game.state, "battle")
        self.assertIn("encounter", game.audio._sounds)
        self.assertTrue(pygame.mixer.music.get_busy())

    def test_full_battle(self):
        party = Party()
        party.attack = 60  # strong enough to finish quickly in test
        # (60, not 30: Slime resists phys, so FIGHT damage is halved)
        battle = Battle(party, [Demon("Slime"), Demon("Pixie")], rng=random.Random(2))
        for _ in range(30):
            if battle.state != "menu":
                break
            battle.hero_attack(0)
        self.assertIn(battle.state, ("win", "lose", "recruited", "fled"))
        self.assertEqual(battle.state, "win")
        self.assertGreater(party.macca, 100)

    def test_recruitment_via_talk(self):
        party = Party()
        party.macca = 500
        battle = Battle(party, [Demon("Pixie")], rng=random.Random(3))
        battle.talk("gift")   # +2 mood, should recruit immediately
        self.assertEqual(battle.state, "recruited")
        self.assertEqual(len(party.demons), 1)
        self.assertEqual(party.demons[0].name, "Pixie")

    def test_fusion(self):
        party = Party()
        party.recruit(Demon("Pixie"))
        party.recruit(Demon("Jack Frost"))
        result = party.fuse("Pixie", "Jack Frost")
        self.assertIsNotNone(result)
        self.assertEqual(result.name, "Pyro Jack")
        self.assertEqual(len(party.demons), 1)

    def test_talk_duplicate_heals_party_and_leaves(self):
        # No duplicates: negotiating with a species already in the
        # party never recruits a second copy. Seed 1 rolls the
        # heal gift: Hero and demons +30 HP (capped), demon departs,
        # the other enemy keeps the battle going.
        party = Party()
        party.macca = 500
        pixie = Demon("Pixie")
        party.recruit(pixie)
        party.hp = 10
        pixie.hp = 5
        battle = Battle(party, [Demon("Pixie"), Demon("Slime")],
                        rng=random.Random(1))
        battle.talk("gift")   # +2 mood, duplicate -> gift instead
        self.assertEqual(len(party.demons), 1)
        self.assertIs(party.demons[0], pixie)
        self.assertEqual(party.hp, 40)
        self.assertEqual(pixie.hp, pixie.max_hp)   # 5 + 30, capped
        self.assertEqual([e.name for e in battle.living_enemies()], ["Slime"])
        self.assertEqual(battle.state, "menu")
        self.assertEqual(battle.mood, 0)
        heals = [e for e in battle.drain_events() if e["kind"] == "heal"]
        self.assertEqual(len(heals), 2)   # Hero + Pixie
        self.assertIn("already travels with you", battle.log[-1])

    def test_talk_duplicate_gives_macca_and_leaves(self):
        # Seed 0 rolls the money gift: 30-60 Macca, no recruit, and
        # as the only enemy its departure ends the battle.
        party = Party()
        party.macca = 500
        party.recruit(Demon("Pixie"))
        battle = Battle(party, [Demon("Pixie")], rng=random.Random(0))
        battle.talk("gift")
        check = random.Random(0)
        check.random()   # the 50/50 heal-or-money roll
        expected_gift = 30 + check.randrange(31)
        self.assertEqual(party.macca, 500 - 20 + expected_gift)
        self.assertEqual(len(party.demons), 1)
        self.assertEqual(battle.living_enemies(), [])
        self.assertEqual(battle.state, "recruited")
        self.assertEqual(battle.mood, 0)
        self.assertIn("already travels with you", battle.log[-1])

    def test_talk_duplicate_only_enemy_ends_battle(self):
        # Duplicate reached via two friendly chats (mood 1 + 1):
        # heal gift (seed 1) still applies and the battle ends.
        party = Party()
        party.recruit(Demon("Pixie"))
        party.hp = 20
        battle = Battle(party, [Demon("Pixie")], rng=random.Random(1))
        battle.talk("friendly")
        self.assertEqual(battle.state, "menu")   # mood 1/2, still talking
        battle.talk("friendly")
        self.assertEqual(battle.state, "recruited")
        self.assertEqual(len(party.demons), 1)
        self.assertEqual(party.hp, 50)
        self.assertEqual(battle.mood, 0)

    def test_fusion_cannot_duplicate_existing_species(self):
        # Pixie + Jack Frost would make Pyro Jack, but one is
        # already in the party: blocked, both ingredients stay.
        party = Party()
        party.recruit(Demon("Pixie"))
        party.recruit(Demon("Jack Frost"))
        party.recruit(Demon("Pyro Jack"))
        result = party.fuse("Pixie", "Jack Frost")
        self.assertIsNone(result)
        self.assertEqual([d.name for d in party.demons],
                         ["Pixie", "Jack Frost", "Pyro Jack"])

    def test_fusion_ui_blocks_duplicate_with_message(self):
        # The fusion screen says why and closes like other fusion
        # failures, keeping both ingredients.
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)   # leave title
        game.party.recruit(Demon("Pixie"))
        game.party.recruit(Demon("Jack Frost"))
        game.party.recruit(Demon("Pyro Jack"))
        game.handle_key(pygame.K_f)
        self.assertEqual(game.state, "fusion")
        game.handle_key(pygame.K_RETURN)   # select Pixie
        game.handle_key(pygame.K_DOWN)     # to Jack Frost
        game.handle_key(pygame.K_RETURN)   # select Jack Frost -> blocked
        self.assertIn("You already have a Pyro Jack.", game.log_lines)
        self.assertEqual(game.state, "explore")
        self.assertEqual([d.name for d in game.party.demons],
                         ["Pixie", "Jack Frost", "Pyro Jack"])

    def _battle_with_allies(self):
        party = Party()
        party.attack = 30
        pixie = Demon("Pixie")
        jack = Demon("Jack Frost")
        party.recruit(pixie)
        party.recruit(jack)
        battle = Battle(party, [Demon("Slime"), Demon("Pixie")], rng=random.Random(2))
        return party, pixie, jack, battle

    def test_demon_ally_controlled(self):
        # Demons no longer auto-attack: after the Hero acts, it is
        # Pixie's turn (not an auto-attack), then Jack Frost's, then
        # the enemy turn, then back to the Hero.
        party, pixie, jack, battle = self._battle_with_allies()
        slime = battle.enemies[0]
        battle.hero_attack(0)
        self.assertEqual(battle.state, "menu")
        self.assertEqual(battle.current_actor_name(), "Pixie")
        # Only the Hero has hit the Slime so far:
        # 38 - int((30 - 1.5) * 0.5) = 24 (Slime resists phys).
        self.assertEqual(slime.hp, 24)
        self.assertTrue(battle.demon_attack(pixie, 0))
        self.assertEqual(battle.current_actor_name(), "Jack Frost")
        self.assertLess(slime.hp, 24)
        self.assertTrue(battle.demon_skill(jack, "Bufu", 0))
        # Jack Frost acted last, so the enemy turn ran and it is the
        # Hero's turn again; all three actors damaged the enemies.
        self.assertEqual(battle.state, "menu")
        self.assertEqual(battle.current_actor_name(), "Hero")
        self.assertLess(sum(e.hp for e in battle.enemies), 38 + 28)

    def test_demon_skill_uses_demon_mp(self):
        party, pixie, jack, battle = self._battle_with_allies()
        hero_mp = party.mp
        battle.hero_attack(0)
        self.assertTrue(battle.demon_attack(pixie, 0))
        self.assertTrue(battle.demon_skill(jack, "Bufu", 0))
        self.assertEqual(jack.mp, 18)  # 22 - 4 for Bufu
        self.assertEqual(party.mp, hero_mp)

    def test_demon_defend(self):
        party, pixie, jack, battle = self._battle_with_allies()
        battle.hero_attack(0)
        self.assertTrue(battle.demon_defend(pixie))
        # Pixie guarded and the turn advanced to Jack Frost (the
        # enemy turn hasn't run yet, so the guard is still up).
        self.assertTrue(pixie.guarding)
        self.assertEqual(battle.current_actor_name(), "Jack Frost")
        # Jack Frost acts, the enemy turn runs, and the guard clears.
        self.assertTrue(battle.demon_attack(jack, 0))
        self.assertEqual(battle.current_actor_name(), "Hero")
        self.assertFalse(pixie.guarding)

    def test_target_selection(self):
        party = Party()
        battle = Battle(party, [Demon("Slime"), Demon("Pixie")], rng=random.Random(2))
        slime, pixie_enemy = battle.enemies
        self.assertEqual(battle.cycle_target(1), 1)
        battle.hero_attack()  # no arg: uses the shared target_idx
        self.assertEqual(slime.hp, slime.max_hp)
        self.assertLess(pixie_enemy.hp, pixie_enemy.max_hp)
        # Out-of-turn demon actions do nothing and don't crash.
        ally = Demon("Pixie")
        party.recruit(ally)
        self.assertFalse(battle.demon_attack(ally, 0))
        self.assertFalse(battle.demon_defend(ally))

    def test_dia_heals_chosen_ally(self):
        party = Party()
        pixie = Demon("Pixie")
        party.recruit(pixie)
        battle = Battle(party, [Demon("Slime")], rng=random.Random(2))
        party.hp = 20            # Hero hurt
        pixie.hp = 5             # Pixie hurt worse
        hero_mp_before = party.mp
        battle.hero_skill("Dia", ally_idx=1)  # heal Pixie, not the Hero
        self.assertEqual(party.hp, 20)
        self.assertEqual(pixie.hp, min(pixie.max_hp, 5 + 25))
        self.assertEqual(party.mp, hero_mp_before - 5)
        # Next actor is Pixie: the Hero's turn ended.
        self.assertEqual(battle.current_actor_name(), "Pixie")

    def test_dia_default_heals_hero(self):
        party = Party()
        party.recruit(Demon("Pixie"))  # so the enemy turn hasn't run
        # yet when the Hero finishes, and the heal is exact
        battle = Battle(party, [Demon("Slime")], rng=random.Random(2))
        party.hp = 20
        battle.hero_skill("Dia")  # no ally_idx: Hero, as before
        self.assertEqual(party.hp, 45)

    def test_demon_dia_heals_chosen_ally(self):
        party = Party()
        pixie = Demon("Pixie")
        party.recruit(pixie)
        party.recruit(Demon("Jack Frost"))  # a second demon, so the
        # enemy turn hasn't run yet when Pixie finishes healing
        battle = Battle(party, [Demon("Slime")], rng=random.Random(2))
        battle.hero_attack(0)  # Hero acts first, so it is Pixie's turn
        self.assertEqual(battle.current_actor_name(), "Pixie")
        party.hp = 15
        pixie.hp = 5
        pixie_mp_before = pixie.mp
        self.assertTrue(battle.demon_skill(pixie, "Dia", ally_idx=0))  # heal Hero
        self.assertEqual(party.hp, 40)
        self.assertEqual(pixie.hp, 5)
        self.assertEqual(pixie.mp, pixie_mp_before - 5)
        self.assertEqual(battle.current_actor_name(), "Jack Frost")

    def test_enemies_attack_once_per_round(self):
        # Regression test: the enemy turn runs exactly once per round,
        # after the LAST party member acts — never after each member.
        # Two Minotaurs (180 HP each) survive the whole test, so the
        # enemy turn is always two hits; the Hero has boosted HP so
        # nobody dies mid-test and the counts stay exact.
        party = Party()
        pixie = Demon("Pixie")
        jf = Demon("Jack Frost")
        party.recruit(pixie)
        party.recruit(jf)
        party.max_hp = 500
        party.hp = 500
        enemies = [Demon("Minotaur"), Demon("Minotaur")]
        # No MP: this test is about turn order, and a Minotaur with
        # MP now casts Agi at Pixie/Jack Frost (both weak to fire),
        # killing them in round 1 and changing the actor sequence.
        for e in enemies:
            e.mp = 0
        battle = Battle(party, enemies, rng=random.Random(2))

        def enemy_hits():
            # Only lines where an ENEMY hits a party member.
            # (Demon skill lines read "Pixie's Zio hits Slime..." and
            # must not be counted.)
            return sum(1 for line in battle.log
                       if " hits Hero for " in line
                       or " hits Pixie for " in line
                       or " hits Jack Frost for " in line)

        self.assertEqual(enemy_hits(), 0)
        battle.hero_attack(0)
        self.assertEqual(battle.current_actor_name(), "Pixie")
        self.assertEqual(enemy_hits(), 0)
        battle.demon_attack(pixie, 0)
        self.assertEqual(battle.current_actor_name(), "Jack Frost")
        self.assertEqual(enemy_hits(), 0)
        battle.demon_attack(jf, 0)
        self.assertEqual(battle.current_actor_name(), "Hero")
        self.assertEqual(enemy_hits(), 2)  # one hit per living enemy
        # Round 2, skills and DEFEND included: same pattern.
        battle.hero_skill("Agi", 0)
        self.assertEqual(enemy_hits(), 2)
        battle.demon_skill(pixie, "Zio", 0)
        self.assertEqual(enemy_hits(), 2)
        battle.demon_defend(jf)
        self.assertEqual(battle.current_actor_name(), "Hero")
        self.assertEqual(enemy_hits(), 4)  # exactly one more enemy turn

    def test_enemy_casts_at_weak_target(self):
        # Enemies cast damaging skills at demons weak to them:
        # Jack Frost (Bufu/ice) must cast Bufu at a Pyro Jack ally
        # (weak to ice), spending its own MP, with a weak hit event.
        party = Party()
        pyro = Demon("Pyro Jack")  # weak ice, 70 HP: survives the hit
        party.recruit(pyro)
        battle = Battle(party, [Demon("Jack Frost")], rng=random.Random(2))
        jack = battle.enemies[0]
        battle.hero_attack(0)          # Hero acts (Jack Frost 33/42 HP)
        battle.demon_attack(pyro, 0)   # Pyro Jack acts -> enemy turn
        self.assertEqual(battle.current_actor_name(), "Hero")
        self.assertEqual(jack.mp, 22 - 4)  # Bufu costs 4 MP
        self.assertLess(pyro.hp, pyro.max_hp)
        self.assertTrue(any("Jack Frost's Bufu hits Pyro Jack" in line
                            and "WEAK!" in line for line in battle.log))
        hits = [e for e in battle.drain_events() if e["kind"] == "hit"
                and e["attacker"] == "Jack Frost"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["element"], "ice")
        self.assertTrue(hits[0]["weak"])
        self.assertEqual(hits[0]["target"], "Pyro Jack")
        self.assertEqual(hits[0]["slot"], 1)

    def test_enemy_without_mp_attacks_physically(self):
        # An enemy that cannot afford any skill (0 MP, or a custom
        # demon whose only skill is the plain Attack) stays physical,
        # even with a weakness on offer (Pixie is weak to fire).
        party = Party()
        party.max_hp = 9999
        party.hp = 9999
        party.attack = 1  # 1 damage per hit: enemies survive the test
        party.recruit(Demon("Pixie"))
        minotaur = Demon("Minotaur")
        minotaur.mp = 0
        battle = Battle(party, [minotaur], rng=random.Random(2), is_boss=True)
        for _ in range(4):
            battle.hero_attack(0)
            battle.demon_defend(party.demons[0])
            for e in battle.drain_events():
                if e["kind"] == "hit" and e["attacker"] == "Minotaur":
                    self.assertEqual(e["element"], "phys")
        self.assertFalse(any("Agi" in line for line in battle.log))
        # Custom demon with only ["Attack"] but plenty of MP.
        imp_data = {"Imp": {"level": 1, "hp": 500, "mp": 99, "attack": 10,
                            "defense": 5, "exp": 1, "macca": 1,
                            "skills": ["Attack"], "weak": [], "resist": [],
                            "sprite": "imp.png", "color": [1, 2, 3],
                            "talk": "..."}}
        party2 = Party()
        party2.max_hp = 9999
        party2.hp = 9999
        party2.attack = 1
        battle2 = Battle(party2, [Demon("Imp", data=imp_data)],
                         rng=random.Random(2))
        for _ in range(3):
            battle2.hero_attack(0)
            for e in battle2.drain_events():
                if e["kind"] == "hit" and e["attacker"] == "Imp":
                    self.assertEqual(e["element"], "phys")

    def test_physical_damage_uses_phys_affinity(self):
        # Physical attacks honour phys weak/resist like skills do:
        # Slime resists phys, so Hero FIGHT (attack 12 vs defense 3)
        # deals int((12 - 1.5) * 0.5) = 5, not 10.
        party = Party()
        slime = Demon("Slime")  # 38 HP, defense 3, resist phys
        battle = Battle(party, [slime], rng=random.Random(2))
        battle.hero_attack(0)
        self.assertEqual(slime.hp, 38 - 5)
        self.assertTrue(any("Resisted." in line for line in battle.log))
        hits = [e for e in battle.drain_events()
                if e["kind"] == "hit" and e["attacker"] == "Hero"]
        self.assertEqual(len(hits), 1)
        self.assertTrue(hits[0]["resisted"])
        self.assertFalse(hits[0]["weak"])

    def test_enemy_physical_uses_demon_defense(self):
        # Enemy physical hits land on each demon's own Defense (not
        # the Hero's): Minotaur (attack 22) deals int(19.8 - 4*0.4)
        # = 18 to Pixie (defense 4) and int(19.8 - 9*0.4) = 16 to
        # High Pixie (defense 9). The old formula used the Hero's
        # defense 6 for both (17 each).
        party = Party()
        pixie = Demon("Pixie")
        high = Demon("High Pixie")
        for d in (pixie, high):
            d.max_hp = d.hp = 10000  # survive the whole sampling loop
        party.recruit(pixie)
        party.recruit(high)
        minotaur = Demon("Minotaur")
        battle = Battle(party, [minotaur], rng=random.Random(2), is_boss=True)
        seen = {}
        for _ in range(60):
            battle._enemy_physical(minotaur)
            for e in battle.drain_events():
                if e["kind"] == "hit" and e["target"] in ("Pixie", "High Pixie"):
                    seen.setdefault(e["target"], set()).add(e["damage"])
        self.assertEqual(seen.get("Pixie"), {18})
        self.assertEqual(seen.get("High Pixie"), {16})

    def test_enemy_healer_casts_dia_and_media(self):
        # A hurt Angel heals itself with Dia (one enemy hurt)...
        party = Party()
        party.max_hp = 9999
        party.hp = 9999
        party.attack = 1
        angel = Demon("Angel")
        angel.hp = 15  # 30% of 50: below the 40% heal threshold
        battle = Battle(party, [angel], rng=random.Random(2))
        battle.hero_attack(0)  # 1 damage, then the enemy turn
        self.assertGreater(angel.hp, 15)
        self.assertEqual(angel.mp, 30 - 5)  # Dia costs 5 MP
        self.assertTrue(any("Angel casts Dia" in line for line in battle.log))
        heals = [e for e in battle.drain_events() if e["kind"] == "heal"]
        self.assertEqual(len(heals), 1)
        self.assertEqual(heals[0]["target"], "Angel")
        self.assertGreater(heals[0]["amount"], 0)
        # ...and with two hurt enemies it casts Media instead.
        party2 = Party()
        party2.max_hp = 9999
        party2.hp = 9999
        party2.attack = 1
        a1, a2 = Demon("Angel"), Demon("Angel")
        a1.hp = a2.hp = 15
        battle2 = Battle(party2, [a1, a2], rng=random.Random(2))
        battle2.hero_attack(0)
        self.assertTrue(any("casts Media" in line for line in battle2.log))
        self.assertEqual(a1.mp, 30 - 8)  # Media costs 8 MP
        self.assertGreater(a1.hp, 15)
        self.assertGreater(a2.hp, 15)
        heals2 = [e for e in battle2.drain_events() if e["kind"] == "heal"]
        self.assertEqual(len(heals2), 2)  # one per healed enemy

    def test_boss_mixes_agi_and_physical(self):
        # Over 20 rounds the Minotaur must both cast Agi (spending
        # MP) and attack physically — it has MP for only 5 casts,
        # so the mix is guaranteed once casting happens at all.
        party = Party()
        party.max_hp = 9999
        party.hp = 9999
        party.attack = 1
        minotaur = Demon("Minotaur")
        battle = Battle(party, [minotaur], rng=random.Random(2), is_boss=True)
        elements = []
        for _ in range(20):
            battle.hero_attack(0)
            elements += [e["element"] for e in battle.drain_events()
                         if e["kind"] == "hit" and e["attacker"] == "Minotaur"]
        self.assertIn("fire", elements)   # at least one Agi cast
        self.assertIn("phys", elements)   # and physical attacks too
        casts = elements.count("fire")
        self.assertEqual(minotaur.mp, 20 - 4 * casts)

    def test_guarding_halves_enemy_skill(self):
        # DEFEND halves enemy skill damage too: a guarding Pixie
        # (weak to fire) takes half of the Minotaur's Agi and lives.
        from src.battle import skill_damage
        party = Party()
        pixie = Demon("Pixie")
        party.recruit(pixie)
        full, mult = skill_damage(22, "Agi", pixie)
        self.assertEqual(mult, 2.0)
        battle = Battle(party, [Demon("Minotaur")], rng=random.Random(2))
        battle.hero_attack(0)
        self.assertTrue(battle.demon_defend(pixie))
        # Enemy turn ran (Pixie was the last actor): Agi, guarded.
        self.assertTrue(pixie.is_alive())
        self.assertEqual(pixie.hp, pixie.max_hp - max(1, full // 2))
        self.assertTrue(any("(guarded)" in line and "Agi" in line
                            for line in battle.log))
        hits = [e for e in battle.drain_events() if e["kind"] == "hit"
                and e["attacker"] == "Minotaur"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["damage"], max(1, full // 2))
        self.assertTrue(hits[0]["weak"])

    def test_enemy_cast_fx_burst(self):
        # An enemy cast bursts with its element's colour over the
        # ally's party-grid square.
        game = Game(rng=random.Random(2))
        game.handle_key(pygame.K_RETURN)
        pixie = Demon("Pixie")  # weak to fire: the Minotaur casts Agi
        game.party.recruit(pixie)
        game.party.max_hp = 9999
        game.party.hp = 9999
        game.start_battle([Demon("Minotaur")])
        game.update(1.0)  # run out the encounter intro
        surf = pygame.Surface((960, 540))
        game.handle_key(pygame.K_RETURN)  # Hero FIGHT -> Pixie's turn
        game.handle_key(pygame.K_RETURN)  # Pixie FIGHT -> enemy turn
        game.render(surf)  # drains events into fx
        bursts = [f for f in game.fx if f["kind"] == "burst"]
        self.assertTrue(any(b["element"] == "fire"
                            and b.get("layer") == "grid" for b in bursts),
                        f"no grid fire burst in {game.fx}")

    def test_battle_events(self):
        party = Party()
        pixie = Demon("Pixie")
        jf = Demon("Jack Frost")
        party.recruit(pixie)
        party.recruit(jf)
        battle = Battle(party, [Demon("Slime"), Demon("Slime")], rng=random.Random(2))
        battle.hero_attack(0)
        events = battle.drain_events()
        self.assertEqual(len(events), 1)
        hit = events[0]
        self.assertEqual(hit["kind"], "hit")
        self.assertEqual(hit["attacker"], "Hero")
        self.assertEqual(hit["target"], "Slime")
        self.assertGreater(hit["damage"], 0)
        self.assertEqual(hit["element"], "phys")
        # Zio from Pixie: elemental hit event.
        battle.demon_skill(pixie, "Zio", 0)
        events = battle.drain_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["element"], "elec")
        self.assertEqual(events[0]["attacker"], "Pixie")
        # Jack Frost defends, then the enemy turn: one defend event
        # plus one hit event per living enemy.
        battle.demon_defend(jf)
        events = battle.drain_events()
        self.assertEqual(events[0]["kind"], "defend")
        self.assertEqual(events[0]["actor"], "Jack Frost")
        self.assertEqual(sum(1 for e in events if e["kind"] == "hit"), 2)
        # Dia: a heal event naming the chosen target.
        party.hp = 20
        pixie.hp = 5
        battle2 = Battle(party, [Demon("Slime")], rng=random.Random(2))
        battle2.hero_skill("Dia", ally_idx=1)
        events = battle2.drain_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["kind"], "heal")
        self.assertEqual(events[0]["target"], "Pixie")
        self.assertGreater(events[0]["amount"], 0)
        # drain_events clears the list.
        self.assertEqual(battle2.drain_events(), [])

    def test_attack_fx_spawn_and_expire(self):
        game = Game(rng=random.Random(2))
        game.handle_key(pygame.K_RETURN)
        game.party.recruit(Demon("Pixie"))
        game.start_battle([Demon("Slime"), Demon("Slime")])
        game.update(1.0)  # run out the encounter intro
        surf = pygame.Surface((960, 540))
        game.handle_key(pygame.K_RETURN)  # Hero FIGHT
        game.render(surf)  # drains events into fx
        self.assertGreater(len(game.fx), 0)
        self.assertTrue(any(f["kind"] == "slash" for f in game.fx))
        self.assertTrue(any(f["kind"] == "number" for f in game.fx))
        game.update(0.15)  # mid-animation frame
        game.render(surf)  # rendering with active fx must not crash
        game.update(1.0)
        self.assertEqual(game.fx, [])

    def test_skill_fx_element(self):
        game = Game(rng=random.Random(2))
        game.handle_key(pygame.K_RETURN)
        pixie = Demon("Pixie")
        game.party.recruit(pixie)
        game.start_battle([Demon("Slime")])
        game.update(1.0)  # run out the encounter intro
        surf = pygame.Surface((960, 540))
        game.handle_key(pygame.K_RETURN)  # Hero FIGHT -> Pixie's turn
        game.handle_key(pygame.K_RIGHT)   # SKILL
        game.handle_key(pygame.K_RETURN)  # open skill submenu
        game.handle_key(pygame.K_DOWN)    # Dia -> Zio
        game.handle_key(pygame.K_RETURN)  # cast Zio
        game.render(surf)
        bursts = [f for f in game.fx if f["kind"] == "burst"]
        self.assertEqual(len(bursts), 1)
        self.assertEqual(bursts[0]["element"], "elec")

    def test_dia_target_picker_ui(self):
        # Hero -> SKILL -> Dia opens the "heal whom?" picker; picking
        # Pixie heals her and advances to her turn.
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        pixie = Demon("Pixie")
        game.party.recruit(pixie)
        game.party.hp = 20
        pixie.hp = 5
        game.start_battle([Demon("Slime"), Demon("Slime")])
        game.update(1.0)  # run out the encounter intro
        self.assertEqual(game.battle.current_actor_name(), "Hero")
        game.handle_key(pygame.K_RIGHT)  # FIGHT -> SKILL
        game.handle_key(pygame.K_RETURN)  # open skill submenu
        self.assertEqual(game.submenu, "skill")
        # Hero skills are ["Agi", "Dia"]: move to Dia and pick it.
        game.handle_key(pygame.K_DOWN)
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.submenu, "heal")
        self.assertEqual(game.pending_skill, "Dia")
        game.handle_key(pygame.K_DOWN)  # Hero -> Pixie
        game.handle_key(pygame.K_RETURN)
        self.assertIsNone(game.submenu)
        self.assertEqual(pixie.hp, min(pixie.max_hp, 5 + 25))
        self.assertEqual(game.party.hp, 20)
        self.assertEqual(game.battle.current_actor_name(), "Pixie")
        surf = pygame.Surface((960, 540))
        game.render(surf)  # demon turn renders fine after the heal

    def test_dia_picker_escape_goes_back_to_skills(self):
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.start_battle([Demon("Slime")])
        game.update(1.0)  # run out the encounter intro
        game.handle_key(pygame.K_RIGHT)
        game.handle_key(pygame.K_RETURN)
        game.handle_key(pygame.K_DOWN)  # Dia
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.submenu, "heal")
        game.handle_key(pygame.K_ESCAPE)
        self.assertEqual(game.submenu, "skill")
        self.assertIsNone(game.pending_skill)
        # The Hero still has their turn and can pick something else.
        self.assertEqual(game.battle.current_actor_name(), "Hero")

    def test_item_heals_chosen_demon(self):
        party = Party()
        pixie = Demon("Pixie")
        party.recruit(pixie)
        battle = Battle(party, [Demon("Slime")], rng=random.Random(2))
        party.hp = 20            # Hero hurt
        pixie.hp = 5             # Pixie hurt worse
        meds_before = party.items["Medicine"]
        battle.hero_item("Medicine", ally_idx=1)  # heal Pixie, not the Hero
        self.assertEqual(party.hp, 20)
        self.assertEqual(pixie.hp, min(pixie.max_hp, 5 + 40))
        self.assertEqual(party.items["Medicine"], meds_before - 1)
        # Next actor is Pixie: the Hero's turn ended.
        self.assertEqual(battle.current_actor_name(), "Pixie")
        self.assertIn("Used Medicine on Pixie.", battle.log)

    def test_item_default_heals_hero(self):
        party = Party()
        party.recruit(Demon("Pixie"))  # so the enemy turn hasn't run yet
        battle = Battle(party, [Demon("Slime")], rng=random.Random(2))
        party.hp = 10
        battle.hero_item("Medicine")  # no ally_idx: Hero, as before
        self.assertEqual(party.hp, 50)
        self.assertIn("Used Medicine on Hero.", battle.log)

    def test_chakra_drop_restores_demon_mp(self):
        party = Party()
        pixie = Demon("Pixie")
        party.recruit(pixie)
        party.items["Chakra Drop"] = 2
        battle = Battle(party, [Demon("Slime")], rng=random.Random(2))
        pixie.mp = 3
        battle.hero_item("Chakra Drop", ally_idx=1)
        self.assertEqual(pixie.mp, min(pixie.max_mp, 3 + 20))
        # Second use is capped at max MP (Pixie defends to get the
        # turn back to the Hero).
        battle.demon_defend(pixie)
        pixie.mp = pixie.max_mp - 5
        battle.hero_item("Chakra Drop", ally_idx=1)
        self.assertEqual(pixie.mp, pixie.max_mp)

    def test_item_heals_only_chosen_same_name_demon(self):
        # Two demons with the same name: the item must heal only the
        # chosen one (use_item used to heal every same-name demon).
        party = Party()
        first = Demon("Pixie")
        second = Demon("Pixie")
        party.recruit(first)
        party.recruit(second)
        battle = Battle(party, [Demon("Slime")], rng=random.Random(2))
        first.hp = 5
        second.hp = 5
        battle.hero_item("Medicine", ally_idx=2)  # the second Pixie
        self.assertEqual(first.hp, 5)
        self.assertEqual(second.hp, min(second.max_hp, 5 + 40))

    def test_every_item_obtainable(self):
        # Every ITEMS entry must be findable: a starting item or in
        # some floor's chest. (Chakra Drop used to be defined but
        # unobtainable; it is now Floor 2's (11, 2) chest.)
        obtainable = set(Party().items)
        for floor_chests in BUILTIN_CHESTS:
            obtainable.update(c["item"] for c in floor_chests)
        for name in ITEMS:
            self.assertIn(name, obtainable, name)
        self.assertEqual(BUILTIN_CHESTS[1][0]["item"], "Chakra Drop")

    def test_item_target_picker_ui(self):
        # Hero -> ITEM -> Medicine opens the "use on whom?" picker;
        # picking Pixie heals her and advances to her turn.
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        pixie = Demon("Pixie")
        game.party.recruit(pixie)
        game.party.hp = 20
        pixie.hp = 5
        game.start_battle([Demon("Slime"), Demon("Slime")])
        game.update(1.0)  # run out the encounter intro
        self.assertEqual(game.battle.current_actor_name(), "Hero")
        # BATTLE_MENU = [FIGHT, SKILL, TALK, ITEM, FLEE]: 3 Rights to ITEM.
        for _ in range(3):
            game.handle_key(pygame.K_RIGHT)
        game.handle_key(pygame.K_RETURN)  # open item submenu
        self.assertEqual(game.submenu, "item")
        game.handle_key(pygame.K_RETURN)  # Medicine (first item)
        self.assertEqual(game.submenu, "use_on")
        self.assertEqual(game.pending_item, "Medicine")
        surf = pygame.Surface((960, 540))
        game.render(surf)  # picker renders
        game.handle_key(pygame.K_DOWN)  # Hero -> Pixie
        game.handle_key(pygame.K_RETURN)
        self.assertIsNone(game.submenu)
        self.assertIsNone(game.pending_item)
        self.assertEqual(pixie.hp, min(pixie.max_hp, 5 + 40))
        self.assertEqual(game.party.hp, 20)
        self.assertEqual(game.battle.current_actor_name(), "Pixie")
        game.render(surf)  # demon turn renders fine after the heal

    def test_item_picker_escape_goes_back_to_items(self):
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.party.recruit(Demon("Pixie"))
        game.start_battle([Demon("Slime")])
        game.update(1.0)  # run out the encounter intro
        for _ in range(3):
            game.handle_key(pygame.K_RIGHT)
        game.handle_key(pygame.K_RETURN)
        game.handle_key(pygame.K_RETURN)  # Medicine -> picker
        self.assertEqual(game.submenu, "use_on")
        game.handle_key(pygame.K_ESCAPE)
        self.assertEqual(game.submenu, "item")
        self.assertIsNone(game.pending_item)
        # The Hero still has their turn and the item was not spent.
        self.assertEqual(game.battle.current_actor_name(), "Hero")
        self.assertEqual(game.party.items["Medicine"], 2)

    def test_item_without_demons_applies_to_hero(self):
        # No recruited demons: ITEM applies to the Hero directly,
        # no picker.
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.party.hp = 10
        game.start_battle([Demon("Slime")])
        game.update(1.0)  # run out the encounter intro
        for _ in range(3):
            game.handle_key(pygame.K_RIGHT)
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.submenu, "item")
        game.handle_key(pygame.K_RETURN)  # Medicine, straight onto the Hero
        self.assertIsNone(game.submenu)
        # Hero healed 10 -> 50; the enemy turn then ran (no demons),
        # so allow for the Slime's hit.
        self.assertGreater(game.party.hp, 10)
        self.assertLessEqual(game.party.hp, 50)

    def test_item_picker_shows_mp_for_chakra_drop(self):
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        pixie = Demon("Pixie")
        game.party.recruit(pixie)
        pixie.mp = 3
        game.start_battle([Demon("Slime")])
        game.pending_item = "Chakra Drop"
        self.assertEqual(game._item_picker_stat(), "mp")
        rows = game._ally_target_options(game._item_picker_stat())
        self.assertIn("MP", rows[1])
        self.assertIn("3/", rows[1])
        game.pending_item = "Medicine"
        self.assertEqual(game._item_picker_stat(), "hp")
        self.assertIn("HP", game._ally_target_options()[1])

    def test_item_picker_works_in_boss_fight(self):
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        pixie = Demon("Pixie")
        game.party.recruit(pixie)
        pixie.hp = 5
        game.start_boss_battle()
        game.update(1.0)  # run out the encounter intro
        # Boss menu is [FIGHT, SKILL, ITEM]: 2 Rights to ITEM.
        game.handle_key(pygame.K_RIGHT)
        game.handle_key(pygame.K_RIGHT)
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.submenu, "item")
        game.handle_key(pygame.K_RETURN)  # Medicine -> picker
        self.assertEqual(game.submenu, "use_on")
        game.handle_key(pygame.K_DOWN)  # Hero -> Pixie
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(pixie.hp, min(pixie.max_hp, 5 + 40))
        self.assertEqual(game.battle.current_actor_name(), "Pixie")

    def test_party_slots(self):
        from src.ui import party_slots
        party = Party()
        slots = party_slots(party)
        self.assertEqual(len(slots), 6)
        self.assertEqual(slots[0]["name"], "Hero")
        self.assertTrue(all(s is None for s in slots[1:]))
        party.recruit(Demon("Pixie"))
        party.recruit(Demon("Jack Frost"))
        slots = party_slots(party)
        self.assertEqual([s["name"] if s else None for s in slots],
                         ["Hero", "Pixie", "Jack Frost", None, None, None])
        party.recruit(Demon("Zombie"))
        party.recruit(Demon("Angel"))
        slots = party_slots(party)
        self.assertEqual(len([s for s in slots if s]), 5)
        self.assertIsNone(slots[5])

    def test_party_grid_renders(self):
        from src.ui import draw_party_grid
        surf = pygame.Surface((960, 540))
        party = Party()
        draw_party_grid(surf, party, 8, 422, 944, slot_h=55)
        party.recruit(Demon("Pixie"))
        party.recruit(Demon("Jack Frost"))
        party.recruit(Demon("Zombie"))
        party.recruit(Demon("Angel"))
        party.demons[0].hp = 0  # a fallen demon: empty HP bar, no crash
        draw_party_grid(surf, party, 8, 422, 944, slot_h=55,
                        highlight_name="Jack Frost")
        # Explore screen renders with the new status area.
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.render(surf)

    def test_battle_ui_renders(self):
        # Horizontal command row: Left/Right moves across it;
        # Up/Down cycles the target.
        game = Game(rng=random.Random(1))
        game.party.recruit(Demon("Pixie"))
        game.state = "explore"
        game.start_battle(enemies=[Demon("Slime"), Demon("Pixie")])
        game.update(1.0)  # run out the encounter intro
        surf = pygame.Surface((960, 540))
        game.render(surf)  # hero turn, party grid + command row
        self.assertEqual(game.battle_menu_idx, 0)
        game.handle_key(pygame.K_RIGHT)
        self.assertEqual(game.battle_menu_idx, 1)
        game.handle_key(pygame.K_LEFT)
        self.assertEqual(game.battle_menu_idx, 0)
        self.assertEqual(game.battle.target_idx, 0)
        game.handle_key(pygame.K_DOWN)
        self.assertEqual(game.battle.target_idx, 1)
        game.handle_key(pygame.K_UP)
        self.assertEqual(game.battle.target_idx, 0)
        # Hero attacks -> Pixie's turn renders with the demon menu.
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.battle.current_actor_name(), "Pixie")
        game.render(surf)
        # Pixie opens the skill submenu, renders, Esc closes it.
        game.handle_key(pygame.K_RIGHT)  # SKILL
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.submenu, "skill")
        game.render(surf)
        game.handle_key(pygame.K_ESCAPE)
        self.assertIsNone(game.submenu)

    def test_ukobach_fusion(self):
        # Ukobach is part of fusion now, both ways: Pixie + Zombie
        # (Floor 1 + Floor 2 recruits) makes Ukobach before Floor 3,
        # and a recruited Ukobach + Pixie makes High Pixie.
        party = Party()
        party.recruit(Demon("Pixie"))
        party.recruit(Demon("Zombie"))
        result = party.fuse("Pixie", "Zombie")
        self.assertIsNotNone(result)
        self.assertEqual(result.name, "Ukobach")
        self.assertEqual(result.skills, ["Agi"])
        self.assertEqual(len(party.demons), 1)
        party.recruit(Demon("Pixie"))
        result = party.fuse("Pixie", "Ukobach")
        self.assertIsNotNone(result)
        self.assertEqual(result.name, "High Pixie")
        self.assertEqual(len(party.demons), 1)

    def test_boss_win_path(self):
        party = Party()
        party.attack = 60
        party.max_hp = 500
        party.hp = 500
        battle = Battle(party, [Demon("Minotaur")], rng=random.Random(4), is_boss=True)
        for _ in range(30):
            if battle.state != "menu":
                break
            battle.hero_attack(0)
        self.assertEqual(battle.state, "win")
        # Game-level: boss win -> win state
        game = Game(rng=random.Random(4))
        game.state = "explore"
        game.start_boss_battle()
        # Boss fight plays the same encounter sting as random battles.
        self.assertIn("encounter", game.audio._sounds)
        game.party.attack = 60
        game.party.max_hp = 500
        game.party.hp = 500
        for _ in range(30):
            if game.battle.state != "menu":
                break
            game.battle.hero_attack(0)
        game._resolve_battle_end()
        self.assertEqual(game.state, "win")

    def test_boss_cannot_be_recruited(self):
        # Regression: talk() had no boss guard, so a single gift
        # (20 Macca) recruited the Minotaur, the battle ended as
        # 'recruited' instead of 'win', and the game could never be
        # won from that path (the boss tile just respawned it).
        # Bosses now refuse negotiation like they refuse fleeing:
        # no Macca spent or gained, no mood change, no enemy turn,
        # still the Hero's turn.
        for choice in ("gift", "friendly", "threaten"):
            party = Party()
            party.macca = 500
            battle = Battle(party, [Demon("Minotaur")],
                            rng=random.Random(1), is_boss=True)
            battle.talk(choice, 0)
            self.assertEqual(battle.state, "menu", choice)
            self.assertEqual(party.macca, 500, choice)
            self.assertEqual(party.demons, [], choice)
            self.assertEqual(battle.mood, 0, choice)
            self.assertEqual(battle.current_actor_name(), "Hero", choice)
            self.assertEqual(len(battle.living_enemies()), 1, choice)
            self.assertIn("will not listen", battle.log[-1], choice)
        # Normal demons are still recruitable.
        party = Party()
        party.macca = 500
        battle = Battle(party, [Demon("Pixie")], rng=random.Random(3))
        battle.talk("gift", 0)
        self.assertEqual(battle.state, "recruited")
        self.assertEqual(party.demons[0].name, "Pixie")

    def test_boss_battle_menu_hides_talk_and_flee(self):
        # The boss refuses TALK and FLEE at the Battle level (see
        # test_boss_cannot_be_recruited), so the Hero's command row
        # hides them in the boss battle instead of offering dead
        # options. Normal battles keep the full row, and a demon's
        # turn is unaffected either way. ANALYZE works in both.
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.start_battle(enemies=[Demon("Pixie")])
        self.assertEqual(game._battle_menu(),
                         ["FIGHT", "SKILL", "TALK", "ITEM", "ANALYZE", "FLEE"])
        game.start_boss_battle()
        self.assertTrue(game.battle.is_boss)
        self.assertEqual(game._battle_menu(),
                         ["FIGHT", "SKILL", "ITEM", "ANALYZE"])
        # The Battle-level guards still refuse if called directly.
        game.battle.hero_flee()
        self.assertEqual(game.battle.state, "menu")
        self.assertIn("cannot flee", game.battle.log[-1])

    def test_enemy_info_reports_live_stats(self):
        # Battle.enemy_info backs the ANALYZE panel: name, level,
        # current/max HP and MP, weakness and resistance lists —
        # with live values after damage and MP spent.
        party = Party()
        enemy = Demon("Pixie")  # weak to fire, resists elec
        battle = Battle(party, [enemy], rng=random.Random(1))
        info = battle.enemy_info()
        self.assertEqual(info["name"], "Pixie")
        self.assertEqual(info["level"], enemy.level)
        self.assertEqual(info["hp"], enemy.max_hp)
        self.assertEqual(info["max_hp"], enemy.max_hp)
        self.assertEqual(info["mp"], enemy.max_mp)
        self.assertEqual(info["max_mp"], enemy.max_mp)
        self.assertEqual(info["weak"], ["fire"])
        self.assertEqual(info["resist"], ["elec"])
        enemy.take_damage(7)
        enemy.mp -= 4
        info = battle.enemy_info()
        self.assertEqual(info["hp"], enemy.max_hp - 7)
        self.assertEqual(info["mp"], enemy.max_mp - 4)
        # Explicit index works too; no living enemy -> None.
        self.assertEqual(battle.enemy_info(0)["name"], "Pixie")
        enemy.take_damage(9999)
        self.assertIsNone(battle.enemy_info())

    def test_analyze_costs_no_turn_or_mp(self):
        # ANALYZE is on the Hero's row, and opening/closing the
        # panel is pure inspection: the Hero keeps the turn, no MP
        # is spent, and no enemy turn happens.
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.start_battle(enemies=[Demon("Pixie"), Demon("Kodama")])
        game.update(1.0)  # run out the encounter intro
        menu = game._battle_menu()
        self.assertIn("ANALYZE", menu)
        hp_before = game.party.hp
        mp_before = game.party.mp
        log_len = len(game.battle.log)
        game.battle_menu_idx = menu.index("ANALYZE")
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.submenu, "analyze")
        self.assertEqual(game.battle.state, "menu")
        self.assertEqual(game.battle.current_actor_name(), "Hero")
        self.assertEqual(game.party.hp, hp_before)
        self.assertEqual(game.party.mp, mp_before)
        self.assertEqual(len(game.battle.log), log_len)
        # Esc closes; the Hero still has their turn.
        game.handle_key(pygame.K_ESCAPE)
        self.assertIsNone(game.submenu)
        self.assertEqual(game.battle.current_actor_name(), "Hero")

    def test_analyze_panel_cycles_targets(self):
        # With the panel open, Up/Down moves the shared target and
        # the readout follows; Enter closes it too.
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.start_battle(enemies=[Demon("Pixie"), Demon("Kodama")])
        game.update(1.0)  # run out the encounter intro
        game.battle_menu_idx = game._battle_menu().index("ANALYZE")
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.submenu, "analyze")
        self.assertEqual(game.battle.enemy_info()["name"], "Pixie")
        game.handle_key(pygame.K_DOWN)
        self.assertEqual(game.battle.enemy_info()["name"], "Kodama")
        game.handle_key(pygame.K_UP)
        self.assertEqual(game.battle.enemy_info()["name"], "Pixie")
        game.handle_key(pygame.K_RETURN)
        self.assertIsNone(game.submenu)
        self.assertEqual(game.battle.current_actor_name(), "Hero")

    def test_analyze_not_on_demon_menu(self):
        # Analysis is Hero-only: a recruited demon's command row
        # stays FIGHT / SKILL / DEFEND.
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.party.recruit(Demon("Pixie"))
        game.start_battle(enemies=[Demon("Minotaur")])
        game.update(1.0)  # run out the encounter intro
        game.handle_key(pygame.K_RETURN)  # Hero FIGHTs -> demon's turn
        self.assertEqual(game.battle.current_actor_name(), "Pixie")
        self.assertEqual(game._battle_menu(), ["FIGHT", "SKILL", "DEFEND"])
        self.assertNotIn("ANALYZE", game._battle_menu())

    def test_analyze_panel_renders(self):
        # A battle frame with the panel open draws without error,
        # including the tall Minotaur sprite in the boss battle
        # (where ANALYZE is also on the Hero's row).
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.start_boss_battle()
        game.update(1.0)  # run out the encounter intro
        self.assertEqual(game._battle_menu(),
                         ["FIGHT", "SKILL", "ITEM", "ANALYZE"])
        game.battle_menu_idx = game._battle_menu().index("ANALYZE")
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.submenu, "analyze")
        surf = pygame.Surface((960, 540))
        game.render(surf)  # must not raise
        # Damage the boss; the live readout must still render.
        game.battle.enemies[0].take_damage(50)
        game.render(surf)

    def test_maps_and_chests(self):
        for i in range(3):
            m = FloorMap.builtin(i)
            self.assertEqual(m.w, 14)
            self.assertTrue(m.is_wall(0, 0))
            self.assertFalse(m.is_wall(*m.start))

    def test_all_floors_fully_reachable(self):
        # Regression: Floor 3's south-east section (including the 'B'
        # boss tile) was sealed behind walls, so the Minotaur could
        # never be reached and the game could not be won. Every
        # walkable tile must be reachable from the start tile.
        for i in range(3):
            m = FloorMap.builtin(i)
            seen = {m.start}
            stack = [m.start]
            while stack:
                x, y = stack.pop()
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nxt = (x + dx, y + dy)
                    if nxt not in seen and m.is_walkable(*nxt):
                        seen.add(nxt)
                        stack.append(nxt)
            walkable = {(x, y) for y in range(m.h) for x in range(m.w)
                        if m.is_walkable(x, y)}
            self.assertEqual(walkable - seen, set(), f"floor {i + 1}")
            if m.stairs:
                self.assertIn(m.stairs, seen, f"floor {i + 1} stairs")
            if m.boss_pos:
                self.assertIn(m.boss_pos, seen, f"floor {i + 1} boss")
            for chest in m.chests:
                self.assertIn((chest["x"], chest["y"]), seen,
                              f"floor {i + 1} chest {chest}")

    def test_chest_coordinates_match_c_tiles(self):
        # Regression: 4 of 7 chest entries pointed one tile away from
        # their 'C' marker (one was inside a wall), so walking to the
        # chest shown on the automap did nothing.
        def check(grid, chests, label):
            c_tiles = {(x, y) for y, row in enumerate(grid)
                       for x, ch in enumerate(row) if ch == "C"}
            chest_tiles = {(c["x"], c["y"]) for c in chests}
            self.assertEqual(chest_tiles, c_tiles, label)
            for x, y in chest_tiles:
                self.assertNotEqual(grid[y][x], "#", label)
        for i in range(3):
            m = FloorMap.builtin(i)
            check(["".join(r) for r in m.grid], m.chests, f"builtin floor {i + 1}")
            with open(os.path.join(ROOT, "assets", "maps", f"floor{i + 1}.json")) as f:
                data = json.load(f)
            check(data["grid"], data["chests"], f"assets floor {i + 1}")
            for x, y in sorted({(c["x"], c["y"]) for c in m.chests}):
                _idx, chest = m.chest_at(x, y)
                self.assertIsNotNone(chest, f"floor {i + 1} C at {(x, y)}")

    def test_single_file_tables_match_src(self):
        # Drift guard: the single-file build embeds copies of the
        # multi-file tables. If they differ, the two versions play
        # differently and a stale copy looks like a bug.
        from src.battle import ENCOUNTER_TABLE
        from src.demon import BUILTIN_DEMONS, FUSION_TABLE, SKILLS
        from src.map import BUILTIN_CHESTS, BUILTIN_MAPS
        path = os.path.join(ROOT, "single-file", "smt-dungeon-crawler.py")
        spec = importlib.util.spec_from_file_location("single_file_crawler", path)
        sf = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sf)
        self.assertEqual(sf.SKILLS, SKILLS)
        self.assertEqual(sf.BUILTIN_DEMONS, BUILTIN_DEMONS)
        self.assertEqual(sf.FUSION_TABLE, FUSION_TABLE)
        self.assertEqual(sf.ENCOUNTER_TABLE, ENCOUNTER_TABLE)
        self.assertEqual(sf.BUILTIN_MAPS, BUILTIN_MAPS)
        self.assertEqual(sf.BUILTIN_CHESTS, BUILTIN_CHESTS)
        with open(os.path.join(ROOT, "assets", "data", "demons.json")) as f:
            self.assertEqual(sf.EMBEDDED_DEMON_JSON, json.load(f))
        for i in range(3):
            with open(os.path.join(ROOT, "assets", "maps", f"floor{i + 1}.json")) as f:
                self.assertEqual(sf.EMBEDDED_MAPS[i], json.load(f), f"embedded floor {i + 1}")

    def test_modular_tables_match_src(self):
        # Drift guard, third copy: the modular split (sibling folder
        # smt-dungeon-crawler-modular/) embeds the same tables. It is
        # checked in a subprocess because its modules use bare names
        # (demons, battle, data, ...) that would pollute sys.modules
        # here. Skipped when the modular folder is not present (e.g.
        # a checkout of this repo alone).
        import subprocess
        modular = os.path.join(os.path.dirname(ROOT), "smt-dungeon-crawler-modular")
        if not os.path.isdir(modular):
            self.skipTest("modular folder not present")
        script = (
            "import json, os, sys\n"
            "os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')\n"
            "os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')\n"
            f"sys.path.insert(0, {ROOT!r})\n"
            "from src.battle import ENCOUNTER_TABLE\n"
            "from src.demon import BUILTIN_DEMONS, FUSION_TABLE, SKILLS\n"
            "from src.map import BUILTIN_CHESTS, BUILTIN_MAPS\n"
            f"sys.path.insert(0, {modular!r})\n"
            "import battle as mb, data as mdata, demons as md, maps as mm\n"
            "assert md.SKILLS == SKILLS, 'SKILLS'\n"
            "assert md.BUILTIN_DEMONS == BUILTIN_DEMONS, 'BUILTIN_DEMONS'\n"
            "assert md.FUSION_TABLE == FUSION_TABLE, 'FUSION_TABLE'\n"
            "assert mb.ENCOUNTER_TABLE == ENCOUNTER_TABLE, 'ENCOUNTER_TABLE'\n"
            "assert mm.BUILTIN_MAPS == BUILTIN_MAPS, 'BUILTIN_MAPS'\n"
            "assert mm.BUILTIN_CHESTS == BUILTIN_CHESTS, 'BUILTIN_CHESTS'\n"
            f"root = {ROOT!r}\n"
            "with open(os.path.join(root, 'assets', 'data', 'demons.json')) as f:\n"
            "    assert mdata.EMBEDDED_DEMON_JSON == json.load(f), 'EMBEDDED_DEMON_JSON'\n"
            "for i in range(3):\n"
            "    with open(os.path.join(root, 'assets', 'maps', f'floor{i + 1}.json')) as f:\n"
            "        assert mdata.EMBEDDED_MAPS[i] == json.load(f), f'floor {i + 1}'\n"
            "print('modular parity OK')\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("modular parity OK", result.stdout)

    def test_automap_does_not_crash(self):
        # Regression: floors 1 and 3 used to be ragged (middle rows
        # 13 wide, not 14), so draw_automap -> tile_at(13, y) raised
        # IndexError the moment M was pressed on floor 1.
        for i in range(3):
            m = FloorMap.builtin(i)
            self.assertEqual([len(r) for r in m.grid], [14] * 14)
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        surf = pygame.Surface((960, 540))
        game.handle_key(pygame.K_m)
        self.assertTrue(game.show_map)
        game.render(surf)  # used to raise IndexError here
        # A ragged custom map must also be safe, not crash.
        ragged = FloorMap(["####", "#.", "##"], floor_index=0)
        self.assertEqual(ragged.w, 4)
        self.assertEqual(ragged.tile_at(3, 1), "#")
        self.assertTrue(ragged.is_wall(3, 1))

    def test_automap_fog_of_war_reveal(self):
        # Fog of war: a tile shows on the automap only once stepped
        # on (or next to a stepped tile). A fresh floor reveals just
        # the start tile and its four neighbours.
        m = FloorMap.builtin(0)
        self.assertFalse(m.is_revealed(*m.start))
        m.mark_visited(*m.start)
        sx, sy = m.start
        self.assertTrue(m.is_revealed(sx, sy))
        for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
            self.assertTrue(m.is_revealed(sx + dx, sy + dy))
        # Two tiles away is still hidden, and so are the stairs.
        self.assertFalse(m.is_revealed(sx + 2, sy))
        self.assertFalse(m.is_revealed(*m.stairs))

    def test_stepping_reveals_tiles(self):
        # Stepping onto a tile reveals it (and its neighbours);
        # bumping into a wall reveals nothing.
        game = Game(rng=random.Random(1))
        game.state = "explore"
        self.assertEqual(game.floor_map.visited, {(1, 1)})  # start tile
        moved = game.player.move_forward(game.floor_map)  # East to (2,1)
        self.assertTrue(moved)
        game._after_step(moved)
        self.assertIn((2, 1), game.floor_map.visited)
        self.assertTrue(game.floor_map.is_revealed(3, 1))   # neighbour
        self.assertFalse(game.floor_map.is_revealed(4, 1))  # two away
        game.state = "explore"  # _after_step may have rolled a battle
        game.battle = None
        before = set(game.floor_map.visited)
        game.player.turn_left()  # face North; (2,0) is a wall
        moved = game.player.move_forward(game.floor_map)
        self.assertFalse(moved)
        game._after_step(moved)
        self.assertEqual(game.floor_map.visited, before)

    def test_automap_renders_with_fog(self):
        # Drawing the automap with only a sliver of the floor visited
        # must not crash on any floor, Floor 3 included.
        from src.player import Player
        from src.ui import draw_automap
        surf = pygame.Surface((960, 540))
        for i in range(3):
            m = FloorMap.builtin(i)
            m.mark_visited(*m.start)
            player = Player()
            player.set_start(m)
            draw_automap(surf, m, player)

    def test_save_load_preserves_visited_tiles(self):
        # Fog-of-war state is saved per floor, like opened chests;
        # an old save without the key still loads (blank map except
        # the tile the player is standing on).
        import src.save as save_mod
        with tempfile.TemporaryDirectory() as tmp:
            old_path = save_mod.SAVE_PATH
            save_mod.SAVE_PATH = os.path.join(tmp, "save.json")
            try:
                game = Game(rng=random.Random(1))
                game.state = "explore"
                game._after_step(game.player.move_forward(game.floor_map))
                game.state = "explore"
                game.battle = None
                game.descend()  # Floor 2 keeps its own visited set
                game._after_step(game.player.move_forward(game.floor_map))
                game.state = "explore"
                game.battle = None
                game.handle_key(pygame.K_F5)

                game2 = Game(rng=random.Random(1))
                game2.state = "explore"
                game2.handle_key(pygame.K_F9)
                self.assertEqual(game2.floor_index, 1)
                self.assertIn((2, 1), game2.floor_map.visited)
                self.assertIn((2, 1), game2._visited_by_floor[0])
                self.assertIn((1, 1), game2._visited_by_floor[0])

                # Old save: strip the visited_tiles key and reload.
                with open(save_mod.SAVE_PATH, encoding="utf-8") as f:
                    data = json.load(f)
                del data["visited_tiles"]
                with open(save_mod.SAVE_PATH, "w", encoding="utf-8") as f:
                    json.dump(data, f)
                game3 = Game(rng=random.Random(1))
                game3.state = "explore"
                game3.handle_key(pygame.K_F9)
                self.assertEqual(game3.floor_map.visited, {game3.player.pos})
            finally:
                save_mod.SAVE_PATH = old_path

    def _no_encounter_rng(self):
        # rng stub whose random() never triggers an encounter, so
        # step-driven floor changes can be tested deterministically.
        class NoEnc:
            def random(self):
                return 0.99

            def choice(self, seq):
                return seq[0]

            def randrange(self, n):
                return 0
        return NoEnc()

    def test_ascend_stairs_round_trip(self):
        # 'S' on floors 2-3 is stairs up: stepping on it returns to
        # the previous floor, arriving on its 'D' tile — and arriving
        # on a stairs tile must not immediately re-fire it. Stepping
        # off and back on triggers normally.
        game = Game(rng=self._no_encounter_rng())
        game.state = "explore"
        game.descend()
        self.assertEqual(game.floor_index, 1)
        self.assertEqual(game.player.pos, game.floor_map.start)
        # Spurious step processing while standing on the arrival
        # tile must not bounce straight back up.
        game._after_step(True)
        self.assertEqual(game.floor_index, 1)
        # Step off 'S' and back on: ascend to Floor 1's 'D' tile.
        game._after_step(game.player.move_forward(game.floor_map))
        game._after_step(game.player.move_back(game.floor_map))
        self.assertEqual(game.floor_index, 0)
        self.assertEqual(game.player.pos, game.floor_map.stairs)
        self.assertEqual(game.state, "explore")
        # Standing on 'D' after ascending: no instant re-descend.
        game._after_step(True)
        self.assertEqual(game.floor_index, 0)
        # Off and back on 'D': descends again, as before.
        game._after_step(game.player.move_forward(game.floor_map))
        game._after_step(game.player.move_back(game.floor_map))
        self.assertEqual(game.floor_index, 1)
        self.assertEqual(game.player.pos, game.floor_map.start)

    def test_floor1_start_tile_does_nothing(self):
        # Floor 1's 'S' is the dungeon entrance, not stairs up.
        game = Game(rng=self._no_encounter_rng())
        game.state = "explore"
        game.player.x, game.player.y = 2, 1
        game.player.sync_view()
        game._after_step(True)
        game._after_step(game.player.move_back(game.floor_map))
        self.assertEqual(game.player.pos, (1, 1))
        self.assertEqual(game.floor_index, 0)
        self.assertEqual(game.state, "explore")

    def test_floor_state_survives_up_and_down(self):
        # Visited tiles and opened chests are per-floor: an up-and-
        # down round trip must not lose either.
        game = Game(rng=self._no_encounter_rng())
        game.state = "explore"
        # Floor 1: walk a tile and open the (8, 2) chest.
        game._after_step(game.player.move_forward(game.floor_map))
        game.player.x, game.player.y = 8, 2
        game.player.sync_view()
        game._after_step(True)
        self.assertIn(0, game.floor_map.opened_chests)
        f1_visited = set(game.floor_map.visited)
        # Down to Floor 2, walk there too, then back up and down.
        game.descend()
        game._after_step(game.player.move_forward(game.floor_map))
        f2_visited = set(game.floor_map.visited)
        game.ascend()
        # Floor 1's visited set is restored (plus the 'D' arrival
        # tile, which ascend marks as stepped on).
        self.assertTrue(f1_visited <= game.floor_map.visited)
        self.assertIn(game.floor_map.stairs, game.floor_map.visited)
        self.assertIn(0, game.floor_map.opened_chests)
        game.descend()
        self.assertEqual(game.floor_map.visited, f2_visited)

    def test_visible_markers_chest_and_occlusion(self):
        # Billboard markers: an unopened chest in plain sight is
        # reported with sane projection; a wall in between occludes
        # it; an opened chest reports nothing.
        from src.raycaster import visible_markers
        game = Game(rng=random.Random(1))
        game.state = "explore"
        surf = pygame.Surface((960, 380))
        # Floor 1 chest at (8, 2); stand at (6, 2) facing east.
        game.player.x, game.player.y, game.player.direction = 6, 2, 1
        game.player.sync_view()
        game.raycaster.render(surf, game.floor_map, game.player)
        markers = visible_markers(game.floor_map, game.player, 960, 380,
                                  game.raycaster.zbuffer)
        chests = [m for m in markers if m["kind"] == "chest"]
        self.assertEqual(len(chests), 1)
        self.assertEqual(chests[0]["tile"], (8, 2))
        self.assertAlmostEqual(chests[0]["dist"], 2.0, places=1)
        self.assertAlmostEqual(chests[0]["cx"], 480, delta=30)
        self.assertGreater(chests[0]["w"], 10)
        # From (4, 2) the wall at x=5 hides the same chest.
        game.player.x = 4
        game.player.sync_view()
        game.raycaster.render(surf, game.floor_map, game.player)
        markers = visible_markers(game.floor_map, game.player, 960, 380,
                                  game.raycaster.zbuffer)
        self.assertFalse([m for m in markers if m["kind"] == "chest"])
        # Opened chest: no marker even in plain sight.
        game.floor_map.opened_chests.add(0)
        game.player.x = 6
        game.player.sync_view()
        game.raycaster.render(surf, game.floor_map, game.player)
        markers = visible_markers(game.floor_map, game.player, 960, 380,
                                  game.raycaster.zbuffer)
        self.assertFalse([m for m in markers if m["kind"] == "chest"])
        # Stairs down marker: stand at (9, 10) facing south to 'D'.
        game.player.x, game.player.y, game.player.direction = 9, 10, 2
        game.player.sync_view()
        game.raycaster.render(surf, game.floor_map, game.player)
        markers = visible_markers(game.floor_map, game.player, 960, 380,
                                  game.raycaster.zbuffer)
        downs = [m for m in markers if m["kind"] == "stairs_down"]
        self.assertEqual(len(downs), 1)
        self.assertEqual(downs[0]["tile"], game.floor_map.stairs)

    def test_markers_render_headless(self):
        # Full frames with markers in view — including mid-turn, so
        # the billboards track the sweeping camera — render cleanly.
        game = Game(rng=random.Random(1))
        game.state = "explore"
        surf = pygame.Surface((960, 540))
        game.player.x, game.player.y, game.player.direction = 6, 2, 1
        game.player.sync_view()
        game.render(surf)
        game.player.turn_right()
        game.update(0.05)  # mid-turn: view_angle between facings
        game.render(surf)
        # Stairs up marker exists on Floor 2 (its 'S'), not Floor 1.
        from src.raycaster import marker_tiles
        kinds_f1 = {k for k, _, _ in marker_tiles(game.floor_map)}
        self.assertNotIn("stairs_up", kinds_f1)
        game.descend()
        kinds_f2 = {k for k, _, _ in marker_tiles(game.floor_map)}
        self.assertIn("stairs_up", kinds_f2)
        game.render(surf)

    def test_turn_transition_is_smooth(self):
        # Turning must not cut instantly: the logical facing changes
        # at once, but view_angle sweeps to it over ~0.22s.
        import math
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.player.direction, 1)
        self.assertAlmostEqual(game.player.view_angle, 0.0)
        game.handle_key(pygame.K_d)  # turn right, East -> South
        self.assertEqual(game.player.direction, 2)
        self.assertTrue(game.player.turning)
        # Right after the keypress the view has barely moved.
        self.assertAlmostEqual(game.player.view_angle, 0.0, places=2)
        game.update(0.11)  # halfway through the sweep
        self.assertGreater(game.player.view_angle, 0.3)
        self.assertLess(game.player.view_angle, math.pi / 2)
        surf = pygame.Surface((960, 540))
        game.render(surf)  # rendering mid-turn must not crash
        game.update(0.11)
        self.assertFalse(game.player.turning)
        self.assertAlmostEqual(game.player.view_angle, math.pi / 2, places=3)

    def test_move_transition_is_smooth(self):
        # Stepping forward: logical tile changes at once, the view
        # slides from the old tile centre to the new one. Tested on
        # the Player directly so a random encounter can't interrupt it.
        from src.player import Player
        floor = FloorMap.builtin(0)
        player = Player()
        player.set_start(floor)
        start = player.pos
        old_view = (player.view_x, player.view_y)
        self.assertTrue(player.move_forward(floor))
        self.assertNotEqual(player.pos, start)
        self.assertTrue(player.moving)
        self.assertAlmostEqual(player.view_x, old_view[0], places=2)
        player.update(0.09)
        self.assertGreater(player.view_x, old_view[0])
        player.update(0.09)
        self.assertFalse(player.moving)
        self.assertAlmostEqual(player.view_x, player.x + 0.5, places=3)
        self.assertAlmostEqual(player.view_y, player.y + 0.5, places=3)

    def test_double_turn_sweeps_smoothly(self):
        # Two quick turns sweep a smooth 180 degrees, no snap and
        # no dropped input: East -> South -> West.
        import math
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.handle_key(pygame.K_d)
        game.update(0.05)
        game.handle_key(pygame.K_d)
        self.assertEqual(game.player.direction, 3)
        game.update(0.30)
        self.assertFalse(game.player.turning)
        self.assertAlmostEqual(abs(game.player.view_angle), math.pi, places=3)

    def test_encounter_table(self):
        enemies = roll_encounter(0, rng=random.Random(5))
        self.assertTrue(1 <= len(enemies) <= 2)

    def test_ukobach_encounterable(self):
        # Ukobach is a real demon now, not just a demons.json example:
        # correct stats, and it can actually roll on Floor 3.
        ukobach = Demon("Ukobach")
        self.assertEqual(ukobach.level, 5)
        self.assertEqual(ukobach.skills, ["Agi"])
        self.assertEqual(ukobach.talk, "Hee! Ukobach keeps the fire burning!")
        seen = set()
        for seed in range(50):
            for enemy in roll_encounter(2, rng=random.Random(seed)):
                seen.add(enemy.name)
        self.assertIn("Ukobach", seen)
        # A custom demon added to the table via demons.json works too,
        # because roll_encounter now receives the merged defs: find a
        # seeded Floor 3 roll that yields Ukobach and check its stats
        # come from the merged definitions, not the Slime fallback.
        custom = merged_demon_defs({"Ukobach": {"level": 5, "hp": 48, "mp": 15}})
        ukobach_rolls = [e for seed in range(50)
                         for e in roll_encounter(2, rng=random.Random(seed), data=custom)
                         if e.name == "Ukobach"]
        self.assertTrue(ukobach_rolls)
        self.assertEqual(ukobach_rolls[0].max_hp, 48)
        self.assertEqual(ukobach_rolls[0].max_mp, 15)

    def test_enemy_sprite_aspect_preserved(self):
        # A tall 64x192 sprite must stay tall, not be stretched to
        # fill the whole 128x128 box (the old behaviour).
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "sprites", "demons"))
            tall = Image.new("RGBA", (64, 192), (255, 0, 0, 255))
            tall.save(os.path.join(tmp, "sprites", "demons", "tall_test.png"))
            assets = AssetManager(base_dir=tmp).load_all()
            self.assertIn("tall_test", assets.demon_sprite_sizes)
            self.assertEqual(assets.demon_sprite_sizes["tall_test"], (64, 192))
            surf = assets.demon_sprites["tall_test"]
            self.assertEqual(surf.get_size(), (128, 128))
            # Fitted: 64 wide centred -> x=32..96 red, edges transparent.
            self.assertEqual(surf.get_at((64, 64))[3], 255)
            self.assertEqual(surf.get_at((10, 64))[3], 0)
            self.assertEqual(surf.get_at((120, 64))[3], 0)

    def test_demon_sprite_bottom_anchored(self):
        # Art occupying only the TOP of its image must end up at the
        # BOTTOM of the 128x128 canvas (cropped, then bottom-anchored),
        # so a short sprite stands on the same ground line as a tall one.
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "sprites", "demons"))
            top_heavy = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            top_heavy.paste(Image.new("RGBA", (48, 20), (255, 0, 0, 255)), (8, 0))
            top_heavy.save(os.path.join(tmp, "sprites", "demons", "top_test.png"))
            tall = Image.new("RGBA", (64, 192), (255, 0, 0, 255))
            tall.save(os.path.join(tmp, "sprites", "demons", "tall_test.png"))
            assets = AssetManager(base_dir=tmp).load_all()
            surf = assets.demon_sprites["top_test"]
            self.assertEqual(surf.get_size(), (128, 128))
            # Art at the bottom of the canvas, not the top.
            self.assertEqual(surf.get_at((64, 120))[3], 255)
            self.assertEqual(surf.get_at((64, 5))[3], 0)
            # A fully opaque tall sprite still fills the canvas height.
            tall_surf = assets.demon_sprites["tall_test"]
            self.assertEqual(tall_surf.get_at((64, 5))[3], 255)
            self.assertEqual(tall_surf.get_at((64, 120))[3], 255)
            # Placeholders are bottom-anchored too: the ghost's visible
            # bottom sits on the canvas bottom, not floating mid-canvas.
            ghost = assets.demon_placeholder("Ghost", (200, 100, 200))
            self.assertEqual(ghost.get_size(), (128, 128))
            self.assertEqual(ghost.get_at((64, 127))[3], 255)
            self.assertEqual(ghost.get_at((64, 5))[3], 0)

    def test_battle_renders_over_dungeon(self):
        # The battle happens inside the dungeon: the top of the battle
        # screen must be the same raycast view as explore, not a flat
        # battle-scene fill.
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        explore = pygame.Surface((960, 540))
        game.render(explore)
        game.start_battle([Demon("Slime")])
        battle = pygame.Surface((960, 540))
        game.render(battle)
        # A corner of the top area no enemy sprite or UI panel covers:
        # explore and battle pixels there must match exactly.
        for x in (10, 40, 80, 120):
            for y in (10, 40, 80, 120, 160):
                self.assertEqual(explore.get_at((x, y)), battle.get_at((x, y)),
                                 f"dungeon pixel at ({x}, {y}) differs in battle")
        # And the battle screen is not uniformly the old scene fill.
        colours = {tuple(battle.get_at((x, y))[:3]) for x in range(0, 960, 37)
                   for y in range(0, 220, 23)}
        self.assertTrue(any(c != (12, 8, 24) for c in colours))
        # Two enemies render fine too, with the dungeon still behind.
        game.start_battle([Demon("Slime"), Demon("Pixie")])
        two = pygame.Surface((960, 540))
        game.render(two)
        for x in (10, 40, 80, 120):
            for y in (10, 40, 80, 120, 160):
                self.assertEqual(explore.get_at((x, y)), two.get_at((x, y)))

    def test_target_marker_stays_on_screen_for_tall_sprites(self):
        # The gold target triangle used to sit 22–34px above the
        # sprite's top, so a tall / scaled sprite pushed it off the
        # top of the screen (a 1.5x Minotaur's top is at y=-42).
        from src.game import target_marker_points
        from src.ui import GOLD
        normal = target_marker_points(480, 38)  # scale 1.0 sprite
        self.assertEqual(normal[0][1], 18)  # tip, just above the top
        self.assertEqual(min(y for _, y in normal), 6)
        # Same sprite with its width passed still gets the
        # above-marker — only a sprite whose top is above y=18
        # (where the clamped tip would dip into it) goes sideways.
        self.assertEqual(target_marker_points(480, 38, 160), normal)
        # A tall sprite gets a side marker instead of one clamped
        # over its head: a 1.5x Minotaur is 240px wide, centred at
        # 480, so its right edge is 600 and the triangle points
        # left at it from x=602..616, centred at y=48 — clear of
        # the sprite, and fully on screen.
        tall = target_marker_points(480, -42, 240)  # 1.5x Minotaur
        self.assertTrue(all(0 <= x < 960 and 0 <= y < 540 for x, y in tall))
        self.assertEqual(min(x for x, _ in tall), 602)  # tip, at the edge
        self.assertEqual(max(x for x, _ in tall), 616)
        self.assertEqual(sum(y for _, y in tall) // 3, 48)
        # Without a width it falls back to the old clamped marker.
        legacy = target_marker_points(480, -42)
        self.assertEqual(min(y for _, y in legacy), 6)
        # And it actually renders: a 2x Minotaur (top at y=-122,
        # 320px wide, right edge 640) must show gold pixels at its
        # side, and none overlapping the top of its head.
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        big = Demon("Minotaur", data={"Minotaur": {"sprite_scale": 2.0}})
        game.start_battle([big])
        game.update(1.0)  # run out the encounter intro
        surf = pygame.Surface((960, 540))
        game.render(surf)
        gold = [(x, y) for x in range(640, 661) for y in range(35, 61)
                if tuple(surf.get_at((x, y))[:3]) == GOLD]
        self.assertTrue(gold, "target triangle not visible at tall enemy's side")
        head = [(x, y) for x in range(460, 501) for y in range(0, 30)
                if tuple(surf.get_at((x, y))[:3]) == GOLD]
        self.assertFalse(head, "target triangle still overlapping tall enemy's head")

    def test_log_panel_fits_short_logs(self):
        # draw_log used to be a fixed 100px panel, leaving empty
        # space when the log was short. Now it fits its content.
        from src.ui import draw_log, PANEL
        surf = pygame.Surface((960, 540))
        surf.fill((0, 0, 0))
        draw_log(surf, ["Only one line."], x=8, y=290, w=944)
        # 1 line -> 16 + 22 = 38px tall: below that is plain background.
        self.assertEqual(tuple(surf.get_at((500, 290 + 80))[:3]), (0, 0, 0))
        self.assertEqual(tuple(surf.get_at((500, 290 + 20))[:3]), PANEL)
        # 4 lines -> 16 + 4*22 = 104px: the panel reaches near its old size.
        surf.fill((0, 0, 0))
        draw_log(surf, ["a", "b", "c", "d"], x=8, y=290, w=944)
        self.assertEqual(tuple(surf.get_at((500, 290 + 80))[:3]), PANEL)

    def test_enemy_sprite_lookup_and_scale(self):
        from src.assets import slugify
        self.assertEqual(slugify("Jack Frost"), "jack_frost")
        self.assertEqual(slugify("Jack-Frost"), "jack_frost")
        # Per-demon scale from demons.json, clamped to 0.25–3.0.
        big = Demon("Minotaur", data={"Minotaur": {"sprite_scale": 1.5, "sprite_offset_y": -10}})
        self.assertEqual(big.sprite_scale, 1.5)
        self.assertEqual(big.sprite_offset_y, -10)
        huge = Demon("Minotaur", data={"Minotaur": {"sprite_scale": 99}})
        self.assertEqual(huge.sprite_scale, 3.0)
        # Case-insensitive lookup: "JACK_FROST.PNG" in the sprite field
        # still finds jack_frost.png on disk.
        assets = AssetManager().load_all()
        frost = Demon("Jack Frost", data=merged_demon_defs(assets.demon_defs))
        frost.sprite = "JACK_FROST.PNG"
        info = assets.demon_sprite_info(frost)
        self.assertTrue(info["has_custom_sprite"])
        self.assertEqual(info["scale"], frost.sprite_scale)

    def test_import_enemy_sprite_tool_new_demon(self):
        # Drive tools/import_enemy_sprite.py against temp dirs (not the
        # real project): import a sprite, register a new demon, and
        # add it to a temp copy of the encounter table.
        from PIL import Image
        spec = importlib.util.spec_from_file_location(
            "import_enemy_sprite", os.path.join(ROOT, "tools", "import_enemy_sprite.py"))
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        with tempfile.TemporaryDirectory() as tmp:
            sprites = os.path.join(tmp, "sprites", "demons")
            os.makedirs(sprites)
            src = os.path.join(tmp, "my_goblin.png")
            Image.new("RGBA", (128, 128), (0, 200, 0, 255)).save(src)
            tool.SPRITES_DIR = sprites
            tool.DEMONS_JSON = os.path.join(tmp, "demons.json")
            battle_py = os.path.join(tmp, "battle.py")
            shutil.copy(os.path.join(ROOT, "src", "battle.py"), battle_py)
            tool.BATTLE_PY = battle_py
            rc = tool.main([src, "--new", "--demon", "Goblin", "--floor", "3",
                            "--level", "4", "--hp", "40", "--scale", "1.2"])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.exists(os.path.join(sprites, "goblin.png")))
            with open(tool.DEMONS_JSON, encoding="utf-8") as f:
                defs = json.load(f)
            self.assertEqual(defs["Goblin"]["sprite"], "goblin.png")
            self.assertEqual(defs["Goblin"]["sprite_scale"], 1.2)
            self.assertEqual(defs["Goblin"]["hp"], 40)
            with open(battle_py, encoding="utf-8") as f:
                self.assertIn('"Goblin"', f.read())

    def test_save_load_preserves_opened_chests(self):
        # Regression: opened chests were not saved, so F9 loaded a fresh
        # floor map with every chest closed again — open chest, save,
        # load, open the same chest forever.
        import src.save as save_mod
        chest = FloorMap.builtin(0).chests[0]
        with tempfile.TemporaryDirectory() as tmp:
            old_path = save_mod.SAVE_PATH
            save_mod.SAVE_PATH = os.path.join(tmp, "save.json")
            try:
                game = Game(rng=random.Random(1))
                game.state = "explore"
                game.player.x, game.player.y = chest["x"], chest["y"]
                before = game.party.items.get(chest["item"], 0)
                game._after_step(True)
                self.assertEqual(game.party.items.get(chest["item"], 0), before + 1)
                # _after_step may have rolled a random encounter; F5/F9
                # are explore-state keys, so return there first.
                game.state = "explore"
                game.battle = None
                game.handle_key(pygame.K_F5)

                game2 = Game(rng=random.Random(1))
                game2.state = "explore"
                game2.handle_key(pygame.K_F9)
                idx, again = game2.floor_map.chest_at(chest["x"], chest["y"])
                self.assertIsNone(again)
                self.assertEqual(game2.party.items.get(chest["item"], 0), before + 1)
                # Stepping on the tile again must not duplicate the item.
                game2.player.x, game2.player.y = chest["x"], chest["y"]
                game2._after_step(True)
                self.assertEqual(game2.party.items.get(chest["item"], 0), before + 1)
            finally:
                save_mod.SAVE_PATH = old_path

    def test_save_load_preserves_hero_stats(self):
        # Regression: attack/defense were not saved, so a levelled hero
        # loaded back with level-1 attack/defense (12/6) while keeping
        # the levelled max HP/MP and skills.
        party = Party()
        party.gain_exp(1000)  # level 5, 20 stat points to spend
        # Spend points to reproduce the old automatic totals
        # (attack 20, defense 10), the rest on HP.
        for _ in range(8):
            party.spend_point("attack")
        for _ in range(4):
            party.spend_point("defense")
        while party.spend_point("max_hp"):
            pass
        self.assertEqual((party.level, party.attack, party.defense), (5, 20, 10))
        loaded = Party.from_dict(party.to_dict())
        self.assertEqual((loaded.level, loaded.attack, loaded.defense), (5, 20, 10))
        self.assertEqual((loaded.max_hp, loaded.max_mp), (party.max_hp, party.max_mp))
        # Older saves without attack/defense rebuild them from the level.
        old = party.to_dict()
        del old["attack"], old["defense"]
        loaded_old = Party.from_dict(old)
        self.assertEqual((loaded_old.attack, loaded_old.defense), (20, 10))

    def test_level_up_awards_points_not_stats(self):
        # Levelling awards stat points instead of raising stats
        # automatically; skill unlocks stay automatic, and the full
        # HP/MP restore on level-up is kept.
        party = Party()
        party.hp = 10
        party.mp = 3
        leveled = party.gain_exp(20)  # exactly the Lv2 threshold
        self.assertTrue(leveled)
        self.assertEqual(party.level, 2)
        self.assertEqual(party.pending_points, POINTS_PER_LEVEL)
        self.assertEqual((party.attack, party.defense), (12, 6))
        self.assertEqual((party.max_hp, party.max_mp), (60, 25))
        self.assertEqual((party.hp, party.mp), (60, 25))  # full restore
        # Two more levels: Bufu unlocks at Lv3, points accumulate.
        party.gain_exp(80 + 180)
        self.assertEqual(party.level, 4)
        self.assertEqual(party.pending_points, 3 * POINTS_PER_LEVEL)
        self.assertIn("Bufu", party.skills)
        self.assertEqual(party.new_skills, ["Bufu"])
        # Zio at Lv5, Hama at Lv7 still unlock automatically.
        party.gain_exp(320 + 500 + 720)
        self.assertEqual(party.level, 7)
        self.assertEqual(party.new_skills, ["Zio", "Hama"])
        self.assertEqual((party.attack, party.defense, party.max_hp, party.max_mp),
                         (12, 6, 60, 25))

    def test_spend_point_applies_gains(self):
        party = Party()
        party.gain_exp(20)  # Lv2, POINTS_PER_LEVEL points
        party.hp = 10
        party.mp = 5
        self.assertTrue(party.spend_point("attack"))
        self.assertEqual(party.attack, 12 + STAT_POINT_GAINS["attack"])
        self.assertTrue(party.spend_point("max_hp"))
        self.assertEqual(party.max_hp, 60 + STAT_POINT_GAINS["max_hp"])
        self.assertEqual(party.hp, 10 + STAT_POINT_GAINS["max_hp"])
        self.assertTrue(party.spend_point("max_mp"))
        self.assertEqual(party.mp, 5 + STAT_POINT_GAINS["max_mp"])
        self.assertEqual(party.pending_points, POINTS_PER_LEVEL - 3)
        # Invalid stat and empty pool both refuse.
        self.assertFalse(party.spend_point("luck"))
        while party.spend_point("defense"):
            pass
        self.assertEqual(party.pending_points, 0)
        self.assertFalse(party.spend_point("attack"))

    def test_levelup_screen_flow(self):
        # Winning a battle that levels the Hero opens the allocation
        # screen; Esc can't skip it; spending the last point returns
        # to explore. F5 can't fire mid-allocation.
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.party.exp = 19  # one Pixie kill away from Lv2
        game.party.attack = 99  # one-shot the Pixie
        game.start_battle(enemies=[Demon("Pixie")])
        game.update(1.0)  # run out the encounter intro
        game.battle_menu_idx = 0  # FIGHT
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.battle.state, "win")
        self.assertEqual(game.state, "levelup")
        self.assertEqual(game.party.pending_points, POINTS_PER_LEVEL)
        # Esc does not exit or lose points; F5 does not save/exit.
        game.handle_key(pygame.K_ESCAPE)
        self.assertEqual(game.state, "levelup")
        self.assertEqual(game.party.pending_points, POINTS_PER_LEVEL)
        game.handle_key(pygame.K_F5)
        self.assertEqual(game.state, "levelup")
        self.assertEqual(game.party.pending_points, POINTS_PER_LEVEL)
        # Spend one point on Defense (Down, Enter), the rest on Attack.
        game.handle_key(pygame.K_DOWN)
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.party.defense, 6 + STAT_POINT_GAINS["defense"])
        self.assertEqual(game.party.pending_points, POINTS_PER_LEVEL - 1)
        game.handle_key(pygame.K_UP)
        for _ in range(POINTS_PER_LEVEL - 1):
            game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.party.pending_points, 0)
        self.assertEqual(game.state, "explore")
        self.assertEqual(game.party.attack,
                         99 + (POINTS_PER_LEVEL - 1) * STAT_POINT_GAINS["attack"])

    def test_levelup_screen_renders(self):
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.party.gain_exp(1000)  # Lv5, Bufu + Zio learned
        game.state = "levelup"
        surface = pygame.Surface((960, 540))
        game.render(surface)  # must not raise, incl. learned-skill lines

    def test_save_load_preserves_pending_points(self):
        # Unspent points persist (normally spent before explore
        # resumes, but they must never be lost), and old saves
        # without the key load with zero.
        party = Party()
        party.gain_exp(20)
        party.spend_point("attack")
        loaded = Party.from_dict(party.to_dict())
        self.assertEqual(loaded.pending_points, POINTS_PER_LEVEL - 1)
        self.assertEqual(loaded.attack, party.attack)
        old = party.to_dict()
        del old["pending_points"]
        self.assertEqual(Party.from_dict(old).pending_points, 0)

    def test_fusion_honours_custom_demon_defs(self):
        # Regression: fuse() built the result from builtin defs only,
        # so a fused demon ignored the player's demons.json (stats,
        # skills, sprite_scale) — until save/load rebuilt it from the
        # custom defs and its stats silently changed.
        defs = merged_demon_defs({"High Pixie": {"attack": 99,
                                                 "skills": ["Dia", "Hama"],
                                                 "sprite_scale": 2.0}})
        party = Party()
        party.recruit(Demon("Pixie", data=defs))
        party.recruit(Demon("Kodama", data=defs))
        result = party.fuse("Pixie", "Kodama", data=defs)
        self.assertIsNotNone(result)
        self.assertEqual(result.name, "High Pixie")
        self.assertEqual(result.attack, 99)
        self.assertEqual(result.skills, ["Dia", "Hama"])
        self.assertEqual(result.sprite_scale, 2.0)
        # And a save/load round-trip must not change it again.
        loaded = Party.from_dict(party.to_dict(), demon_data=defs)
        self.assertEqual(loaded.demons[0].attack, 99)
        self.assertEqual(loaded.demons[0].skills, ["Dia", "Hama"])

    def test_import_assets_knows_ukobach(self):
        # Regression: the old hardcoded demon list missed Ukobach, so
        # ukobach.png was guessed as a wall texture.
        spec = importlib.util.spec_from_file_location(
            "import_assets", os.path.join(ROOT, "tools", "import_assets.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertIn("ukobach", mod.demon_names())
        self.assertEqual(mod.guess_kind("/tmp/ukobach.png", None), "demon")
        self.assertEqual(mod.guess_kind("/tmp/pixie.png", None), "demon")

    def test_every_demon_has_a_skill(self):
        # Regression: Kodama, Slime and Minotaur had skills == ["Attack"]
        # only, and demon_skill_options() filters "Attack" out — so a
        # recruited Kodama's SKILL menu was empty. Every demon must have
        # at least one real (non-Attack) skill from the SKILLS table.
        from src.demon import BUILTIN_DEMONS, SKILLS
        assets = AssetManager().load_all()
        merged = merged_demon_defs(assets.demon_defs)
        for name, entry in BUILTIN_DEMONS.items():
            real = [s for s in entry["skills"] if s != "Attack" and s in SKILLS]
            self.assertTrue(real, f"builtin {name} has no real skill")
        battle = Battle(Party(), [Demon("Slime")], rng=random.Random(1))
        for name in merged:
            demon = Demon(name, data=merged)
            self.assertTrue(battle.demon_skill_options(demon),
                            f"merged {name} SKILL menu is empty")

    def test_encounter_intro_transform(self):
        # Battle start begins the intro: enemies scale up from 0.3x
        # and fade in over INTRO_DURATION (ease-out). Boss battles
        # get the same intro. No intro -> identity transform.
        from src.game import INTRO_DURATION
        game = Game(rng=random.Random(1))
        self.assertIsNone(game.battle_intro_t)
        self.assertEqual(game._intro_transform(), (1.0, 255))
        game.handle_key(pygame.K_RETURN)
        game.start_battle([Demon("Slime")])
        self.assertEqual(game.battle_intro_t, 0.0)
        scale, alpha = game._intro_transform()
        self.assertAlmostEqual(scale, 0.3)
        self.assertEqual(alpha, 0)
        game.update(INTRO_DURATION / 2)
        scale, alpha = game._intro_transform()
        # Ease-out: past halfway in value by half the time.
        self.assertGreater(scale, 0.7)
        self.assertLess(scale, 1.0)
        self.assertGreater(alpha, 127)
        self.assertLess(alpha, 255)
        game.update(INTRO_DURATION)  # well past the end
        self.assertIsNone(game.battle_intro_t)
        self.assertEqual(game._intro_transform(), (1.0, 255))
        # The boss battle intro works the same way.
        game.start_boss_battle()
        self.assertEqual(game.battle_intro_t, 0.0)
        scale, alpha = game._intro_transform()
        self.assertLess(scale, 1.0)
        self.assertLess(alpha, 255)

    def test_encounter_intro_input_lock_and_skip(self):
        # During the intro battle keys do not act; the first keypress
        # skips the intro (without also acting), and input then
        # works exactly as before.
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.start_battle([Demon("Slime")])
        # A menu key during the intro: skips it, menu unmoved.
        game.handle_key(pygame.K_RIGHT)
        self.assertIsNone(game.battle_intro_t)
        self.assertEqual(game.battle_menu_idx, 0)
        # The next key acts normally.
        game.handle_key(pygame.K_RIGHT)
        self.assertEqual(game.battle_menu_idx, 1)
        # ENTER during the intro must not attack: it only skips.
        game.start_battle([Demon("Slime")])
        slime = game.battle.enemies[0]
        hp_before = slime.hp
        game.handle_key(pygame.K_RETURN)
        self.assertIsNone(game.battle_intro_t)
        self.assertEqual(slime.hp, hp_before)
        self.assertEqual(game.battle.current_actor_name(), "Hero")
        self.assertEqual(game.battle.state, "menu")
        # After the skip, FIGHT works as before.
        game.handle_key(pygame.K_RETURN)
        self.assertLess(slime.hp, hp_before)

    def test_encounter_intro_renders_mid_intro(self):
        # Mid-intro frames render without crashing (two enemies and
        # the tall boss sprite), the enemy is visibly faded/smaller
        # than after the intro, and the command row band is empty
        # until the intro completes.
        from src.game import INTRO_DURATION
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.start_battle([Demon("Slime"), Demon("Pixie")])
        game.update(INTRO_DURATION * 0.4)
        mid = pygame.Surface((960, 540))
        game.render(mid)
        game.update(INTRO_DURATION)
        done = pygame.Surface((960, 540))
        game.render(done)
        # Enemy area and command-row band both change once the intro
        # completes (sprite at full size/alpha, command row drawn).
        def band_differs(y0, y1):
            return any(mid.get_at((x, y)) != done.get_at((x, y))
                       for x in range(0, 960, 7) for y in range(y0, y1, 3))
        self.assertTrue(band_differs(60, 200), "enemy did not grow/fade in")
        self.assertTrue(band_differs(228, 258), "command row not hidden mid-intro")
        # Boss battle mid-intro renders too (tall Minotaur sprite).
        game.start_boss_battle()
        game.update(INTRO_DURATION * 0.4)
        game.render(pygame.Surface((960, 540)))

    def test_floor_palettes_distinct(self):
        # Three palettes, pairwise distinct wall tints and floor
        # colours; extra custom floors cycle instead of crashing.
        self.assertEqual(len(FLOOR_PALETTES), 3)
        self.assertEqual(len({p["wall_tint"] for p in FLOOR_PALETTES}), 3)
        self.assertEqual(len({p["floor"] for p in FLOOR_PALETTES}), 3)
        self.assertEqual(len({p["ceiling"] for p in FLOOR_PALETTES}), 3)
        self.assertEqual(floor_palette(3), FLOOR_PALETTES[0])
        self.assertEqual(floor_palette(4), FLOOR_PALETTES[1])
        # Floor 1 keeps the original look.
        self.assertEqual(FLOOR_PALETTES[0]["wall_tint"], (255, 255, 255))
        self.assertEqual(FLOOR_PALETTES[0]["ceiling"], (18, 12, 28))
        self.assertEqual(FLOOR_PALETTES[0]["floor"], (38, 28, 22))

    def test_tinted_wall_textures_per_floor(self):
        assets = AssetManager().load_all()
        base = assets.wall_texture()
        tinted = [assets.wall_texture_for_floor(i) for i in range(3)]
        # Neutral tint returns the base texture itself; the others are
        # precomputed copies, cached across calls.
        self.assertIs(tinted[0], base)
        self.assertIs(assets.wall_texture_for_floor(1), tinted[1])
        # A non-black pixel of the base texture takes each floor's tint.
        px = next((x, y) for y in range(64) for x in range(64)
                  if base.get_at((x, y))[:3] != (0, 0, 0))
        colours = [t.get_at(px)[:3] for t in tinted]
        self.assertEqual(len(set(colours)), 3)
        # The base texture itself is untouched by tinting.
        self.assertEqual(base.get_at(px)[:3], colours[0])

    def test_floor_palette_changes_render(self):
        # Same map, same viewpoint, three floor indices: ceiling and
        # floor bands take the palette colours exactly, and the wall
        # band's average colour differs on every floor.
        assets = AssetManager().load_all()
        ray = Raycaster(assets)
        grid = BUILTIN_MAPS[0]
        renders = []
        for idx in range(3):
            fmap = FloorMap(grid, floor_index=idx)
            surf = pygame.Surface((320, 200))
            ray.render(surf, fmap, Player(1, 1, direction=1))
            renders.append(surf)
            self.assertEqual(surf.get_at((160, 5))[:3],
                             FLOOR_PALETTES[idx]["ceiling"])
            self.assertEqual(surf.get_at((160, 195))[:3],
                             FLOOR_PALETTES[idx]["floor"])

        def wall_avg(surf):
            vals = [surf.get_at((x, y))[:3]
                    for x in range(140, 181, 4) for y in range(80, 121, 4)]
            return tuple(sum(c[i] for c in vals) / len(vals) for i in range(3))

        avgs = [wall_avg(s) for s in renders]
        self.assertNotEqual(avgs[0], avgs[1])
        self.assertNotEqual(avgs[0], avgs[2])
        self.assertNotEqual(avgs[1], avgs[2])
        # A custom floor beyond the palette list cycles (floor 4 == 1).
        fmap = FloorMap(grid, floor_index=3)
        surf = pygame.Surface((320, 200))
        ray.render(surf, fmap, Player(1, 1, direction=1))
        self.assertEqual(surf.get_at((160, 5))[:3],
                         FLOOR_PALETTES[0]["ceiling"])

    def test_all_floors_render_with_palettes(self):
        # Explore, automap and battle renders on every floor; the
        # battle view inherits the floor palette (ceiling pixel), and
        # automap wall tiles use the palette's map_wall colour.
        surf = pygame.Surface((960, 540))
        for idx in range(3):
            game = Game(rng=random.Random(1))
            game.handle_key(pygame.K_RETURN)
            game.floor_index = idx
            game.floor_map = game._load_floor(idx)
            game.player.set_start(game.floor_map)
            game.floor_map.mark_visited(*game.floor_map.start)
            game.render(surf)  # explore
            game.show_map = True
            game.render(surf)  # automap open
            game.show_map = False
            # Automap tile (0,1) is a wall next to the start, revealed.
            self.assertEqual(surf.get_at((634, 66))[:3],
                             FLOOR_PALETTES[idx]["map_wall"])
            game.start_battle(enemies=[Demon("Slime")])
            game.update(1.0)  # run out the encounter intro
            game.render(surf)  # battle: dungeon behind the enemy
            self.assertEqual(surf.get_at((480, 5))[:3],
                             FLOOR_PALETTES[idx]["ceiling"])

    def test_ally_info_hero_and_demon(self):
        # ally_info mirrors Battle.enemy_info for allies: idx 0 is
        # the Hero, 1+ are recruited demons in party order (the
        # living_allies / ally_idx convention). Values are live.
        party = Party()
        party.gain_exp(30)  # Lv2, 10 EXP into the level
        party.hp = 41
        party.mp = 9
        hero = party.ally_info(0)
        self.assertEqual(hero["name"], "Hero")
        self.assertEqual(hero["level"], 2)
        self.assertEqual(hero["exp"], 10)
        self.assertEqual(hero["exp_next"], 20 * 2 * 2)
        self.assertEqual((hero["hp"], hero["max_hp"]), (41, party.max_hp))
        self.assertEqual((hero["mp"], hero["max_mp"]), (9, party.max_mp))
        self.assertEqual(hero["attack"], party.attack)
        self.assertEqual(hero["defense"], party.defense)
        self.assertEqual(hero["skills"], ["Agi", "Dia"])
        self.assertEqual(hero["weak"], [])
        self.assertEqual(hero["resist"], [])
        self.assertEqual(party.ally_count(), 1)
        self.assertIsNone(party.ally_info(1))
        self.assertIsNone(party.ally_info(-1))
        # A recruited demon: stats, affinities, usable skills only
        # (Kodama's raw list is ["Attack", "Dia"]; the plain Attack
        # placeholder is filtered out like demon_skill_options).
        kodama = Demon("Kodama")
        kodama.take_damage(12)
        kodama.mp = 3
        party.recruit(kodama)
        self.assertEqual(party.ally_count(), 2)
        info = party.ally_info(1)
        self.assertEqual(info["name"], "Kodama")
        self.assertEqual(info["level"], kodama.level)
        self.assertEqual(info["hp"], kodama.max_hp - 12)  # live HP
        self.assertEqual(info["mp"], 3)                   # live MP
        self.assertEqual(info["attack"], kodama.attack)
        self.assertEqual(info["defense"], kodama.defense)
        self.assertEqual(info["skills"], ["Dia"])
        self.assertEqual(info["weak"], ["fire"])
        self.assertEqual(info["resist"], ["ice"])
        self.assertNotIn("exp", info)  # demons don't gain EXP

    def test_status_screen_open_close_and_cycle(self):
        game = Game(rng=random.Random(1))
        # Tab does nothing on the title screen.
        game.handle_key(pygame.K_TAB)
        self.assertEqual(game.state, "title")
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.state, "explore")
        # Hero only: Tab opens, Up/Down wrap on the single entry,
        # Esc closes back to explore.
        game.handle_key(pygame.K_TAB)
        self.assertEqual(game.state, "status")
        self.assertEqual(game.status_idx, 0)
        game.handle_key(pygame.K_DOWN)
        self.assertEqual(game.status_idx, 0)
        game.handle_key(pygame.K_ESCAPE)
        self.assertEqual(game.state, "explore")
        # With demons: selection cycles Hero -> demons -> wrap.
        game.party.recruit(Demon("Pixie"))
        game.party.recruit(Demon("Jack Frost"))
        game.handle_key(pygame.K_TAB)
        self.assertEqual(game.state, "status")
        game.handle_key(pygame.K_DOWN)
        self.assertEqual(game.status_idx, 1)
        game.handle_key(pygame.K_DOWN)
        self.assertEqual(game.status_idx, 2)
        game.handle_key(pygame.K_DOWN)
        self.assertEqual(game.status_idx, 0)  # wraps
        game.handle_key(pygame.K_UP)
        self.assertEqual(game.status_idx, 2)  # wraps the other way
        # Tab also closes.
        game.handle_key(pygame.K_TAB)
        self.assertEqual(game.state, "explore")

    def test_status_screen_renders(self):
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        surface = pygame.Surface((960, 540))
        # No demons recruited: list is just the Hero.
        game.handle_key(pygame.K_TAB)
        game.render(surface)  # must not raise
        # Panel background pixel (inside the panel, clear of text).
        self.assertEqual(surface.get_at((70, 100))[:3], (16, 14, 32))
        game.handle_key(pygame.K_ESCAPE)
        # Full party: every selection renders, incl. the detail
        # panel's longest skill list (Hero with all five skills).
        for name in ("Pixie", "Kodama", "Angel", "High Pixie"):
            game.party.recruit(Demon(name))
        game.party.gain_exp(5000)
        game.party.pending_points = 0
        game.handle_key(pygame.K_TAB)
        for _ in range(game.party.ally_count()):
            game.render(surface)
            game.handle_key(pygame.K_DOWN)
        self.assertEqual(game.status_idx, 0)

    def test_status_tab_in_battle_does_nothing(self):
        # The status screen is explore-only: Tab mid-battle must not
        # open it or disturb the battle (menu, log, actor).
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.party.recruit(Demon("Pixie"))
        game.start_battle(enemies=[Demon("Slime")])
        game.update(1.0)  # run out the encounter intro
        log_len = len(game.battle.log)
        game.handle_key(pygame.K_TAB)
        self.assertEqual(game.state, "battle")
        self.assertEqual(game.battle_menu_idx, 0)
        self.assertEqual(len(game.battle.log), log_len)
        self.assertEqual(game.battle.current_actor(), "Hero")

    # -- healing spring ('H' tile) --------------------------------------
    def _heal_game(self):
        """A game on Floor 1 whose rng never rolls an encounter, so
        stepping around the spring is deterministic."""
        class NoEncounter:
            def random(self):
                return 0.99
        game = Game(rng=NoEncounter())
        game.state = "explore"
        return game

    def _step_onto_spring(self, game):
        """Stand west of the spring at (3, 1), face east, step on it."""
        game.player.x, game.player.y, game.player.direction = 3, 1, 1
        game.player.sync_view()
        game.handle_key(pygame.K_w)
        self.assertEqual(game.player.pos, (4, 1))
        self.assertEqual(game.state, "heal")

    def test_heal_tile_placement(self):
        # Exactly one 'H' on Floor 1 (builtin and JSON), none on the
        # other floors; it is walkable and exposed via heal_tiles.
        m1 = FloorMap.builtin(0)
        self.assertEqual(m1.heal_tiles, [(4, 1)])
        self.assertEqual(m1.tile_at(4, 1), "H")
        self.assertTrue(m1.is_walkable(4, 1))
        self.assertFalse(m1.is_wall(4, 1))
        for i in (1, 2):
            m = FloorMap.builtin(i)
            self.assertEqual(m.heal_tiles, [], f"floor {i + 1}")
            self.assertNotIn("H", "".join("".join(r) for r in m.grid))
        with open(os.path.join(ROOT, "assets", "maps", "floor1.json")) as f:
            data = json.load(f)
        h_tiles = {(x, y) for y, row in enumerate(data["grid"])
                   for x, ch in enumerate(row) if ch == "H"}
        self.assertEqual(h_tiles, {(4, 1)})
        # Custom maps with 'H' parse the same way.
        custom = FloorMap(["#####", "#S.H#", "#####"], floor_index=0)
        self.assertEqual(custom.heal_tiles, [(3, 1)])
        self.assertTrue(custom.is_walkable(3, 1))

    def test_heal_spring_restores_party(self):
        # Stepping on 'H' opens the heal menu; paying restores the
        # Hero and every demon (a 0-HP demon comes back) and
        # deducts exactly heal_cost(Hero level) — 50 at level 1.
        from src.game import heal_cost
        game = self._heal_game()
        hurt = Demon("Kodama")
        hurt.hp, hurt.mp = 5, 1
        dead = Demon("Pixie")
        dead.hp, dead.mp = 0, 0
        game.party.recruit(hurt)
        game.party.recruit(dead)
        game.party.hp, game.party.mp = 12, 3
        game.party.macca = 200
        self._step_onto_spring(game)
        surf = pygame.Surface((960, 540))
        game.render(surf)  # heal menu over the dungeon view
        game.handle_key(pygame.K_RETURN)  # "Heal party" is selected
        self.assertEqual(game.state, "explore")
        self.assertEqual(game.party.macca, 200 - heal_cost(1))
        self.assertEqual((game.party.hp, game.party.mp),
                         (game.party.max_hp, game.party.max_mp))
        self.assertEqual((hurt.hp, hurt.mp), (hurt.max_hp, hurt.max_mp))
        self.assertEqual((dead.hp, dead.mp), (dead.max_hp, dead.max_mp))
        self.assertTrue(dead.is_alive())

    def test_heal_spring_no_charge_cases(self):
        # Can't afford it: nothing healed, nothing deducted. Already
        # full: also no charge. Both say so in the log.
        from src.game import heal_cost
        game = self._heal_game()
        game.party.hp = 10
        game.party.macca = heal_cost(1) - 1
        self._step_onto_spring(game)
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.state, "explore")
        self.assertEqual(game.party.hp, 10)
        self.assertEqual(game.party.macca, heal_cost(1) - 1)
        self.assertIn("Not enough Macca", game.log_lines[-1])
        # Full party (fresh game, everyone at max): no charge.
        game = self._heal_game()
        game.party.recruit(Demon("Pixie"))
        game.party.macca = 200
        self._step_onto_spring(game)
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.party.macca, 200)
        self.assertIn("already fully rested", game.log_lines[-1])

    def test_heal_cost_scales_with_level(self):
        # Price = 50 Macca at Hero level 1, +20 per level. A
        # level-3 Hero pays 90 and still gets the full restore +
        # revive; the can't-afford check uses the scaled price.
        from src.game import heal_cost
        self.assertEqual([heal_cost(lv) for lv in (1, 2, 3, 4, 5)],
                         [50, 70, 90, 110, 130])
        game = self._heal_game()
        game.party.level = 3
        dead = Demon("Pixie")
        dead.hp, dead.mp = 0, 0
        game.party.recruit(dead)
        game.party.hp, game.party.mp = 12, 3
        game.party.macca = 200
        self._step_onto_spring(game)
        game.handle_key(pygame.K_RETURN)  # "Heal party" is selected
        self.assertEqual(game.state, "explore")
        self.assertEqual(game.party.macca, 200 - 90)
        self.assertEqual((game.party.hp, game.party.mp),
                         (game.party.max_hp, game.party.max_mp))
        self.assertEqual((dead.hp, dead.mp), (dead.max_hp, dead.max_mp))
        self.assertTrue(dead.is_alive())
        # 60 Macca would cover level 1 (50) but not level 3 (90).
        game = self._heal_game()
        game.party.level = 3
        game.party.hp = 10
        game.party.macca = 60
        self._step_onto_spring(game)
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.state, "explore")
        self.assertEqual(game.party.hp, 10)
        self.assertEqual(game.party.macca, 60)
        self.assertIn("Not enough Macca", game.log_lines[-1])
        self.assertIn("90", game.log_lines[-1])

    def test_heal_spring_guard_and_reopen(self):
        # Esc (or Leave) closes without healing; standing on the
        # tile does not reopen the menu; stepping off and back on
        # does — the spring is repeatable.
        game = self._heal_game()
        game.party.hp = 10
        game.party.macca = 200
        self._step_onto_spring(game)
        game.handle_key(pygame.K_ESCAPE)
        self.assertEqual(game.state, "explore")
        self.assertEqual(game.party.hp, 10)
        self.assertEqual(game.party.macca, 200)
        # Still on the tile: a further step-check must not reopen it.
        game._after_step(True)
        self.assertEqual(game.state, "explore")
        # Step off (west), then back on: the menu opens again.
        game.player.direction = 3  # west
        game.handle_key(pygame.K_w)
        self.assertEqual(game.player.pos, (3, 1))
        self.assertEqual(game.state, "explore")
        game.player.direction = 1  # east
        game.handle_key(pygame.K_w)
        self.assertEqual(game.player.pos, (4, 1))
        self.assertEqual(game.state, "heal")
        # The Leave entry also closes without healing.
        game.handle_key(pygame.K_DOWN)
        game.handle_key(pygame.K_RETURN)
        self.assertEqual(game.state, "explore")
        self.assertEqual(game.party.hp, 10)
        self.assertEqual(game.party.macca, 200)

    # -- fallen demons: stay in the party, spring revives ---------------
    def test_fallen_demon_stays_and_spring_revives(self):
        # Through real battle flow: a Pixie killed by an enemy stays
        # in party.demons at 0 HP (no permadeath prune), and paying
        # at the healing spring brings it back to full HP/MP.
        from src.game import heal_cost
        game = self._heal_game()
        pixie = Demon("Pixie")
        pixie.hp = 3
        game.party.recruit(pixie)
        game.party.macca = 200
        # Minotaur always casts Agi at the fire-weak Pixie; guarded
        # it still deals ~23, so she falls on the first enemy turn.
        battle = Battle(game.party, [Demon("Minotaur")],
                        rng=random.Random(2), is_boss=True)
        battle.hero_attack(0)
        battle.demon_defend(pixie)  # enemy turn runs after this
        self.assertEqual(pixie.hp, 0)
        self.assertIn(pixie, game.party.demons)
        self.assertFalse(pixie.guarding)  # cleared when she fell
        self.assertTrue(any("Pixie was defeated!" in line
                            for line in battle.log))
        # The spring revives her (and charges the level-1 price).
        self._step_onto_spring(game)
        game.handle_key(pygame.K_RETURN)  # "Heal party" is selected
        self.assertEqual(game.state, "explore")
        self.assertEqual(game.party.macca, 200 - heal_cost(1))
        self.assertEqual((pixie.hp, pixie.mp), (pixie.max_hp, pixie.max_mp))
        self.assertTrue(pixie.is_alive())

    def test_enemies_never_target_fallen_demon(self):
        # Enemy physical hits and casts only ever pick living
        # demons: a fallen (0 HP) demon is never targeted.
        party = Party()
        fallen = Demon("Pixie")
        fallen.hp = 0
        living = Demon("Kodama")
        living.max_hp = living.hp = 10000  # survive the sampling loop
        party.recruit(fallen)
        party.recruit(living)
        jack = Demon("Jack Frost")  # physical + Bufu casts
        battle = Battle(party, [jack], rng=random.Random(2))
        targets = set()
        for _ in range(60):
            battle._enemy_physical(jack)
            battle._enemy_cast(jack)
            for e in battle.drain_events():
                if e["kind"] == "hit":
                    targets.add(e["target"])
        self.assertNotIn("Pixie", targets)
        self.assertIn("Kodama", targets)  # sampling really hit demons

    def test_status_screen_lists_and_releases_fallen(self):
        # ally_count / ally_info include fallen demons, and a fallen
        # demon can be released from the status screen.
        party = Party()
        pixie = Demon("Pixie")
        kodama = Demon("Kodama")
        kodama.hp = 0
        party.recruit(pixie)
        party.recruit(kodama)
        self.assertEqual(party.ally_count(), 3)  # Hero + 2 demons
        info = party.ally_info(2)
        self.assertEqual(info["name"], "Kodama")
        self.assertEqual(info["hp"], 0)
        self.assertIsNone(party.release(0))  # Hero can't be released
        self.assertIs(party.release(2), kodama)
        self.assertEqual(party.demons, [pixie])
        self.assertEqual(party.ally_count(), 2)

    def test_fusion_excludes_fallen(self):
        # Fusion needs two living ingredients: a fallen demon can't
        # be fused away (revive or release it first).
        party = Party()
        pixie = Demon("Pixie")
        kodama = Demon("Kodama")
        kodama.hp = 0
        party.recruit(pixie)
        party.recruit(kodama)
        self.assertIsNone(party.fuse("Pixie", "Kodama"))
        self.assertEqual(party.demons, [pixie, kodama])  # untouched
        kodama.hp = kodama.max_hp
        result = party.fuse("Pixie", "Kodama")
        self.assertIsNotNone(result)
        self.assertEqual(result.name, "High Pixie")

    def test_recruit_cap_counts_fallen(self):
        # A fallen demon still occupies its party slot: with 5
        # demons (one fallen) the party is full.
        party = Party()
        for name in ("Pixie", "Kodama", "Slime", "Jack Frost", "Zombie"):
            self.assertTrue(party.recruit(Demon(name)))
        party.demons[0].hp = 0
        self.assertFalse(party.recruit(Demon("Angel")))

    def test_use_item_refuses_fallen(self):
        # Items can't help a fallen demon (only the spring
        # revives): use_item refuses without consuming the item.
        party = Party()
        pixie = Demon("Pixie")
        pixie.hp = 0
        party.recruit(pixie)
        party.add_item("Medicine")
        before = party.items["Medicine"]
        ok, msg = party.use_item("Medicine", pixie)
        self.assertFalse(ok)
        self.assertIn("fallen", msg)
        self.assertEqual(party.items["Medicine"], before)  # not consumed
        self.assertEqual(pixie.hp, 0)

    def test_heal_marker_and_automap(self):
        # The spring gets a billboard marker (visible from the
        # start, facing east down the entrance corridor) and a
        # distinct automap cell once revealed.
        from src.raycaster import marker_tiles, visible_markers
        game = self._heal_game()
        self.assertIn(("heal", 4, 1), marker_tiles(game.floor_map))
        surf = pygame.Surface((960, 380))
        game.player.x, game.player.y, game.player.direction = 1, 1, 1
        game.player.sync_view()
        game.raycaster.render(surf, game.floor_map, game.player)
        markers = visible_markers(game.floor_map, game.player, 960, 380,
                                  game.raycaster.zbuffer)
        heals = [m for m in markers if m["kind"] == "heal"]
        self.assertEqual(len(heals), 1)
        self.assertEqual(heals[0]["tile"], (4, 1))
        self.assertGreater(heals[0]["w"], 10)
        # Full frame with the marker in view renders cleanly, and
        # the automap draws the revealed spring cell.
        full = pygame.Surface((960, 540))
        game.floor_map.mark_visited(4, 1)
        game.show_map = True
        game.render(full)
        # The spring cell is the green '+' cell: green-dominant.
        # Automap at x=620,y=20, cell=14: cell (4,1) spans
        # x 684..696, y 60..72; sample off-centre to miss the '+'.
        px = full.get_at((686, 62))
        self.assertGreater(px.g, px.r)
        self.assertGreater(px.g, px.b)

    # -- party of five + demon release ----------------------------------

    FIVE_DEMONS = ("Pixie", "Kodama", "Slime", "Jack Frost", "Zombie")

    def _full_party(self):
        party = Party()
        for name in self.FIVE_DEMONS:
            party.recruit(Demon(name))
        return party

    def test_party_holds_five_demons(self):
        # MAX_DEMONS is 5: Hero + 5 demons fills the 6-slot grid.
        self.assertEqual(Party.MAX_DEMONS, 5)
        party = self._full_party()
        self.assertEqual(len(party.demons), 5)
        self.assertFalse(party.recruit(Demon("Angel")))  # 6th: full
        self.assertEqual(len(party.demons), 5)
        # Battle level: a successful negotiation with a full party
        # hits the party-full path and the demon leaves.
        party.macca = 500
        battle = Battle(party, [Demon("Angel")], rng=random.Random(3))
        battle.talk("gift")  # +2 mood, would recruit if there were room
        self.assertEqual(len(party.demons), 5)
        self.assertTrue(any("party is full" in line for line in battle.log))
        self.assertEqual(battle.state, "recruited")

    def test_battle_actor_order_with_five_demons(self):
        # Turn order with a full party: Hero, then each of the 5
        # demons, then the enemy turn — exactly once per round.
        party = self._full_party()
        party.max_hp = 500
        party.hp = 500
        for d in party.demons:
            d.max_hp = 500
            d.hp = 500
        enemy = Demon("Minotaur")
        enemy.mp = 0  # physical only: keep the actor sequence pinned
        battle = Battle(party, [enemy], rng=random.Random(2))
        self.assertEqual(
            [a if a == "Hero" else a.name for a in battle._actors()],
            ["Hero"] + list(self.FIVE_DEMONS))

        def enemy_hits():
            # Only lines where the ENEMY hits a party member.
            return sum(1 for line in battle.log
                       if line.startswith("Minotaur") and " hits " in line)

        battle.hero_attack(0)
        for d in party.demons:
            self.assertEqual(battle.current_actor_name(), d.name)
            self.assertEqual(enemy_hits(), 0)
            battle.demon_attack(d, 0)
        self.assertEqual(battle.current_actor_name(), "Hero")
        self.assertEqual(enemy_hits(), 1)  # one enemy turn after all 6 acted

    def test_five_demon_screens_render(self):
        # Party grid, status screen (every selection), the fusion
        # list and the 6-row ally picker all render with 5 demons.
        from src.ui import draw_party_grid, GOLD
        surf = pygame.Surface((960, 540))
        party = self._full_party()
        draw_party_grid(surf, party, 8, 422, 944, slot_h=55,
                        highlight_name="Zombie")
        game = Game(rng=random.Random(1))
        game.party = party
        game.state = "explore"
        game.render(surf)
        # Status screen: 6 rows fit the panel. Select the last ally
        # (Zombie, idx 5) and check its gold selection border is
        # inside the panel (row_y = 40+48+5*56 = 368, border top 364).
        game.handle_key(pygame.K_TAB)
        self.assertEqual(game.state, "status")
        self.assertEqual(game.party.ally_count(), 6)
        for _ in range(5):
            game.handle_key(pygame.K_DOWN)
        self.assertEqual(game.status_idx, 5)
        game.render(surf)
        self.assertEqual(surf.get_at((68, 364))[:3], GOLD)
        game.handle_key(pygame.K_DOWN)  # wraps back to the Hero
        self.assertEqual(game.status_idx, 0)
        game.handle_key(pygame.K_ESCAPE)
        # Fusion screen lists all 5 demons.
        game.handle_key(pygame.K_f)
        self.assertEqual(game.state, "fusion")
        game.render(surf)
        game.handle_key(pygame.K_ESCAPE)
        # Battle ally picker (Dia): 6 options for HP and MP alike,
        # and the open picker renders (small-font path).
        game.start_battle(enemies=[Demon("Slime")])
        game.update(1.0)  # run out the encounter intro
        self.assertEqual(len(game._ally_target_options()), 6)
        self.assertEqual(len(game._ally_target_options("mp")), 6)
        game.handle_key(pygame.K_RIGHT)   # FIGHT -> SKILL
        game.handle_key(pygame.K_RETURN)  # open the skill submenu
        game.handle_key(pygame.K_DOWN)    # Agi -> Dia
        game.handle_key(pygame.K_RETURN)  # Dia -> ally picker
        self.assertEqual(game.submenu, "heal")
        game.render(surf)  # must not raise
        game.handle_key(pygame.K_ESCAPE)  # back to the skill list
        self.assertEqual(game.submenu, "skill")

    def test_release_demon(self):
        # Party.release: Hero refused, out-of-range safe, right
        # demon removed, and the freed slot can be recruited into.
        party = self._full_party()
        self.assertIsNone(party.release(0))    # the Hero
        self.assertIsNone(party.release(6))    # past the last demon
        self.assertIsNone(party.release(-1))
        self.assertEqual(len(party.demons), 5)
        released = party.release(3)  # ally idx 3 = Slime (party order)
        self.assertIsNotNone(released)
        self.assertEqual(released.name, "Slime")
        self.assertEqual([d.name for d in party.demons],
                         ["Pixie", "Kodama", "Jack Frost", "Zombie"])
        # The freed slot accepts a new recruit immediately.
        self.assertTrue(party.recruit(Demon("Angel")))
        self.assertEqual(len(party.demons), 5)

    def test_status_screen_release_flow(self):
        # DEL on a demon opens the confirm prompt; ESC cancels,
        # ENTER releases (log line + selection clamped). DEL on the
        # Hero does nothing but log a refusal.
        game = Game(rng=random.Random(1))
        game.handle_key(pygame.K_RETURN)
        game.party = self._full_party()
        game.handle_key(pygame.K_TAB)
        self.assertEqual(game.state, "status")
        surf = pygame.Surface((960, 540))
        # Hero selected: DEL is a no-op (no prompt), refusal logged.
        game.handle_key(pygame.K_DELETE)
        self.assertFalse(game.status_confirm_release)
        self.assertEqual(len(game.party.demons), 5)
        self.assertTrue(any("can't release the Hero" in line
                            for line in game.log_lines))
        # Select the last demon (Zombie, idx 5), DEL opens the prompt.
        for _ in range(5):
            game.handle_key(pygame.K_DOWN)
        self.assertEqual(game.status_idx, 5)
        game.handle_key(pygame.K_DELETE)
        self.assertTrue(game.status_confirm_release)
        game.render(surf)  # prompt renders over the status screen
        # ESC cancels: demon still there, prompt closed, still status.
        game.handle_key(pygame.K_ESCAPE)
        self.assertFalse(game.status_confirm_release)
        self.assertEqual(game.state, "status")
        self.assertEqual(len(game.party.demons), 5)
        # DEL again, ENTER confirms: Zombie released, selection
        # clamped from 5 to the new last ally (4), log line added.
        game.handle_key(pygame.K_DELETE)
        game.handle_key(pygame.K_RETURN)
        self.assertFalse(game.status_confirm_release)
        self.assertEqual([d.name for d in game.party.demons],
                         ["Pixie", "Kodama", "Slime", "Jack Frost"])
        self.assertEqual(game.status_idx, 4)
        self.assertTrue(any("Zombie was released." in line
                            for line in game.log_lines))
        game.render(surf)  # 5-ally list renders after the release
        game.handle_key(pygame.K_ESCAPE)
        self.assertEqual(game.state, "explore")

    def test_custom_sprites_load(self):
        # The user's demon sprites in assets/sprites/demons/ are
        # the ones loaded (file wins over the procedural
        # placeholder); with no files, the placeholder fallback
        # still works.
        import os
        import tempfile
        from src.assets import AssetManager, slugify
        assets = AssetManager().load_all()
        for name in ("Pixie", "Kodama", "Slime", "Jack Frost", "Zombie",
                     "Angel", "Ukobach", "Pyro Jack", "High Pixie",
                     "Minotaur"):
            demon = Demon(name)
            info = assets.demon_sprite_info(demon)
            self.assertTrue(info["has_custom_sprite"], name)
            path = assets.demon_sprite_files[slugify(name)]
            self.assertTrue(os.path.isfile(path), path)
            self.assertEqual(os.path.basename(path),
                             slugify(name) + ".png")
            # Not the procedural placeholder: pixel content differs.
            placeholder = assets.demon_placeholder(demon.name, demon.color)
            self.assertNotEqual(
                pygame.image.tostring(info["surface"], "RGBA"),
                pygame.image.tostring(placeholder, "RGBA"), name)
        with tempfile.TemporaryDirectory() as tmp:
            empty = AssetManager(base_dir=tmp).load_all()
            info = empty.demon_sprite_info(Demon("Pixie"))
            self.assertFalse(info["has_custom_sprite"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
