"""Phase triggers, tutor, conditional recovery and targeted activation regressions."""
import unittest
from dataclasses import replace

from commander_simulator.behaviors import Behavior, TokenSpec
from commander_simulator.cards import CardCatalog, CardDefinition, Coverage
from commander_simulator.curated import reviewed_behaviors
from commander_simulator.deck import Deck
from commander_simulator.engine import Game
from commander_simulator.game_state import Phase, Zone
from commander_simulator.pilot import DevelopmentPilot

NYX = "Nyx Weaver"
RIPPLES = "Ripples of Undeath"
HALL = "Hall of Heliod's Generosity"
NEVA = "Neva, Stalked by Nightmares"
DOUBLER = "Doubling Season"
CAPTAIN = "Fixture Captain"

class Choose(DevelopmentPilot):
    def __init__(self, *, tutor=DOUBLER, recover=None, bottom=False):
        self.tutor = tutor
        self.recover = recover
        self.bottom = bottom
        self.recovery_candidates = []

    def choose_tutor_graveyard(self, g, source, candidates):
        return next(i for i in candidates if g.state.definition(i).name == self.tutor)

    def choose_milled_recovery(self, g, source, candidates, life_cost):
        self.recovery_candidates.extend(candidates)
        return next((i for i in candidates if g.state.definition(i).name == self.recover), None)

    def choose_scry_bottom(self, g, top):
        return self.bottom


