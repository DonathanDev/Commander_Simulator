"""Linked until-source-leaves exile, object versions, and opponent-only removal."""
import unittest

from commander_simulator.behaviors import Behavior, TokenSpec, TriggerSpec
from commander_simulator.cards import CardCatalog, CardDefinition, Coverage
from commander_simulator.curated import reviewed_behaviors
from commander_simulator.deck import Deck
from commander_simulator.engine import Game
from commander_simulator.game_state import Phase, Zone
from commander_simulator.mana import mana
from commander_simulator.pilot import DevelopmentPilot

HELVAULT = "Battle at the Helvault"
BRETAGARD = "Battle for Bretagard"
GRASP = "Grasp of Fate"
CASTOUT = "Cast Out"
COMMANDER = "Anikthea, Hand of Erebos"
PRESENCE = "Enchantress's Presence"
EIDOLON = "Eidolon of Blossoms"
BEHEMOTH = "Nyxborn Behemoth"
TARGET = "Test Creature"
ARTIFACT = "Test Artifact"


class ChoicePilot(DevelopmentPilot):
    """Select own targets by fixture name, recording candidates at placement."""
    def __init__(self, *choices, commander_to_command=True):
        self.choices = iter(choices)
        self.seen = []
        self.commander_to_command = commander_to_command

    def choose_linked_exile_target(self, game, item, candidates):
        self.seen.append((item.source_id, tuple(candidates)))
        name = next(self.choices, None)
        if name is None:
            return None
        return next(i for i in candidates if game.state.definition(i).name == name)

    def choose_commander_zone(self, game, zone):
        return self.commander_to_command


