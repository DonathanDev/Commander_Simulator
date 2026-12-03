"""Static and duration protection, Equipment, and sacrifice-cost tutors."""
import unittest

from commander_simulator.behaviors import Behavior, TriggerSpec
from commander_simulator.cards import CardCatalog, CardDefinition, Coverage
from commander_simulator.characteristics import battlefield_characteristics, battlefield_keywords
from commander_simulator.curated import reviewed_behaviors
from commander_simulator.deck import Deck
from commander_simulator.engine import Game
from commander_simulator.events import StackItem
from commander_simulator.game_state import Phase, Zone
from commander_simulator.mana import mana
from commander_simulator.pilot import DevelopmentPilot

AURAMANCY = "Greater Auramancy"
GROVE = "Sterling Grove"
POSITION = "Privileged Position"
HEROIC = "Heroic Intervention"
GREAVES = "Lightning Greaves"
SPINNER = "Destiny Spinner"
GROWTH = "Wild Growth"
SPRAWL = "Utopia Sprawl"
HELV = "Battle at the Helvault"
WIPE = "Cacophony Unleashed"
CAPTAIN = "Captain"
PRESENCE = "Enchantress's Presence"
MYSTIC = "Starfield Mystic"
CREATURE = "Test Creature"
CREATURE2 = "Test Creature 2"
OBSERVER = "Departure Observer"


class TutorPilot(DevelopmentPilot):
    def __init__(self, selection=PRESENCE):
        self.selection = selection
        self.observed = []

    def choose_tutor_enchantment(self, game, source, candidates):
        self.observed.append(tuple(candidates))
        if self.selection is None:
            return None
        return next(i for i in candidates if game.state.definition(i).name==self.selection)