class GraveyardEngineTests(unittest.TestCase):
    def game(self, initial=(), library=()):
        reviewed = reviewed_behaviors(tuple("WBG"))
        definitions, behaviors = [], {}
        def add(name, types, cost=None, identity=(), subtypes=(), supers=(), behavior=None):
            definitions.append(CardDefinition(name,name,cost,types,tuple(identity),(),
                "synthetic-graveyard-fixture",Coverage.SUPPORTED,subtypes=subtypes,supertypes=supers,
                power="2" if "Creature" in types else None,toughness="3" if "Creature" in types else None))
            behaviors[name] = behavior if behavior is not None else reviewed[name]
        for n,c in (("Forest","G"),("Plains","W"),("Swamp","B")):
            add(n,("Land",),identity=c,subtypes=(n,),supers=("Basic",))
        add(NYX,("Creature","Enchantment"),"{1}{B}{G}","BG")
        add(RIPPLES,("Enchantment",),"{1}{B}","B")
        add(HALL,("Land",),supers=("Legendary",))
        add(NEVA,("Creature",),"{2}{W}{B}","WB",supers=("Legendary",))
        add("Starfield Mystic",("Creature",),"{1}{W}","W")
        add(DOUBLER,("Enchantment",),"{4}{G}","G")
        add("Entomb",("Instant",),"{B}","B")
        add("Sol Ring",("Artifact",),"{1}")
        add(CAPTAIN,("Creature",),"{5}","WBG",behavior=Behavior())
        main = tuple(initial) + ("Forest",)*(7-len(initial)) + tuple(library)
        main += ("Forest",)*(99-len(main))
        g = Game(Deck(main,(CAPTAIN,),()), CardCatalog(tuple(definitions)),behaviors,7,fixed_order=main)
        g.state.turn=3
        g._pilot=Choose()
        return g

    def card(self,g,name,zone=Zone.HAND):
        return next(i for i in g.state.zones[zone] if g.state.definition(i).name==name)

    def put(self,g,name,dest=Zone.BATTLEFIELD):
        i=self.card(g,name)
        g.state.move(i,Zone.HAND,dest)
        return i

    def action(self,g,name,kind):
        return next(a for a in g.legal_actions() if a.kind==kind and g.state.definition(a.instance_id).name==name)

    def test_nyx_upkeep_mill_before_normal_draw(self):
        g=self.game((NYX,), (DOUBLER,"Plains","Swamp"))
        source=self.put(g,NYX)
        expected=g.state.zones[Zone.LIBRARY][:2]
        g.enter_phase(Phase.UPKEEP)
        self.assertEqual(g.state.zones[Zone.GRAVEYARD],expected)
        mills=[e for e in g.events if e["kind"]=="mill"]
        self.assertEqual(len(mills),2)
        self.assertTrue(all(e["source_id"]==source for e in mills))
        g.enter_phase(Phase.DRAW)
        g.draw()
        self.assertIn("Swamp",[g.state.definition(i).name for i in g.state.zones[Zone.HAND]])
        self.assertEqual(g.state.extra_draws,0)

    def test_nyx_mill_short_library_is_not_draw_failure(self):
        g=self.game((NYX,))
        self.put(g,NYX)
        for i in tuple(g.state.zones[Zone.LIBRARY][1:]):
            g.state.move(i,Zone.LIBRARY,Zone.GRAVEYARD)
        g.enter_phase(Phase.UPKEEP)
        self.assertFalse(g.state.zones[Zone.LIBRARY])
        self.assertIsNone(g.state.outcome)
        g.enter_phase(Phase.DRAW)
        g.draw()
        self.assertEqual(g.state.outcome,"deck_out")

    def test_ripples_mandatory_mill_then_optional_recovery(self):
        g=self.game((RIPPLES,"Forest"), (DOUBLER,"Plains","Swamp"))
        self.put(g,RIPPLES)
        land=self.put(g,"Forest")
        ids=tuple(g.state.zones[Zone.LIBRARY][:3])
        g._pilot=Choose(recover="Plains")
        g.enter_phase(Phase.MAIN1)
        self.assertEqual(g._pilot.recovery_candidates,list(ids))
        self.assertIn(ids[1],g.state.zones[Zone.HAND])
        self.assertIn(ids[0],g.state.zones[Zone.GRAVEYARD])
        self.assertIn(ids[2],g.state.zones[Zone.GRAVEYARD])
        self.assertTrue(g.state.permanents[land].tapped)
        self.assertEqual(g.state.life,37)
        self.assertEqual(g.state.mana_spent,1)
        self.assertEqual(g.state.extra_draws,0)
        before=len(g.state.zones[Zone.GRAVEYARD])
        g.enter_phase(Phase.MAIN2)
        self.assertEqual(len(g.state.zones[Zone.GRAVEYARD]),before)

    def test_ripples_no_payment_still_mills(self):
        for life, affordable in ((40,False),(2,True),(40,True)):
            with self.subTest(life=life,affordable=affordable):
                g=self.game((RIPPLES,"Forest"),(DOUBLER,"Plains","Swamp"))
                self.put(g,RIPPLES)
                if affordable:
                    self.put(g,"Forest")
                g.state.life=life
                g._pilot=Choose(recover=None)
                g.enter_phase(Phase.MAIN1)
                self.assertEqual(len(g.state.zones[Zone.GRAVEYARD]),3)
                self.assertEqual(g.state.life,life)
                self.assertEqual(g.state.mana_spent,0)

    def test_ripples_may_pay_last_three_life_and_lose(self):
        g=self.game((RIPPLES,"Forest"), (DOUBLER,"Plains","Swamp"))
        self.put(g,RIPPLES);self.put(g,"Forest")
        g.state.life=3
        g._pilot=Choose(recover="Plains")
        g.enter_phase(Phase.MAIN1)
        self.assertEqual(g.state.outcome,"life_loss")
        self.assertEqual(g.state.life,0)

    def test_ripples_old_graveyard_card_rejected(self):
        class Bad(Choose):
            def choose_milled_recovery(self,g,source,candidates,life_cost):
                return g.state.zones[Zone.GRAVEYARD][0]
        g=self.game((RIPPLES,"Forest",DOUBLER), ("Plains","Swamp","Forest"))
        self.put(g,RIPPLES);self.put(g,"Forest")
        old=self.put(g,DOUBLER,Zone.GRAVEYARD)
        g._pilot=Bad()
        with self.assertRaises(ValueError):
            g.enter_phase(Phase.MAIN1)
        self.assertIn(old,g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(g.state.life,40)
        self.assertEqual(g.state.mana_spent,0)

    def test_entomb_cast_search_shuffle_and_no_draw(self):
        g=self.game(("Entomb","Swamp"),(DOUBLER,"Plains"))
        self.put(g,"Swamp")
        target=self.card(g,DOUBLER,Zone.LIBRARY)
        g.enter_phase(Phase.MAIN1)
        action=self.action(g,"Entomb","cast")
        g.execute(action,pilot=Choose())
        self.assertIn(target,g.state.zones[Zone.GRAVEYARD])
        self.assertIn(action.instance_id,g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(g.state.spells_cast,1)
        self.assertEqual(g.state.extra_draws,0)
        self.assertTrue(any(e["kind"]=="shuffle" for e in g.events))
        self.assertEqual(next(e["selected_id"] for e in g.events if e["kind"]=="search_graveyard"),target)

    def test_entomb_empty_library_shuffles_without_deck_out(self):
        g=self.game(("Entomb","Swamp"))
        self.put(g,"Swamp")
        for i in tuple(g.state.zones[Zone.LIBRARY]):
            g.state.move(i,Zone.LIBRARY,Zone.GRAVEYARD)
        g.enter_phase(Phase.MAIN1)
        g.execute(self.action(g,"Entomb","cast"),pilot=Choose())
        self.assertIsNone(g.state.outcome)
        self.assertTrue(any(e["kind"]=="shuffle" for e in g.events))

    def test_hall_cannot_pay_its_own_tap_cost_and_filters_targets(self):
        g=self.game((HALL,"Plains","Forest",DOUBLER,"Sol Ring"))
        hall=self.put(g,HALL)
        self.put(g,"Plains")
        target=self.put(g,DOUBLER,Zone.GRAVEYARD)
        self.put(g,"Sol Ring",Zone.GRAVEYARD)
        g.enter_phase(Phase.MAIN1)
        self.assertFalse(any(a.kind=="activate" for a in g.legal_actions()))
        self.put(g,"Forest")
        actions=[a for a in g.legal_actions() if a.kind=="activate"]
        self.assertEqual([a.target_id for a in actions],[target])
        self.assertTrue(all(a.source_id!=hall for a in actions[0].payment.activations))
        g.execute(actions[0],pilot=Choose())
        self.assertEqual(g.state.zones[Zone.LIBRARY][0],target)
        self.assertTrue(g.state.permanents[hall].tapped)
        self.assertEqual(g.state.mana_spent,2)
        self.assertEqual(g.state.spells_cast,0)
        self.assertFalse(any(a.kind=="activate" for a in g.legal_actions()))

    def test_nyx_exile_cost_can_be_paid_despite_summoning_sickness(self):
        g=self.game((NYX,"Swamp","Forest","Forest","Sol Ring"))
        nyx=self.put(g,NYX)
        for name in ("Swamp","Forest","Forest"):
            self.put(g,name)
        target=self.put(g,"Sol Ring",Zone.GRAVEYARD)
        g.enter_phase(Phase.MAIN1)
        act=self.action(g,NYX,"activate")
        self.assertEqual(act.target_id,target)
        g.execute(act,pilot=Choose())
        self.assertIn(nyx,g.state.zones[Zone.EXILE])
        self.assertIn(target,g.state.zones[Zone.HAND])
        self.assertEqual(g.state.mana_spent,3)
        self.assertEqual(g.state.spells_cast,0)
        self.assertEqual(g.state.extra_draws,0)
        self.assertLess(next(e["sequence"] for e in g.events if e["kind"]=="activate"),
                        next(e["sequence"] for e in g.events if e["kind"]=="return_graveyard_hand"))

    def test_neva_filters_entrance_target_and_observes_enchantment_death(self):
        g=self.game((NEVA,DOUBLER,"Sol Ring",RIPPLES),("Plains",))
        enchantment=self.put(g,DOUBLER,Zone.GRAVEYARD)
        artifact=self.put(g,"Sol Ring",Zone.GRAVEYARD)
        ripples=self.put(g,RIPPLES)
        neva=self.card(g,NEVA)
        g.enter_phase(Phase.MAIN2)
        g.move_card(neva,Zone.HAND,Zone.BATTLEFIELD)
        g.resolve_stack()
        self.assertIn(enchantment,g.state.zones[Zone.HAND])
        self.assertIn(artifact,g.state.zones[Zone.GRAVEYARD])
        g.move_card(ripples,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertEqual(g.state.permanents[neva].plus_counters,1)
        self.assertTrue(any(e["kind"]=="scry" and e["source_id"]==neva for e in g.events))

    def test_neva_sees_enchantment_token_then_token_ceases(self):
        g=self.game((NEVA,))
        neva=self.put(g,NEVA)
        token=g.create_tokens(TokenSpec("Fixture Token",("Enchantment",)),1,neva)[0]
        g.resolve_stack()
        g.move_card(token,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertIn(token,g.state.ceased_tokens)
        self.assertEqual(g.state.permanents[neva].plus_counters,1)

    def test_neva_simultaneous_departure_still_scries(self):
        g=self.game((NEVA,RIPPLES))
        neva=self.put(g,NEVA); ripples=self.put(g,RIPPLES)
        g._move_to_graveyard_batch((neva,ripples),{neva:"fixture",ripples:"fixture"})
        g._priority_boundary(); g.resolve_stack()
        self.assertIn(neva,g.state.zones[Zone.GRAVEYARD])
        self.assertTrue(any(e["kind"]=="scry" and e["source_id"]==neva for e in g.events))

    def test_stale_target_version_does_not_return_new_object(self):
        g=self.game((NYX,DOUBLER))
        source=self.put(g,NYX); target=self.put(g,DOUBLER,Zone.GRAVEYARD)
        item=replace(g._item("activation",source,source,event="return_graveyard_hand"),
                     target_id=target,target_version=g.state.zone_versions[target])
        g.state.move(target,Zone.GRAVEYARD,Zone.HAND)
        g.state.move(target,Zone.HAND,Zone.GRAVEYARD)
        g.stack.append(item); g.resolve_stack()
        self.assertIn(target,g.state.zones[Zone.GRAVEYARD])
        self.assertTrue(any(e["kind"]=="ability_fizzled" for e in g.events))


    def test_mystic_cost_reduction_and_enchantment_graveyard_counter(self):
        g=self.game(("Starfield Mystic",RIPPLES,"Swamp"))
        mystic=self.put(g,"Starfield Mystic")
        self.put(g,"Swamp")
        g.enter_phase(Phase.MAIN1)
        act=self.action(g,RIPPLES,"cast")
        g.execute(act,pilot=Choose())
        self.assertEqual(g.state.mana_spent,1)
        g.move_card(act.instance_id,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertEqual(g.state.permanents[mystic].plus_counters,1)

    def test_phase_triggers_each_observer_once(self):
        g=self.game((NYX,NYX),("Plains","Swamp","Forest","Forest"))
        first=self.put(g,NYX);second=self.put(g,NYX)
        g.enter_phase(Phase.UPKEEP)
        mills=[e for e in g.events if e["kind"]=="mill"]
        self.assertEqual(len(mills),4)
        self.assertEqual({e["source_id"] for e in mills},{first,second})