class LinkedExileTests(unittest.TestCase):
    def game(self, opening, *, pilot=None):
        fixtures = {
            "Forest": (("Land",), None, "G", ("Forest",), (), None),
            "Plains": (("Land",), None, "W", ("Plains",), (), None),
            HELVAULT: (("Enchantment",), "{4}{W}{W}", "W", ("Saga",), (), None),
            BRETAGARD: (("Enchantment",), "{1}{G}{W}", "GW", ("Saga",), (), None),
            GRASP: (("Enchantment",), "{1}{W}{W}", "W", (), (), None),
            CASTOUT: (("Enchantment",), "{3}{W}", "W", (), (), None),
            PRESENCE: (("Enchantment",), "{2}{G}", "G", (), (), None),
            EIDOLON: (("Enchantment", "Creature"), "{2}{G}{G}", "G", ("Spirit",), (), ("2","2")),
            BEHEMOTH: (("Enchantment", "Creature"), "{10}{G}{G}", "G", ("Beast",), (), ("10","10")),
            TARGET: (("Creature",), "{2}", "W", (), (), ("2","3")),
            ARTIFACT: (("Artifact",), "{1}", "", (), (), None),
            "Doubling Season": (("Enchantment",), "{4}{G}", "G", (), (), None),
            "Wild Growth": (("Enchantment",), "{G}", "G", ("Aura",), (), None),
            COMMANDER: (("Enchantment","Creature"), "{2}{W}{B}{G}", "WBG", ("Demigod",),
                        ("Legendary",), ("4","4")),
        }
        behavior = reviewed_behaviors(tuple("WBG"))
        behavior[TARGET] = Behavior(copyable=True, triggers=(TriggerSpec("self_enter", "draw"),))
        behavior[ARTIFACT] = Behavior()
        defs = []
        for name, (types, cost, colors, subtypes, supers, pt) in fixtures.items():
            defs.append(CardDefinition(name,name,cost,types,tuple(colors),(),"linked-exile-fixture",
                        Coverage.SUPPORTED, colors=tuple(colors), subtypes=subtypes, supertypes=supers,
                        power=pt[0] if pt else None, toughness=pt[1] if pt else None,
                        layout="saga" if "Saga" in subtypes else "normal"))
        main = tuple(opening) + ("Forest",)*(99-len(opening))
        g = Game(Deck(main,(COMMANDER,),()),CardCatalog(tuple(defs)),behavior,51,
                 fixed_order=main,combat=True)
        g.state.turn=4
        g._pilot=pilot or ChoicePilot()
        g.enter_phase(Phase.MAIN1)
        return g

    def find(self,g,name,zone=Zone.HAND):
        return next(i for i in g.state.zones[zone] if g.state.definition(i).name==name)

    def put(self,g,name, destination=Zone.BATTLEFIELD, source=Zone.HAND, **kwargs):
        i=self.find(g,name,source)
        g.state.move(i,source,destination,**kwargs)
        return i

    def enter(self,g,name,source=Zone.HAND,resolve=True):
        i=self.find(g,name,source)
        g.move_card(i,source,Zone.BATTLEFIELD)
        if resolve:
            g.resolve_stack()
        return i

    def cast(self,g,name,pool,kind="cast"):
        i=self.find(g,name)
        g.state.mana_pool=pool
        g.execute(next(a for a in g.legal_actions() if a.instance_id==i and a.kind==kind),
                  pilot=g._pilot)
        return i

    def next_main(self,g):
        g.state.turn+=1
        g.enter_phase(Phase.MAIN1)

    def links(self,g):
        return {(r.source_id,r.source_version,r.target_id,r.target_version)
                for r in g.linked_exiles}

    def test_target_chosen_at_stack_time_then_own_blink_resets_object_and_etb(self):
        g=self.game((HELVAULT,TARGET),pilot=ChoicePilot(TARGET))
        target=self.put(g,TARGET,tapped=True)
        p=g.state.permanents[target]
        p.plus_counters=2
        p.damage=1
        version=g.state.zone_versions[target]
        vault=self.enter(g,HELVAULT,resolve=False)
        self.assertEqual(g.stack[-1].target_id,target)
        self.assertEqual(g.stack[-1].target_version,version)
        self.assertIn(target,g.state.permanents)
        self.assertEqual(self.links(g),set())
        g.resolve_stack()
        self.assertIn(target,g.state.zones[Zone.EXILE])
        self.assertEqual(self.links(g),{(vault,g.state.zone_versions[vault],target,version+1)})
        # Completion of the third chapter returns this card, not before.
        self.next_main(g)
        self.assertIn(target,g.state.zones[Zone.EXILE])
        self.next_main(g)
        self.assertIn(vault,g.state.zones[Zone.GRAVEYARD])
        self.assertIn(target,g.state.permanents)
        self.assertEqual(g.state.zone_versions[target],version+2)
        self.assertFalse(g.state.permanents[target].tapped)
        self.assertEqual(g.state.permanents[target].plus_counters,0)
        self.assertEqual(g.state.permanents[target].damage,0)
        self.assertEqual(g.state.permanents[target].entered_turn,g.state.turn)
        self.assertEqual(g.state.extra_draws,1)
        self.assertEqual(self.links(g),set())

    def test_target_candidates_exclude_lands_and_all_sagas(self):
        pilot=ChoicePilot(TARGET)
        g=self.game((HELVAULT,BRETAGARD,TARGET,ARTIFACT,"Forest"),pilot=pilot)
        land=self.put(g,"Forest")
        saga=self.enter(g,BRETAGARD)
        target=self.put(g,TARGET)
        art=self.put(g,ARTIFACT)
        vault=self.enter(g,HELVAULT)
        source,candidates=pilot.seen[0]
        self.assertEqual(source,vault)
        token,=(i for i in g.state.permanents if g.state.cards[i].is_token)
        self.assertEqual(set(candidates),{target,art,token})
        self.assertNotIn(saga,candidates)
        self.assertNotIn(land,candidates)
        self.assertNotIn(vault,candidates)

    def test_independent_chapters_can_exile_two_cards_and_return_simultaneously(self):
        g=self.game((HELVAULT,PRESENCE,EIDOLON),pilot=ChoicePilot(PRESENCE,EIDOLON))
        presence=self.put(g,PRESENCE)
        eidolon=self.put(g,EIDOLON)
        vault=self.enter(g,HELVAULT)
        self.assertIn(presence,g.state.zones[Zone.EXILE])
        self.next_main(g)
        self.assertIn(eidolon,g.state.zones[Zone.EXILE])
        self.assertEqual({r.target_id for r in g.linked_exiles},{presence,eidolon})
        # Eidolon sees the Vault enter before being exiled by chapter II.
        before_draws=g.state.extra_draws
        # Eidolon enters simultaneously with Presence and must see both.
        g.move_card(vault,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertTrue({presence,eidolon}<=set(g.state.permanents))
        g.resolve_stack()
        self.assertEqual(g.state.extra_draws-before_draws,2)
        self.assertEqual(self.links(g),set())

    def test_doubled_entry_lore_chooses_independent_targets_before_either_resolves(self):
        pilot=ChoicePilot(TARGET,ARTIFACT)
        g=self.game((HELVAULT,TARGET,ARTIFACT,"Doubling Season"),pilot=pilot)
        target=self.put(g,TARGET)
        art=self.put(g,ARTIFACT)
        self.put(g,"Doubling Season")
        vault=self.enter(g,HELVAULT,resolve=False)
        chapters=[i for i in g.stack if i.source_id==vault]
        self.assertEqual({i.chapter_number for i in chapters},{1,2})
        self.assertEqual({i.target_id for i in chapters},{target,art})
        self.assertTrue(all({target,art}<=set(candidates) for _,candidates in pilot.seen))
        g.resolve_stack()
        self.assertTrue({target,art}<=set(g.state.zones[Zone.EXILE]))
        self.assertEqual(len(g.linked_exiles),2)

    def test_two_stacked_chapters_may_choose_same_target_but_only_first_exiles(self):
        g=self.game((HELVAULT,TARGET,"Doubling Season"),pilot=ChoicePilot(TARGET,TARGET))
        target=self.put(g,TARGET)
        self.put(g,"Doubling Season")
        vault=self.enter(g,HELVAULT,resolve=False)
        self.assertEqual([i.target_id for i in g.stack if i.source_id==vault],[target,target])
        g.resolve_stack()
        self.assertIn(target,g.state.zones[Zone.EXILE])
        self.assertEqual(len(g.linked_exiles),1)
        self.next_main(g)
        self.assertIn(target,g.state.permanents)
        self.assertEqual(g.state.extra_draws,1)

    def test_exiled_token_ceases_and_does_not_return(self):
        g=self.game((HELVAULT,),pilot=ChoicePilot("Creature Token"))
        token,=g.create_tokens(TokenSpec("Creature Token",("Creature",),("W",),2,2),1,
                               g.state.commander_id)
        g.resolve_stack()
        vault=self.enter(g,HELVAULT)
        self.assertIn(token,g.state.ceased_tokens)
        g.move_card(vault,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertIn(token,g.state.ceased_tokens)
        self.assertNotIn(token,g.state.permanents)
        self.assertEqual(self.links(g),set())

    def test_commander_return_option_invalidates_link_if_accepted(self):
        for command in (True,False):
            with self.subTest(command=command):
                g=self.game((HELVAULT,),pilot=ChoicePilot(COMMANDER,commander_to_command=command))
                commander=g.state.commander_id
                g.state.move(commander,Zone.COMMAND,Zone.BATTLEFIELD)
                vault=self.enter(g,HELVAULT)
                self.assertIn(commander,g.state.zones[Zone.COMMAND if command else Zone.EXILE])
                g.move_card(vault,Zone.BATTLEFIELD,Zone.GRAVEYARD)
                g.resolve_stack()
                if command:
                    self.assertIn(commander,g.state.zones[Zone.COMMAND])
                else:
                    self.assertIn(commander,g.state.permanents)
                    self.assertTrue(any(e["kind"]=="trigger" and e.get("source_id")==commander
                                        and e.get("event")=="self_enter" for e in g.events))
                self.assertEqual(self.links(g),set())
                self.assertEqual(g.state.commander_casts,0)

    def test_commander_choice_and_final_saga_sacrifice_share_one_sba_wave(self):
        class ReverseChapters(ChoicePilot):
            def choose_graveyard_target(self,game,item,candidates):
                if item.effect.effect=="exile_enchantment_copy":
                    return None
                return super().choose_graveyard_target(game,item,candidates)

            def order_triggers(self,game,pending):
                return tuple(i.item_id for i in sorted(pending,key=lambda i:i.chapter_number or 0))
        for accepted in (True,False):
            with self.subTest(accepted=accepted):
                pilot=ReverseChapters(COMMANDER,None,commander_to_command=accepted)
                g=self.game((HELVAULT,"Doubling Season"),pilot=pilot)
                commander=g.state.commander_id
                g.state.move(commander,Zone.COMMAND,Zone.BATTLEFIELD)
                season=self.put(g,"Doubling Season")
                g.create_copies(season,1,season)
                g.resolve_stack()
                vault=self.enter(g,HELVAULT)
                # Chapters III, II, I resolved in that order. On resolution
                # of I, exhaustion of the last chapter and the commander
                # exile choice happen simultaneously as state-based actions.
                self.assertIn(vault,g.state.zones[Zone.GRAVEYARD])
                self.assertIn(commander,g.state.zones[Zone.COMMAND if accepted else Zone.BATTLEFIELD])
                self.assertEqual(self.links(g),set())
                self.assertEqual(sum(e["kind"]=="linked_return" and e.get("target_id")==commander
                                     for e in g.events),int(not accepted))

    def test_source_leaves_before_chapter_resolves_so_target_is_not_exiled(self):
        g=self.game((HELVAULT,TARGET),pilot=ChoicePilot(TARGET))
        target=self.put(g,TARGET)
        vault=self.enter(g,HELVAULT,resolve=False)
        g.move_card(vault,Zone.BATTLEFIELD,Zone.HAND)
        g.resolve_stack()
        self.assertIn(target,g.state.permanents)
        self.assertEqual(self.links(g),set())

    def test_old_source_version_does_not_exile_for_returned_source(self):
        g=self.game((HELVAULT,TARGET),pilot=ChoicePilot(TARGET,None))
        target=self.put(g,TARGET)
        vault=self.enter(g,HELVAULT,resolve=False)
        original=g.stack[-1].source_version
        g.move_card(vault,Zone.BATTLEFIELD,Zone.HAND)
        g.move_card(vault,Zone.HAND,Zone.BATTLEFIELD)
        self.assertNotEqual(g.state.zone_versions[vault],original)
        g.resolve_stack()
        self.assertIn(target,g.state.permanents)
        self.assertEqual(self.links(g),set())

    def test_stale_target_returned_to_battlefield_cannot_be_exiled(self):
        g=self.game((HELVAULT,TARGET),pilot=ChoicePilot(TARGET))
        target=self.put(g,TARGET)
        vault=self.enter(g,HELVAULT,resolve=False)
        original=g.stack[-1].target_version
        g.move_card(target,Zone.BATTLEFIELD,Zone.HAND)
        g.move_card(target,Zone.HAND,Zone.BATTLEFIELD)
        self.assertNotEqual(g.state.zone_versions[target],original)
        g.resolve_stack()
        self.assertIn(target,g.state.permanents)
        self.assertEqual(self.links(g),set())

    def test_stale_linked_exile_object_does_not_return_if_reexiled(self):
        g=self.game((HELVAULT,TARGET),pilot=ChoicePilot(TARGET))
        target=self.put(g,TARGET)
        vault=self.enter(g,HELVAULT)
        linked_original=next(r.target_version for r in g.linked_exiles if r.target_id==target)
        g.move_card(target,Zone.EXILE,Zone.HAND)
        g.move_card(target,Zone.HAND,Zone.EXILE)
        self.assertNotEqual(g.state.zone_versions[target],linked_original)
        g.move_card(vault,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertIn(target,g.state.zones[Zone.EXILE])
        self.assertEqual(self.links(g),set())

    def test_source_departure_via_exile_or_hand_returns_target_immediately(self):
        for destination in (Zone.HAND,Zone.EXILE,Zone.GRAVEYARD):
            with self.subTest(destination=destination):
                g=self.game((HELVAULT,TARGET),pilot=ChoicePilot(TARGET))
                target=self.put(g,TARGET)
                vault=self.enter(g,HELVAULT)
                g.move_card(vault,Zone.BATTLEFIELD,destination)
                self.assertIn(vault,g.state.zones[destination])
                self.assertIn(target,g.state.permanents)
                g.resolve_stack()
                self.assertEqual(self.links(g),set())

    def test_sacrifice_cost_removing_source_returns_target_and_queues_etb(self):
        g=self.game((HELVAULT,TARGET,BEHEMOTH),pilot=ChoicePilot(TARGET))
        creature=self.put(g,TARGET)
        beast=self.put(g,BEHEMOTH)
        vault=self.enter(g,HELVAULT)
        g.state.mana_pool=mana("G","G")
        action=next(a for a in g.legal_actions() if a.kind=="activate" and a.instance_id==beast
                    and a.sacrifice_id==vault)
        g.execute(action,pilot=g._pilot)
        self.assertIn(vault,g.state.zones[Zone.GRAVEYARD])
        self.assertIn(creature,g.state.permanents)
        self.assertEqual(g.state.extra_draws,1)
        self.assertEqual(self.links(g),set())

    def test_animated_vault_token_lethal_sba_returns_target(self):
        g=self.game((HELVAULT,TARGET),pilot=ChoicePilot(TARGET))
        self.put(g,HELVAULT,Zone.GRAVEYARD)
        target=self.put(g,TARGET)
        g.state.mana_pool=mana("W","B","G","G","G")
        g.execute(next(a for a in g.legal_actions() if a.instance_id==g.state.commander_id),
                  pilot=g._pilot)
        vault,=(i for i in g.state.permanents if g.state.definition(i).name==HELVAULT)
        self.assertIn(target,g.state.zones[Zone.EXILE])
        self.assertTrue(g.state.cards[vault].is_token)
        g.add_counters(vault,minus=3)
        g.resolve_stack()
        self.assertIn(vault,g.state.ceased_tokens)
        self.assertIn(target,g.state.permanents)
        self.assertEqual(self.links(g),set())

    def test_vault_exiling_land_aura_returns_with_fresh_attachment(self):
        g=self.game((HELVAULT,"Wild Growth","Forest","Plains"),pilot=ChoicePilot("Wild Growth"))
        old=self.put(g,"Forest")
        self.put(g,"Plains")
        aura=self.put(g,"Wild Growth",attached_to=old,attached_to_version=g.state.zone_versions[old])
        vault=self.enter(g,HELVAULT)
        self.assertIn(aura,g.state.zones[Zone.EXILE])
        g.move_card(old,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        g.move_card(vault,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertIn(aura,g.state.permanents)
        host=g.state.permanents[aura].attached_to
        self.assertNotEqual(host,old)
        self.assertEqual(g.state.definition(host).name,"Plains")
        self.assertEqual(self.links(g),set())

    def test_aura_stays_in_exile_if_no_legal_attachment_at_return(self):
        g=self.game((HELVAULT,"Wild Growth","Forest"),pilot=ChoicePilot("Wild Growth"))
        land=self.put(g,"Forest")
        aura=self.put(g,"Wild Growth",attached_to=land,attached_to_version=g.state.zone_versions[land])
        vault=self.enter(g,HELVAULT)
        g.move_card(land,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        g.move_card(vault,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        g.resolve_stack()
        self.assertIn(aura,g.state.zones[Zone.EXILE])
        self.assertEqual(self.links(g),set())
        self.assertTrue(any(e["kind"]=="linked_return_failed" and
                            e.get("reason")=="no_legal_aura_attachment" for e in g.events))

    def test_invalid_pilot_target_is_rejected_before_exile(self):
        class IllegalChoice(ChoicePilot):
            def choose_linked_exile_target(self,game,item,candidates):
                return next(i for i in game.state.permanents if game.state.definition(i).name=="Forest")
        g=self.game((HELVAULT,TARGET,"Forest"),pilot=IllegalChoice())
        target=self.put(g,TARGET)
        land=self.put(g,"Forest")
        with self.assertRaises(ValueError):
            self.enter(g,HELVAULT)
        self.assertIn(target,g.state.permanents)
        self.assertIn(land,g.state.permanents)
        self.assertFalse(g.linked_exiles)

    def test_grasp_of_fate_may_choose_zero_opponents_but_not_own_cards(self):
        pilot=ChoicePilot(TARGET)
        g=self.game((GRASP,TARGET),pilot=pilot)
        target=self.put(g,TARGET)
        grasp=self.cast(g,GRASP,mana("W","W","G"))
        self.assertIn(grasp,g.state.permanents)
        self.assertIn(target,g.state.permanents)
        self.assertFalse(g.linked_exiles)
        self.assertFalse(pilot.seen)
        self.assertIsNone(g.state.outcome)

    def test_cast_out_mandatory_opponent_target_absent_but_stays_on_field(self):
        g=self.game((CASTOUT,TARGET))
        target=self.put(g,TARGET)
        castout=self.cast(g,CASTOUT,mana("W","G","G","G"))
        self.assertIn(castout,g.state.permanents)
        self.assertIn(target,g.state.permanents)
        self.assertTrue(any(e["kind"]=="trigger_no_legal_target" for e in g.events))
        self.assertFalse(g.linked_exiles)

    def test_cast_out_cycling_requires_white_and_does_not_cast(self):
        g=self.game((CASTOUT,))
        c=self.find(g,CASTOUT)
        g.state.mana_pool=mana("G")
        self.assertFalse(any(a.instance_id==c and a.kind=="cycle" for a in g.legal_actions()))
        top=g.state.zones[Zone.LIBRARY][0]
        self.cast(g,CASTOUT,mana("W"),kind="cycle")
        self.assertIn(c,g.state.zones[Zone.GRAVEYARD])
        self.assertIn(top,g.state.zones[Zone.HAND])
        self.assertEqual((g.state.mana_spent,g.state.extra_draws,g.state.spells_cast),(1,1,0))
        self.assertFalse(g.linked_exiles)
        self.assertFalse(any(e["kind"]=="cast" for e in g.events))


if __name__ == "__main__":
    unittest.main()