class ProtectionTests(unittest.TestCase):
    def game(self, opening, extra=(), *, pilot=None):
        data = {
            "Forest": (("Land",), None, "G", ("Forest",), (), None),
            "Plains": (("Land",), None, "W", ("Plains",), (), None),
            AURAMANCY: (("Enchantment",), "{1}{W}", "W", (), (), None),
            GROVE: (("Enchantment",), "{G}{W}", "GW", (), (), None),
            POSITION: (("Enchantment",), "{2}{G/W}{G/W}{G/W}", "GW", (), (), None),
            HEROIC: (("Instant",), "{1}{G}", "G", (), (), None),
            GREAVES: (("Artifact",), "{2}", "", ("Equipment",), (), None),
            SPINNER: (("Enchantment","Creature"), "{1}{G}", "G", ("Human",), (), ("2","3")),
            GROWTH: (("Enchantment",), "{G}", "G", ("Aura",), (), None),
            SPRAWL: (("Enchantment",), "{G}", "G", ("Aura",), (), None),
            HELV: (("Enchantment",), "{4}{W}{W}", "W", ("Saga",), (), None),
            WIPE: (("Enchantment",), "{5}{B}{B}", "B", (), (), None),
            CREATURE: (("Creature",), "{2}", "", (), (), ("3","3")),
            CREATURE2: (("Creature",), "{2}", "", (), (), ("2","2")),
            PRESENCE: (("Enchantment",), "{2}{G}", "G", (), (), None),
            MYSTIC: (("Creature",), "{1}{W}", "W", (), (), ("2","2")),
            OBSERVER: (("Creature",), "{1}", "", (), (), ("2","2")),
            CAPTAIN: (("Creature",), "{5}", "WBG", (), ("Legendary",), ("3","3")),
            "Nyxborn Behemoth": (("Enchantment","Creature"), "{10}{G}{G}", "G", ("Beast",), (), ("10","10")),
            "Sanctum Weaver": (("Enchantment","Creature"), "{1}{G}", "G", ("Druid",), (), ("0","2")),
            "Test Artifact": (("Artifact",), "{1}", "", (), (), None),
        }
        handlers=reviewed_behaviors(tuple("WBG"))
        handlers.update({CREATURE:Behavior(),CREATURE2:Behavior(),CAPTAIN:Behavior(),"Test Artifact":Behavior(),
                         OBSERVER:Behavior(triggers=(TriggerSpec("graveyard_from_battlefield","draw","Enchantment"),))})
        defs=[]
        for n,(types,cost,colors,subs,supers,pt) in data.items():
            defs.append(CardDefinition(n,n,cost,types,tuple(colors),(),"protection-fixture",
                         Coverage.SUPPORTED, colors=tuple(colors), subtypes=subs, supertypes=supers,
                         power=pt[0] if pt else None,toughness=pt[1] if pt else None,
                         layout="saga" if "Saga" in subs else "normal"))
        main=tuple(opening)+("Forest",)*(7-len(opening))+tuple(extra)
        main+=("Forest",)*(99-len(main))
        g=Game(Deck(main,(CAPTAIN,),()),CardCatalog(tuple(defs)),handlers,11,
               fixed_order=main,combat=True)
        g.state.turn=4
        g._pilot=pilot or DevelopmentPilot()
        g.enter_phase(Phase.MAIN1)
        return g

    def find(self,g,name,zone=Zone.HAND):
        return next(i for i in g.state.zones[zone] if g.state.definition(i).name==name)

    def put(self,g,name,dest=Zone.BATTLEFIELD,source=Zone.HAND,**kwargs):
        i=self.find(g,name,source)
        g.state.move(i,source,dest,**kwargs)
        return i

    def cast(self,g,name,pool):
        i=self.find(g,name)
        g.state.mana_pool=pool
        g.execute(next(a for a in g.legal_actions() if a.kind=="cast" and a.instance_id==i),
                  pilot=g._pilot)
        return i

    def activate(self,g,source,target=None,pool=mana()):
        g.state.mana_pool=pool
        action=next(a for a in g.legal_actions() if a.kind=="activate"
                    and a.instance_id==source and a.target_id==target)
        g.execute(action,pilot=g._pilot)
        return action

    def assert_shroud(self,g,i):
        self.assertIn("shroud",battlefield_keywords(g)[i])
        self.assertFalse(g.can_target(i))
        self.assertFalse(g.can_target(i,by_opponent=True))

    def assert_hexproof(self,g,i):
        self.assertIn("hexproof",battlefield_keywords(g)[i])
        self.assertTrue(g.can_target(i))
        self.assertFalse(g.can_target(i,by_opponent=True))

    def test_auramancy_grants_shroud_to_other_enchantments_only(self):
        g=self.game((AURAMANCY,PRESENCE,CREATURE,"Forest"))
        aura=self.put(g,AURAMANCY)
        presence=self.put(g,PRESENCE)
        creature=self.put(g,CREATURE)
        land=self.put(g,"Forest")
        self.assert_shroud(g,presence)
        for i in (aura,creature,land):
            self.assertTrue(g.can_target(i))
            self.assertTrue(g.can_target(i,by_opponent=True))
        g.move_card(aura,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertTrue(g.can_target(presence,by_opponent=True))

    def test_mutual_shroud_and_dynamic_departure(self):
        g=self.game((AURAMANCY,GROVE,PRESENCE))
        auramancy=self.put(g,AURAMANCY)
        grove=self.put(g,GROVE)
        presence=self.put(g,PRESENCE)
        for i in (auramancy,grove,presence):
            self.assert_shroud(g,i)
        # Sacrifice/removal does not target; shroud does not stop it.
        g.move_card(grove,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertTrue(g.can_target(auramancy))
        self.assert_shroud(g,presence)

    def test_privileged_position_hexproof_other_permanents_not_self(self):
        g=self.game((POSITION,CREATURE,"Forest",PRESENCE,"Test Artifact"))
        position=self.put(g,POSITION)
        for name in (CREATURE,"Forest",PRESENCE,"Test Artifact"):
            i=self.put(g,name)
            self.assert_hexproof(g,i)
        self.assertNotIn("hexproof",battlefield_keywords(g)[position])
        self.assertTrue(g.can_target(position,by_opponent=True))
        copy,=g.create_copies(position,1,position)
        self.assert_hexproof(g,position)
        self.assert_hexproof(g,copy)
        g.move_card(copy,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertTrue(g.can_target(position,by_opponent=True))
        self.assertIsNone(g.state.outcome)

    def test_auramancy_grants_shroud_to_animated_enchanted_land_dynamically(self):
        g=self.game((AURAMANCY,SPINNER,"Forest",GROWTH))
        aura=self.put(g,AURAMANCY)
        spinner=self.put(g,SPINNER)
        land=self.put(g,"Forest")
        growth=self.put(g,GROWTH,attached_to=land,attached_to_version=g.state.zone_versions[land])
        self.assertTrue(g.can_target(land))
        self.activate(g,spinner,land,mana("G","G","G","G"))
        self.assert_shroud(g,land)
        self.assertIn("shroud",battlefield_characteristics(g)[land].keywords)
        g.move_card(growth,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertTrue(g.can_target(land))
        self.assertTrue(g.can_target(land,by_opponent=True))
        self.assertIn(aura,g.state.permanents)

    def test_shroud_blocks_aura_cast_but_noncast_attachment_is_not_a_target(self):
        g=self.game((AURAMANCY,SPINNER,"Forest",GROWTH,SPRAWL))
        self.put(g,AURAMANCY)
        spinner=self.put(g,SPINNER)
        land=self.put(g,"Forest")
        self.put(g,GROWTH,attached_to=land,attached_to_version=g.state.zone_versions[land])
        self.activate(g,spinner,land,mana("G","G","G","G"))
        self.assert_shroud(g,land)
        sprawl=self.find(g,SPRAWL)
        g.state.mana_pool=mana("G")
        self.assertFalse(any(a.kind=="cast" and a.instance_id==sprawl for a in g.legal_actions()))
        g.state.move(sprawl,Zone.HAND,Zone.GRAVEYARD)
        g.move_card(sprawl,Zone.GRAVEYARD,Zone.BATTLEFIELD)
        g.resolve_stack()
        self.assertIn(sprawl,g.state.permanents)
        self.assertEqual(g.state.permanents[sprawl].attached_to,land)

    def test_hexproof_does_not_block_own_aura_target(self):
        g=self.game((POSITION,GROWTH,"Forest"))
        self.put(g,POSITION)
        land=self.put(g,"Forest")
        self.assert_hexproof(g,land)
        growth=self.cast(g,GROWTH,mana("G"))
        self.assertEqual(g.state.permanents[growth].attached_to,land)

    def test_helvault_cannot_target_shrouded_but_can_target_hexproof_permanent(self):
        class Chooser(DevelopmentPilot):
            def __init__(self):
                self.candidates=()
            def choose_linked_exile_target(self,game,item,candidates):
                self.candidates=tuple(candidates)
                return next(i for i in candidates if game.state.definition(i).name==CREATURE)
        p=Chooser()
        g=self.game((AURAMANCY,POSITION,PRESENCE,CREATURE,HELV),pilot=p)
        self.put(g,AURAMANCY)
        self.put(g,POSITION)
        presence=self.put(g,PRESENCE)
        creature=self.put(g,CREATURE)
        self.assert_shroud(g,presence)
        self.assert_hexproof(g,creature)
        vault=self.find(g,HELV)
        g.move_card(vault,Zone.HAND,Zone.BATTLEFIELD)
        g.resolve_stack()
        self.assertNotIn(presence,p.candidates)
        self.assertIn(creature,p.candidates)
        self.assertIn(creature,g.state.zones[Zone.EXILE])
        self.assertIn(presence,g.state.permanents)

    def test_spinner_cannot_target_shrouded_land_again(self):
        g=self.game((AURAMANCY,SPINNER,GROWTH,"Forest","Plains"))
        self.put(g,AURAMANCY)
        spinner=self.put(g,SPINNER)
        forest=self.put(g,"Forest")
        plains=self.put(g,"Plains")
        self.put(g,GROWTH,attached_to=forest,attached_to_version=g.state.zone_versions[forest])
        self.activate(g,spinner,forest,mana("G","G","G","G"))
        g.state.mana_pool=mana("G","G","G","G")
        acts=[a for a in g.legal_actions() if a.kind=="activate" and a.instance_id==spinner]
        self.assertNotIn(forest,{a.target_id for a in acts})
        self.assertIn(plains,{a.target_id for a in acts})

    def test_helvault_target_gains_shroud_before_resolution(self):
        class Choose(DevelopmentPilot):
            def choose_linked_exile_target(self,game,item,candidates):
                return next(i for i in candidates if game.state.definition(i).name==PRESENCE)
        g=self.game((HELV,PRESENCE,AURAMANCY),pilot=Choose())
        presence=self.put(g,PRESENCE)
        vault=self.find(g,HELV)
        g.move_card(vault,Zone.HAND,Zone.BATTLEFIELD)
        self.assertEqual(g.stack[-1].target_id,presence)
        self.put(g,AURAMANCY)
        self.assert_shroud(g,presence)
        g.resolve_stack()
        self.assertIn(presence,g.state.permanents)
        self.assertFalse(g.linked_exiles)
        self.assertTrue(any(e["kind"]=="trigger_fizzled" for e in g.events))

    def test_aura_target_gains_shroud_before_spell_resolves(self):
        g=self.game((AURAMANCY,SPINNER,GROWTH,SPRAWL,"Forest"))
        spinner=self.put(g,SPINNER)
        forest=self.put(g,"Forest")
        self.put(g,GROWTH,attached_to=forest,attached_to_version=g.state.zone_versions[forest])
        self.activate(g,spinner,forest,mana("G","G","G","G"))
        # Existing enchanted creature gains shroud while the Aura spell waits.
        sprawl=self.find(g,SPRAWL)
        g.state.move(sprawl,Zone.HAND,Zone.RESOLVING)
        g.stack.append(StackItem(99,"spell",sprawl,sprawl,
                                 target_id=forest,target_version=g.state.zone_versions[forest],
                                 source_version=g.state.zone_versions[sprawl],chosen_color="G"))
        self.put(g,AURAMANCY)
        self.assert_shroud(g,forest)
        g.resolve_stack()
        self.assertIn(sprawl,g.state.zones[Zone.GRAVEYARD])
        self.assertTrue(any(e["kind"]=="aura_fizzled" for e in g.events))

    def test_greaves_targeting_haste_and_removal_are_dynamic(self):
        g=self.game((GREAVES,CREATURE,CREATURE2,"Forest"))
        greaves=self.put(g,GREAVES)
        first=self.put(g,CREATURE)
        second=self.put(g,CREATURE2)
        land=self.put(g,"Forest")
        self.assertFalse(any("haste" in battlefield_keywords(g)[i] for i in (first,second)))
        targets={a.target_id for a in g.legal_actions() if a.kind=="activate" and a.instance_id==greaves}
        self.assertEqual(targets,{first,second})
        self.assertNotIn(land,targets)
        self.activate(g,greaves,first)
        self.assert_shroud(g,first)
        self.assertIn("haste",battlefield_characteristics(g)[first].keywords)
        self.assertEqual(g.state.permanents[greaves].attached_to,first)
        # Greaves itself is not protected and cannot target its current wearer.
        self.assertTrue(g.can_target(greaves))
        self.assertNotIn(first,{a.target_id for a in g.legal_actions()
                               if a.kind=="activate" and a.instance_id==greaves})
        self.activate(g,greaves,second)
        self.assertTrue(g.can_target(first))
        self.assertNotIn("haste",battlefield_keywords(g)[first])
        self.assert_shroud(g,second)
        self.assertIn("haste",battlefield_keywords(g)[second])
        g.enter_phase(Phase.COMBAT)
        self.assertNotIn(first,g.legal_attackers())
        self.assertIn(second,g.legal_attackers())
        g.move_card(greaves,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertNotIn("haste",battlefield_keywords(g)[second])
        self.assertTrue(g.can_target(second))

    def test_greaves_haste_makes_summoning_sick_mana_creature_available(self):
        g=self.game((GREAVES,"Sanctum Weaver",CREATURE))
        greaves=self.put(g,GREAVES)
        weaver=self.put(g,"Sanctum Weaver")
        creature=self.put(g,CREATURE)
        self.assertFalse(next(s for s in g.sources() if s.source_id==weaver).available)
        self.activate(g,greaves,weaver)
        self.assertTrue(next(s for s in g.sources() if s.source_id==weaver).available)
        self.activate(g,greaves,creature)
        self.assertFalse(next(s for s in g.sources() if s.source_id==weaver).available)

    def test_greaves_remains_unattached_when_wearer_leaves_and_reenters(self):
        g=self.game((GREAVES,CREATURE))
        greaves=self.put(g,GREAVES)
        target=self.put(g,CREATURE)
        self.activate(g,greaves,target)
        g.move_card(target,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertIn(greaves,g.state.permanents)
        self.assertIsNone(g.state.permanents[greaves].attached_to)
        g.move_card(target,Zone.GRAVEYARD,Zone.BATTLEFIELD)
        g.resolve_stack()
        self.assertTrue(g.can_target(target))
        self.assertNotIn("haste",battlefield_keywords(g)[target])
        self.assertIsNone(g.state.permanents[greaves].attached_to)

    def test_greaves_may_target_hexproof_but_not_shrouded_creature(self):
        g=self.game((GREAVES,CREATURE,SPINNER,AURAMANCY,POSITION))
        greaves=self.put(g,GREAVES)
        protected=self.put(g,CREATURE)
        spinner=self.put(g,SPINNER)
        self.put(g,AURAMANCY)
        self.put(g,POSITION)
        self.assert_hexproof(g,protected)
        self.assert_shroud(g,spinner)
        self.assertEqual({a.target_id for a in g.legal_actions() if a.kind=="activate" and a.instance_id==greaves},
                         {protected})

    def test_greaves_does_not_remain_attached_to_land_after_animation_expires(self):
        g=self.game((GREAVES,SPINNER,"Forest"))
        greaves=self.put(g,GREAVES)
        spinner=self.put(g,SPINNER)
        land=self.put(g,"Forest")
        self.activate(g,spinner,land,mana("G","G","G","G"))
        self.activate(g,greaves,land)
        self.assert_shroud(g,land)
        g.enter_phase(Phase.CLEANUP)
        g._cleanup_effects()
        g._priority_boundary()
        self.assertNotIn(land,battlefield_characteristics(g))
        self.assertTrue(g.can_target(land))
        self.assertIsNone(g.state.permanents[greaves].attached_to)

    def test_equip_target_gains_shroud_while_ability_waits(self):
        g=self.game((GREAVES,SPINNER,AURAMANCY))
        greaves=self.put(g,GREAVES)
        spinner=self.put(g,SPINNER)
        g.stack.append(StackItem(99,"activation",greaves,greaves,event="equip",
                                 target_id=spinner,target_version=g.state.zone_versions[spinner],
                                 source_version=g.state.zone_versions[greaves]))
        self.put(g,AURAMANCY)
        self.assert_shroud(g,spinner)
        g.resolve_stack()
        self.assertIsNone(g.state.permanents[greaves].attached_to)

    def test_equip_cannot_attach_new_source_object_after_zone_change(self):
        g=self.game((GREAVES,CREATURE))
        greaves=self.put(g,GREAVES)
        target=self.put(g,CREATURE)
        g.stack.append(StackItem(99,"activation",greaves,greaves,event="equip",
                                 target_id=target,target_version=g.state.zone_versions[target],
                                 source_version=g.state.zone_versions[greaves]))
        g.move_card(greaves,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        g.move_card(greaves,Zone.GRAVEYARD,Zone.BATTLEFIELD)
        g.resolve_stack()
        self.assertIsNone(g.state.permanents[greaves].attached_to)
        self.assertTrue(g.can_target(target))
        self.assertNotIn("haste",battlefield_keywords(g)[target])

    def test_heroic_intervention_snapshots_all_permanents_and_expires(self):
        g=self.game((HEROIC,CREATURE,"Forest","Test Artifact",PRESENCE,CREATURE2))
        early=[self.put(g,n) for n in (CREATURE,"Forest","Test Artifact",PRESENCE)]
        self.cast(g,HEROIC,mana("G","G"))
        for i in early:
            self.assert_hexproof(g,i)
            self.assertIn("indestructible",battlefield_keywords(g)[i])
        late=self.put(g,CREATURE2)
        self.assertNotIn("hexproof",battlefield_keywords(g)[late])
        self.assertNotIn("indestructible",battlefield_keywords(g)[late])
        g.enter_phase(Phase.CLEANUP)
        g._cleanup_effects()
        for i in early:
            self.assertTrue(g.can_target(i,by_opponent=True))
            self.assertNotIn("indestructible",battlefield_keywords(g)[i])

    def test_heroic_protects_against_wipe_but_not_zero_toughness(self):
        g=self.game((HEROIC,WIPE,CREATURE,CREATURE2))
        protected=self.put(g,CREATURE)
        self.cast(g,HEROIC,mana("G","G"))
        late=self.put(g,CREATURE2)
        self.cast(g,WIPE,mana("B","B","G","G","G","G","G"))
        self.assertIn(protected,g.state.permanents)
        self.assertIn(late,g.state.zones[Zone.GRAVEYARD])
        g.add_counters(protected,minus=3)
        g.resolve_stack()
        self.assertIn(protected,g.state.zones[Zone.GRAVEYARD])

    def test_heroic_does_not_stop_sacrifice_or_protect_returned_object(self):
        g=self.game((HEROIC,"Nyxborn Behemoth",PRESENCE))
        beast=self.put(g,"Nyxborn Behemoth")
        victim=self.put(g,PRESENCE)
        self.cast(g,HEROIC,mana("G","G"))
        self.assertIn("indestructible",battlefield_keywords(g)[victim])
        g.state.mana_pool=mana("G","G")
        g.execute(next(a for a in g.legal_actions() if a.instance_id==beast and a.kind=="activate"
                       and a.sacrifice_id==victim),pilot=g._pilot)
        self.assertIn(victim,g.state.zones[Zone.GRAVEYARD])
        g.move_card(victim,Zone.GRAVEYARD,Zone.BATTLEFIELD)
        g.resolve_stack()
        self.assertTrue(g.can_target(victim,by_opponent=True))
        self.assertNotIn("indestructible",battlefield_keywords(g)[victim])

    def test_grove_sacrifice_is_not_target_and_cost_triggers_before_tutor(self):
        pilot=TutorPilot()
        g=self.game((GROVE,AURAMANCY,MYSTIC,OBSERVER),extra=("Plains",PRESENCE),pilot=pilot)
        grove=self.put(g,GROVE)
        aura=self.put(g,AURAMANCY)
        mystic=self.put(g,MYSTIC)
        self.put(g,OBSERVER)
        self.assert_shroud(g,grove)
        self.assert_shroud(g,aura)
        old_top=g.state.zones[Zone.LIBRARY][0]
        selected=self.find(g,PRESENCE,Zone.LIBRARY)
        action=self.activate(g,grove,pool=mana("G"))
        self.assertIsNone(action.target_id)
        self.assertIn(grove,g.state.zones[Zone.GRAVEYARD])
        self.assertIn(old_top,g.state.zones[Zone.HAND])
        self.assertEqual(g.state.zones[Zone.LIBRARY][0],selected)
        self.assertEqual(g.state.permanents[mystic].plus_counters,1)
        self.assertEqual(g.state.extra_draws,1)
        self.assertEqual(g.state.mana_spent,1)
        self.assertEqual(pilot.observed,[(selected,)])
        self.assertTrue(g.can_target(aura))

    def test_grove_may_fail_to_find_in_hidden_library_even_with_enchantment(self):
        pilot=TutorPilot(selection=None)
        g=self.game((GROVE,),extra=(PRESENCE,),pilot=pilot)
        grove=self.put(g,GROVE)
        self.activate(g,grove,pool=mana("G"))
        self.assertIn(grove,g.state.zones[Zone.GRAVEYARD])
        self.assertIn(self.find(g,PRESENCE,Zone.LIBRARY),g.state.zones[Zone.LIBRARY])
        self.assertTrue(any(e["kind"]=="shuffle" for e in g.events))
        self.assertIsNone(g.state.outcome)


if __name__=="__main__":
    unittest.main()
