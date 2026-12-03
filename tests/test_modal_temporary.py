"""Landfall modes, temporary animation, cast-conditioned wipe and timing."""
import unittest
from dataclasses import replace

from commander_simulator.behaviors import Behavior, TriggerSpec, EffectSpec
from commander_simulator.cards import CardDefinition, CardCatalog, Coverage
from commander_simulator.characteristics import (
    battlefield_types, battlefield_characteristics, battlefield_supertypes, battlefield_subtypes,
)
from commander_simulator.curated import reviewed_behaviors
from commander_simulator.deck import Deck
from commander_simulator.engine import Game
from commander_simulator.events import StackItem
from commander_simulator.game_state import Phase, Zone
from commander_simulator.mana import mana
from commander_simulator.pilot import DevelopmentPilot

RETREAT = "Felidar Retreat"
CACOPHONY = "Cacophony Unleashed"
SPINNER = "Destiny Spinner"
STARFIELD = "Starfield of Nyx"

class ModePilot(DevelopmentPilot):
    def __init__(self, *modes):
        self.modes = iter(modes)
        self.calls = 0

    def choose_trigger_mode(self, game, item, modes):
        self.calls += 1
        return next(self.modes)


class ModalTemporaryTests(unittest.TestCase):
    def game(self, initial, *, extra=()):
        data = {
            "Forest": (("Land",),None,"G",("Forest",),None),
            "Plains": (("Land",),None,"W",("Plains",),None),
            "Swamp": (("Land",),None,"B",("Swamp",),None),
            RETREAT: (("Enchantment",),"{3}{W}","W",(),None),
            CACOPHONY: (("Enchantment",),"{5}{B}{B}","B",(),None),
            SPINNER: (("Enchantment","Creature"),"{1}{G}","G",("Human",),("2","3")),
            STARFIELD: (("Enchantment",),"{4}{W}","W",(),None),
            "Doubling Season": (("Enchantment",),"{4}{G}","G",(),None),
            "Parallel Lives": (("Enchantment",),"{3}{G}","G",(),None),
            "Enchantress's Presence": (("Enchantment",),"{2}{G}","G",(),None),
            "Eerie Ultimatum": (("Sorcery",),"{W}{W}{B}{B}{B}{G}{G}","WBG",(),None),
            "Creature": (("Creature",),"{1}","W",(),("2","2")),
            "Indestructible": (("Creature",),"{1}","W",(),("2","2")),
            "Other Enchantment": (("Enchantment",),"{1}","",(),None),
            "Other Enchantment 2": (("Enchantment",),"{1}","",(),None),
            "Captain": (("Creature",),"{5}","WBG",(),("3","3")),
        }
        behaviors=reviewed_behaviors(tuple("WBG"))
        behaviors.update({"Creature":Behavior(), "Indestructible":Behavior(indestructible=True),
                          "Other Enchantment":Behavior(), "Other Enchantment 2":Behavior(), "Captain":Behavior()})
        defs=[]
        for n,(t,c,ci,sub,pt) in data.items():
            defs.append(CardDefinition(n,n,c,t,tuple(ci),(),"modal-fixture",Coverage.SUPPORTED,
                           subtypes=sub,power=pt[0] if pt else None,toughness=pt[1] if pt else None))
        main=tuple(initial)+("Forest",)*(7-len(initial))+tuple(extra)
        main+=("Forest",)*(99-len(main))
        g=Game(Deck(main,("Captain",),()),CardCatalog(tuple(defs)),behaviors,19,
               fixed_order=main,combat=True)
        g.state.turn=4
        g.enter_phase(Phase.MAIN1)
        return g

    def find(self,g,n,zone=Zone.HAND):
        return next(i for i in g.state.zones[zone] if g.state.definition(i).name==n)

    def put(self,g,n,dest=Zone.BATTLEFIELD,zone=Zone.HAND):
        i=self.find(g,n,zone);g.state.move(i,zone,dest);return i

    def cast(self,g,n,pool,pilot=None):
        g.state.mana_pool=pool
        i=self.find(g,n)
        g.execute(next(a for a in g.legal_actions() if a.instance_id==i and a.kind=="cast"),pilot=pilot)
        return i

    def animate(self,g,spinner,target,pool=mana("G","G","G","G")):
        g.state.mana_pool=pool
        a=next(a for a in g.legal_actions() if a.kind=="activate" and a.instance_id==spinner and a.target_id==target)
        g.execute(a)

    def stats(self,g,i): return battlefield_characteristics(g)[i]

    def test_landfall_cat_mode_doubles_token_batch(self):
        g=self.game((RETREAT,"Doubling Season","Forest"))
        self.put(g,RETREAT);self.put(g,"Doubling Season")
        pilot=ModePilot(0)
        forest=self.find(g,"Forest")
        g.execute(next(a for a in g.legal_actions() if a.instance_id==forest),pilot=pilot)
        tokens=[i for i in g.state.permanents if g.state.cards[i].is_token]
        self.assertEqual(len(tokens),2)
        self.assertTrue(all(g.state.definition(i).subtypes==("Cat","Beast") for i in tokens))
        self.assertEqual(pilot.calls,1)
        self.assertEqual(g.state.lands_played,1)

    def test_landfall_mode_is_fixed_on_stack_and_affected_set_at_resolution(self):
        g=self.game((RETREAT,"Creature","Indestructible","Forest",SPINNER,"Doubling Season"))
        self.put(g,RETREAT);self.put(g,"Doubling Season")
        first=self.put(g,"Creature")
        g._pilot=ModePilot(1)
        land=self.find(g,"Forest")
        g.move_card(land,Zone.HAND,Zone.BATTLEFIELD)
        self.assertEqual(g.stack[-1].mode_index,1)
        second=self.put(g,"Indestructible")
        g.resolve_stack()
        late=self.put(g,SPINNER)
        for i in (first,second):
            self.assertEqual(g.state.permanents[i].plus_counters,2)
            self.assertIn("vigilance",self.stats(g,i).keywords)
        self.assertEqual(g.state.permanents[late].plus_counters,0)
        self.assertNotIn("vigilance",self.stats(g,late).keywords)
        self.assertEqual(g._pilot.calls,1)
        g.enter_phase(Phase.CLEANUP);g._cleanup_effects()
        self.assertEqual(g.state.permanents[first].plus_counters,2)
        self.assertNotIn("vigilance",self.stats(g,first).keywords)

    def test_simultaneous_lands_get_independent_modes(self):
        g=self.game((RETREAT,"Forest","Plains","Eerie Ultimatum","Creature"))
        self.put(g,RETREAT);self.put(g,"Creature")
        for n in ("Forest","Plains"):
            self.put(g,n,Zone.GRAVEYARD)
        p=ModePilot(1,0)
        self.cast(g,"Eerie Ultimatum",mana("W","W","B","B","B","G","G"),p)
        self.assertEqual(p.calls,2)
        token,=(i for i in g.state.permanents if g.state.cards[i].is_token)
        self.assertEqual(g.state.permanents[token].plus_counters,1)
        self.assertIn("vigilance",self.stats(g,token).keywords)

    def test_vigilance_does_not_carry_across_zone_change(self):
        g=self.game((RETREAT,"Creature","Forest"))
        self.put(g,RETREAT);creature=self.put(g,"Creature")
        g._pilot=ModePilot(1)
        g.move_card(self.find(g,"Forest"),Zone.HAND,Zone.BATTLEFIELD);g.resolve_stack()
        g.move_card(creature,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        g.move_card(creature,Zone.GRAVEYARD,Zone.BATTLEFIELD)
        self.assertNotIn("vigilance",self.stats(g,creature).keywords)
        self.assertEqual(g.state.permanents[creature].plus_counters,0)

    def test_cacophony_cast_wipes_only_destructible_nonenchantment_creatures(self):
        g=self.game((CACOPHONY,"Creature","Indestructible",SPINNER,"Forest"))
        creature=self.put(g,"Creature")
        indestructible=self.put(g,"Indestructible")
        spinner=self.put(g,SPINNER)
        land=self.put(g,"Forest");self.animate(g,spinner,land)
        c=self.cast(g,CACOPHONY,mana("B","B","G","G","G","G","G"))
        self.assertIn(creature,g.state.zones[Zone.GRAVEYARD])
        self.assertIn(land,g.state.zones[Zone.GRAVEYARD])
        self.assertIn(indestructible,g.state.permanents)
        self.assertIn(spinner,g.state.permanents)
        self.assertEqual((self.stats(g,c).power,self.stats(g,c).toughness),(6,6))
        self.assertTrue({"menace","deathtouch"}<=self.stats(g,c).keywords)
        self.assertEqual(battlefield_supertypes(g)[c],("Legendary",))
        self.assertEqual(battlefield_subtypes(g)[c],("Nightmare","God"))
        self.assertEqual(g.state.definition(c).types,("Enchantment",))

    def test_cacophony_noncast_entry_and_copy_do_not_wipe(self):
        g=self.game((CACOPHONY,"Creature"))
        creature=self.put(g,"Creature")
        c=self.put(g,CACOPHONY,Zone.GRAVEYARD)
        g.move_card(c,Zone.GRAVEYARD,Zone.BATTLEFIELD);g.resolve_stack()
        self.assertIn(creature,g.state.permanents)
        copy,=g.create_copies(c,1,c);g.resolve_stack()
        self.assertIn(creature,g.state.permanents)
        self.assertEqual(g.state.definition(copy).supertypes,())
        self.assertEqual(sum(g.state.definition(i).name==CACOPHONY for i in g.state.permanents),1)
        self.assertFalse(any(e["kind"]=="destroy_batch" for e in g.events))

    def test_animation_expires_and_old_cacophony_can_attack_when_reanimated(self):
        g=self.game((CACOPHONY,"Other Enchantment"))
        c=self.find(g,CACOPHONY)
        g.move_card(c,Zone.HAND,Zone.BATTLEFIELD);g.resolve_stack()
        g.enter_phase(Phase.COMBAT);self.assertNotIn(c,g.legal_attackers())
        g.enter_phase(Phase.CLEANUP);g._cleanup_effects()
        self.assertNotIn(c,battlefield_characteristics(g))
        self.assertNotIn("Legendary",battlefield_supertypes(g)[c])
        g.state.turn+=1;g.enter_phase(Phase.MAIN1)
        g.move_card(self.find(g,"Other Enchantment"),Zone.HAND,Zone.BATTLEFIELD);g.resolve_stack()
        g.enter_phase(Phase.COMBAT);self.assertIn(c,g.legal_attackers())

    def test_later_continuous_base_setter_wins_and_static_threshold_not_new_timestamp(self):
        g=self.game((CACOPHONY,STARFIELD,RETREAT,SPINNER,"Other Enchantment","Other Enchantment 2"))
        c=self.find(g,CACOPHONY)
        g.move_card(c,Zone.HAND,Zone.BATTLEFIELD);g.resolve_stack()
        self.assertEqual(self.stats(g,c).power,6)
        self.put(g,STARFIELD);self.put(g,RETREAT);self.put(g,SPINNER);self.put(g,"Other Enchantment")
        self.assertEqual(self.stats(g,c).power,7)
        g.move_card(self.find(g,"Other Enchantment 2"),Zone.HAND,Zone.BATTLEFIELD);g.resolve_stack()
        self.assertEqual(self.stats(g,c).power,6)
        g.enter_phase(Phase.CLEANUP);g._cleanup_effects()
        self.assertEqual(self.stats(g,c).power,7)

    def test_spinner_locks_x_until_reactivation_and_land_stays_land(self):
        g=self.game((SPINNER,"Forest","Other Enchantment","Other Enchantment 2"))
        spinner=self.put(g,SPINNER);land=self.put(g,"Forest")
        self.assertTrue(g.state.permanents[spinner].entered_turn==g.state.turn)
        self.animate(g,spinner,land)
        self.assertEqual(self.stats(g,land).power,1)
        self.assertEqual(set(battlefield_types(g)[land]),{"Land","Creature"})
        self.assertEqual(set(battlefield_subtypes(g)[land]),{"Forest","Elemental"})
        self.assertTrue({"trample","haste"}<=self.stats(g,land).keywords)
        self.put(g,"Other Enchantment")
        self.assertEqual(self.stats(g,land).power,1)
        self.animate(g,spinner,land)
        self.assertEqual(self.stats(g,land).power,2)
        g.enter_phase(Phase.COMBAT);self.assertIn(land,g.legal_attackers())
        g.enter_phase(Phase.CLEANUP);g._cleanup_effects()
        self.assertEqual(battlefield_types(g)[land],("Land",))

    def test_spinner_does_not_untap_land_used_to_pay(self):
        g=self.game((SPINNER,"Forest"))
        spinner=self.put(g,SPINNER);land=self.put(g,"Forest")
        self.animate(g,spinner,land,mana("G","G","G"))
        self.assertTrue(g.state.permanents[land].tapped)
        g.enter_phase(Phase.COMBAT);self.assertNotIn(land,g.legal_attackers())

    def test_spinner_survives_source_departure_and_zero_x_dies(self):
        g=self.game((SPINNER,"Forest"))
        spinner=self.put(g,SPINNER);land=self.put(g,"Forest")
        item=StackItem(0,"activation",spinner,spinner,event="animate_land",target_id=land,
                       target_version=g.state.zone_versions[land])
        g.state.move(spinner,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        g.stack.append(item);g.resolve_stack()
        self.assertIn(land,g.state.zones[Zone.GRAVEYARD])
        self.assertTrue(any(e["kind"]=="dies" and e["instance_id"]==land for e in g.events))

    def test_spinner_fizzles_when_target_changes_zone(self):
        g=self.game((SPINNER,"Forest"))
        spinner=self.put(g,SPINNER);land=self.put(g,"Forest")
        item=StackItem(0,"activation",spinner,spinner,event="animate_land",target_id=land,
                       target_version=g.state.zone_versions[land])
        g.state.move(land,Zone.BATTLEFIELD,Zone.HAND);g.state.move(land,Zone.HAND,Zone.BATTLEFIELD)
        g.stack.append(item);g.resolve_stack()
        self.assertNotIn(land,battlefield_characteristics(g))
        self.assertTrue(any(e["kind"]=="ability_fizzled" for e in g.events))

    def test_spinner_counter_protection_only_while_on_battlefield(self):
        g=self.game((SPINNER,"Creature","Eerie Ultimatum"))
        spinner=self.put(g,SPINNER,Zone.RESOLVING)
        self.assertFalse(g.spell_is_uncounterable(spinner))
        g.state.move(spinner,Zone.RESOLVING,Zone.BATTLEFIELD)
        creature=self.put(g,"Creature",Zone.RESOLVING)
        spell=self.put(g,"Eerie Ultimatum",Zone.RESOLVING)
        self.assertTrue(g.spell_is_uncounterable(creature))
        self.assertFalse(g.spell_is_uncounterable(spell))
        g.state.move(spinner,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertFalse(g.spell_is_uncounterable(creature))


    def test_spinner_alternative_payment_can_preserve_target(self):
        g=self.game((SPINNER,"Forest","Forest"))
        spinner=self.put(g,SPINNER);land=self.put(g,"Forest");other=self.put(g,"Forest")
        g.state.mana_pool=mana("G","G","G")
        actions=[a for a in g.legal_actions() if a.kind=="activate" and a.target_id==land]
        self.assertEqual(len(actions),2)
        a=next(a for a in actions if all(p.source_id!=land for p in a.payment.activations))
        g.execute(a)
        self.assertFalse(g.state.permanents[land].tapped)
        self.assertTrue(g.state.permanents[other].tapped)

    def test_invalid_modal_choice_is_rejected(self):
        g=self.game((RETREAT,"Forest"))
        self.put(g,RETREAT)
        g._pilot=ModePilot(2)
        with self.assertRaisesRegex(ValueError,"Invalid trigger mode choice"):
            g.move_card(self.find(g,"Forest"),Zone.HAND,Zone.BATTLEFIELD)
