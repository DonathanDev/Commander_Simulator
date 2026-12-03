"""Effective types, P/T layers, dynamic anthems and upkeep recursion."""
import unittest

from commander_simulator.behaviors import Behavior, TokenSpec, TriggerSpec
from commander_simulator.cards import CardCatalog, CardDefinition, Coverage
from commander_simulator.characteristics import battlefield_characteristics, battlefield_types
from commander_simulator.curated import reviewed_behaviors, SPIRIT_CLERIC
from commander_simulator.deck import Deck
from commander_simulator.engine import Game
from commander_simulator.game_state import Zone, Phase
from commander_simulator.mana import mana
from commander_simulator.pilot import DevelopmentPilot

STAR = "Starfield of Nyx"
BOON = "Boon of the Spirit Realm"
HAUNT = "Hallowed Haunting"
SYTHIS = "Sythis, Harvest's Hand"
CAPTAIN = "Captain"

class ContinuousEffectsTests(unittest.TestCase):
    def game(self, initial, *, extra=(), combat=True):
        fixtures = {
            "Forest": (("Land",), None, "G", ("Forest",), (), None),
            "Plains": (("Land",), None, "W", ("Plains",), (), None),
            STAR: (("Enchantment",), "{4}{W}", "W", (), (), None),
            BOON: (("Enchantment",), "{3}{W}{W}", "W", (), (), None),
            HAUNT: (("Enchantment",), "{2}{W}{W}", "W", (), (), None),
            "Utopia Sprawl": (("Enchantment",), "{G}", "G", ("Aura",), (), None),
            "Doubling Season": (("Enchantment",), "{4}{G}", "G", (), (), None),
            "Parallel Lives": (("Enchantment",), "{3}{G}", "G", (), (), None),
            "Song of the Worldsoul": (("Enchantment",), "{4}{W}{W}", "W", (), (), None),
            "Enchantress's Presence": (("Enchantment",), "{2}{G}", "G", (), (), None),
            "Sanctum Weaver": (("Enchantment","Creature"), "{1}{G}", "G", ("Druid",), (), ("0","2")),
            SYTHIS: (("Enchantment","Creature"), "{G}{W}", "WG", ("Nymph",), ("Legendary",), ("1","2")),
            "Zero Charm": (("Enchantment",), "{0}", "", (), (), None),
            "One Charm": (("Enchantment",), "{1}", "", (), (), None),
            "Spirit": (("Creature",), "{1}", "W", ("Spirit",), (), ("1","1")),
            "Observer": (("Creature",), "{1}", "W", (), (), ("2","2")),
            "Mana Charm": (("Enchantment",), "{2}", "", (), (), None),
            CAPTAIN: (("Creature",), "{5}", "WBG", (), (), ("3","3")),
        }
        curated = reviewed_behaviors(tuple("WBG"))
        curated.update({
            "Zero Charm": Behavior(copyable=True),
            "One Charm": Behavior(copyable=True),
            "Spirit": Behavior(copyable=True),
            "Observer": Behavior(triggers=(TriggerSpec("dies","gain_life","Creature"),
                                              TriggerSpec("enter","gain_life","Creature"))),
            "Mana Charm": Behavior(mana_options=(mana("G"),), copyable=True),
            CAPTAIN: Behavior(),
        })
        definitions=[]
        for name,(types,cost,colors,subtypes,supers,pt) in fixtures.items():
            definitions.append(CardDefinition(name,name,cost,types,tuple(colors),(),
                "continuous-fixture",Coverage.SUPPORTED,subtypes=subtypes,supertypes=supers,
                power=pt[0] if pt else None,toughness=pt[1] if pt else None))
        hand = tuple(initial)
        main = hand + ("Forest",)*(7-len(hand)) + tuple(extra)
        main += ("Forest",)*(99-len(main))
        g=Game(Deck(main,(CAPTAIN,),()),CardCatalog(tuple(definitions)),curated,11,
               fixed_order=main,combat=combat)
        g.state.turn=4
        g.enter_phase(Phase.MAIN1)
        return g

    def find(self,g,name,zone=Zone.HAND):
        return next(i for i in g.state.zones[zone] if g.state.definition(i).name==name)

    def put(self,g,name,zone=Zone.HAND,dest=Zone.BATTLEFIELD,**kw):
        i=self.find(g,name,zone)
        g.state.move(i,zone,dest,**kw)
        return i

    def stats(self,g,i):
        return battlefield_characteristics(g)[i]

    def test_starfield_threshold_includes_self_and_aura_but_excludes_both_from_animation(self):
        g=self.game((STAR,BOON,HAUNT,SYTHIS,"Utopia Sprawl","Forest"))
        star=self.put(g,STAR)
        boon=self.put(g,BOON); haunt=self.put(g,HAUNT); sythis=self.put(g,SYTHIS)
        self.assertEqual(set(battlefield_characteristics(g)),{sythis})
        host=self.put(g,"Forest")
        aura=self.put(g,"Utopia Sprawl",attached_to=host,
                      attached_to_version=g.state.zone_versions[host],chosen_color="G")
        stats=battlefield_characteristics(g)
        self.assertEqual(set(stats),{boon,haunt,sythis})
        self.assertEqual((stats[sythis].power,stats[sythis].toughness),(2,2))
        self.assertEqual((stats[boon].power,stats[boon].toughness),(5,5))
        self.assertNotIn(star,stats); self.assertNotIn(aura,stats)
        g.move_card(aura,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertEqual(set(battlefield_characteristics(g)),{sythis})
        self.assertEqual((self.stats(g,sythis).power,self.stats(g,sythis).toughness),(1,2))

    def test_two_starfields_animate_each_other_at_threshold(self):
        g=self.game((STAR,BOON,HAUNT,"Enchantress's Presence","One Charm"))
        star=self.put(g,STAR)
        for n in (BOON,HAUNT,"Enchantress's Presence"):
            self.put(g,n)
        copy,=g.create_copies(star,1,star)
        g.resolve_stack()
        self.assertEqual(self.stats(g,star).power,6)
        self.assertEqual(self.stats(g,copy).power,6)
        g.move_card(copy,Zone.BATTLEFIELD,Zone.EXILE)
        self.assertNotIn(star,battlefield_characteristics(g))

    def test_animated_cast_and_enter_events_use_different_types(self):
        g=self.game((STAR,BOON,HAUNT,"Parallel Lives","One Charm","Observer"))
        for n in (STAR,BOON,HAUNT,"Parallel Lives","Observer"):
            self.put(g,n)
        subject=self.find(g,"One Charm")
        g.state.mana_pool=mana("G")
        action=next(a for a in g.legal_actions() if a.instance_id==subject)
        g.execute(action,pilot=DevelopmentPilot())
        # Observer sees the animated charm's creature ETB; Haunting's cast
        # also creates a Spirit, which is a second creature entrance.
        self.assertEqual(g.state.life,43)  # doubler: two Spirits, one charm
        self.assertIn(subject,battlefield_characteristics(g))
        self.assertEqual(g.state.definition(subject).types,("Enchantment",))
        self.assertEqual(sum(e["kind"]=="cast" for e in g.events),1)

    def test_animated_mana_source_summoning_sickness_and_combat(self):
        g=self.game((STAR,BOON,HAUNT,"Parallel Lives","Mana Charm"))
        charm=self.put(g,"Mana Charm")
        self.assertTrue(next(s for s in g.sources() if s.source_id==charm).available)
        for n in (STAR,BOON,HAUNT,"Parallel Lives"):
            self.put(g,n)
        self.assertFalse(next(s for s in g.sources() if s.source_id==charm).available)
        g.enter_phase(Phase.COMBAT)
        self.assertNotIn(charm,g.legal_attackers())
        g.state.turn+=1
        self.assertTrue(next(s for s in g.sources() if s.source_id==charm).available)
        self.assertIn(charm,g.legal_attackers())

    def test_animation_does_not_reset_control_age(self):
        g=self.game((STAR,BOON,HAUNT,"Parallel Lives","Mana Charm"))
        charm=self.put(g,"Mana Charm")
        g.state.turn+=1
        for n in (STAR,BOON,HAUNT,"Parallel Lives"):
            self.put(g,n)
        g.enter_phase(Phase.COMBAT)
        self.assertIn(charm,g.legal_attackers())
        g.combat((charm,))
        self.assertEqual(g.state.combat_damage,2)

    def test_zero_mana_value_animated_token_dies_and_death_event_sees_creature(self):
        g=self.game((STAR,BOON,HAUNT,"Parallel Lives","Observer"))
        for n in (STAR,BOON,HAUNT,"Parallel Lives","Observer"):
            self.put(g,n)
        # Both tokens enter as 0/0 creatures; Boon hasn't resolved its triggers yet.
        tokens=g.create_tokens(TokenSpec("Charm",("Enchantment",)),1,g.state.commander_id)
        g.resolve_stack()
        self.assertEqual(len(tokens),2)
        self.assertTrue(set(tokens)<=g.state.ceased_tokens)
        self.assertEqual({e["instance_id"] for e in g.events if e["kind"]=="dies"},set(tokens))
        self.assertEqual(g.state.life,44) # two entrances plus two deaths

    def test_damage_and_dies_use_current_animation(self):
        g=self.game((STAR,BOON,HAUNT,"Parallel Lives","One Charm","Observer"))
        for n in (STAR,BOON,HAUNT,"Parallel Lives","Observer"):
            self.put(g,n)
        charm=self.put(g,"One Charm")
        g.mark_damage(charm,1)
        g.resolve_stack()
        self.assertIn(charm,g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(g.state.life,41)
        self.assertNotIn("Creature",g.state.definition(charm).types)

    def test_base_pt_setting_uses_mana_value_before_counters(self):
        g=self.game((STAR,BOON,HAUNT,"Parallel Lives",SYTHIS))
        for n in (STAR,BOON,HAUNT,"Parallel Lives"):
            self.put(g,n)
        sythis=self.put(g,SYTHIS)
        g.add_counters(sythis,plus=2)
        self.assertEqual((self.stats(g,sythis).power,self.stats(g,sythis).toughness),(4,4))

    def test_animated_copy_retains_original_copiable_definition(self):
        g=self.game((STAR,BOON,HAUNT,"Parallel Lives","One Charm"))
        star=self.put(g,STAR)
        for n in (BOON,HAUNT,"Parallel Lives"):
            self.put(g,n)
        charm=self.put(g,"One Charm")
        copies=g.create_copies(charm,1,star)
        g.resolve_stack()
        self.assertTrue(all(g.state.definition(i).types==("Enchantment",) for i in copies))
        self.assertTrue(all(i in battlefield_characteristics(g) for i in copies))
        g.move_card(star,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertTrue(all(i not in battlefield_characteristics(g) for i in copies))

    def test_starfield_upkeep_returns_enchantment_with_attachment(self):
        g=self.game((STAR,"Utopia Sprawl","Forest"))
        self.put(g,STAR)
        land=self.put(g,"Forest")
        aura=self.put(g,"Utopia Sprawl",dest=Zone.GRAVEYARD)
        g._pilot=DevelopmentPilot()
        g.enter_phase(Phase.UPKEEP)
        self.assertEqual(g.state.permanents[aura].attached_to,land)
        self.assertIn(g.state.permanents[aura].chosen_color,"WUBRG")
        self.assertTrue(any(e["kind"]=="return_graveyard_battlefield" for e in g.events))

    def test_starfield_upkeep_can_decline_and_aura_without_host_stays(self):
        class Decline(DevelopmentPilot):
            def accept_trigger(self,game,item): return False
        for pilot in (DevelopmentPilot(),Decline()):
            g=self.game((STAR,"Utopia Sprawl"))
            self.put(g,STAR)
            aura=self.put(g,"Utopia Sprawl",dest=Zone.GRAVEYARD)
            g._pilot=pilot
            g.enter_phase(Phase.UPKEEP)
            self.assertIn(aura,g.state.zones[Zone.GRAVEYARD])
            self.assertTrue(any(e["kind"]=="trigger_target" for e in g.events))
            self.assertIsNone(g.state.outcome)

    def test_boon_counters_double_and_buff_dynamic_creatures(self):
        g=self.game((BOON,"Doubling Season","Spirit","One Charm"))
        doubler=self.put(g,"Doubling Season")
        spirit=self.put(g,"Spirit")
        boon=self.find(g,BOON)
        g.move_card(boon,Zone.HAND,Zone.BATTLEFIELD);g.resolve_stack()
        self.assertEqual(g.state.permanents[boon].named_counters,{"blessing":2})
        self.assertEqual(self.stats(g,spirit).power,3)
        charm=self.find(g,"One Charm")
        g.move_card(charm,Zone.HAND,Zone.BATTLEFIELD);g.resolve_stack()
        self.assertEqual(g.state.permanents[boon].named_counters,{"blessing":4})
        self.assertEqual(self.stats(g,spirit).power,5)
        g.move_card(boon,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertEqual(self.stats(g,spirit).power,1)
        g.move_card(boon,Zone.GRAVEYARD,Zone.BATTLEFIELD);g.resolve_stack()
        self.assertEqual(g.state.permanents[boon].named_counters,{"blessing":2})

    def test_boon_copy_counters_not_copied_and_own_etbs_trigger(self):
        g=self.game((BOON,"Spirit"))
        boon=self.put(g,BOON)
        spirit=self.put(g,"Spirit")
        g.add_named_counters(boon,"blessing",3)
        copy,=g.create_copies(boon,1,boon);g.resolve_stack()
        self.assertEqual(g.state.permanents[boon].named_counters,{"blessing":4})
        self.assertEqual(g.state.permanents[copy].named_counters,{"blessing":1})
        self.assertEqual(self.stats(g,spirit).power,6)

    def test_hallowed_spirits_scale_with_all_spirits_and_copy_keeps_cda(self):
        g=self.game((HAUNT,"Parallel Lives","One Charm","Spirit"))
        haunt=self.put(g,HAUNT)
        self.put(g,"Parallel Lives")
        spirit=self.put(g,"Spirit")
        charm=self.find(g,"One Charm")
        g.state.mana_pool=mana("G")
        g.execute(next(a for a in g.legal_actions() if a.instance_id==charm))
        tokens=tuple(i for i in g.state.permanents if g.state.cards[i].is_token)
        self.assertEqual(len(tokens),2)
        self.assertTrue(all(self.stats(g,i).power==3 for i in tokens))
        new=g.create_copies(tokens[0],1,haunt);g.resolve_stack()
        self.assertEqual(len(new),2)
        self.assertTrue(all(self.stats(g,i).power==5 for i in (*tokens,*new)))
        g.move_card(spirit,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertEqual(self.stats(g,tokens[0]).power,4)

    def test_hallowed_threshold_keyword_changes_with_board_state(self):
        g=self.game((HAUNT,STAR,BOON,"Parallel Lives","One Charm","Song of the Worldsoul",
                     "Enchantress's Presence"),extra=("Spirit",))
        for n in (HAUNT,STAR,BOON,"Parallel Lives","One Charm","Song of the Worldsoul","Enchantress's Presence"):
            self.put(g,n)
        spirit=self.put(g,"Spirit",Zone.LIBRARY)
        self.assertEqual(self.stats(g,spirit).keywords,frozenset({"flying","vigilance"}))
        g.move_card(self.find(g,"One Charm",Zone.BATTLEFIELD),Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertFalse(self.stats(g,spirit).keywords)


    def test_populate_can_choose_animated_noncreature_token(self):
        g=self.game((STAR,BOON,HAUNT,"Enchantress's Presence","One Charm"))
        star=self.put(g,STAR)
        for n in (BOON,HAUNT,"Enchantress's Presence"):
            self.put(g,n)
        base=self.put(g,"One Charm")
        token,=g.create_copies(base,1,star)
        g.resolve_stack()
        self.assertIn(token,battlefield_characteristics(g))
        g._populate(star)
        g.resolve_stack()
        copies=[i for i in g.state.permanents if g.state.cards[i].is_token]
        self.assertEqual(len(copies),2)
        self.assertTrue(all(g.state.definition(i).types==("Enchantment",) for i in copies))

    def test_boon_anthem_prevents_animated_zero_toughness_death(self):
        g=self.game((STAR,BOON,HAUNT,"Enchantress's Presence"))
        for n in (STAR,BOON,HAUNT,"Enchantress's Presence"):
            self.put(g,n)
        boon=self.find(g,BOON,Zone.BATTLEFIELD)
        g.add_named_counters(boon,"blessing",1)
        token,=g.create_tokens(TokenSpec("Charm",("Enchantment",)),1,boon)
        g.resolve_stack()
        self.assertIn(token,g.state.permanents)
        self.assertEqual(self.stats(g,token).toughness,2)

    def test_activated_target_loses_object_version_before_upkeep_resolution(self):
        g=self.game((STAR,"One Charm"))
        self.put(g,STAR)
        charm=self.put(g,"One Charm",dest=Zone.GRAVEYARD)
        # Discover the upkeep ability, but do not resolve it yet.
        from commander_simulator.events import RulesEvent
        g._queue_triggers(RulesEvent("upkeep",tuple(g.state.permanents)))
        self.assertEqual(g.stack[-1].target_id,charm)
        g.state.move(charm,Zone.GRAVEYARD,Zone.HAND)
        g.state.move(charm,Zone.HAND,Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertIn(charm,g.state.zones[Zone.GRAVEYARD])
        self.assertTrue(any(e["kind"]=="trigger_fizzled" for e in g.events))
