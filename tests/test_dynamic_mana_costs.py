"""Wake mana choices, cost reductions using effective types, and sacrifice costs."""
import unittest
from commander_simulator.behaviors import Behavior, TokenSpec
from commander_simulator.cards import CardCatalog, CardDefinition, Coverage
from commander_simulator.characteristics import battlefield_characteristics
from commander_simulator.curated import reviewed_behaviors
from commander_simulator.deck import Deck
from commander_simulator.engine import Game
from commander_simulator.game_state import Phase, Zone
from commander_simulator.mana import mana, ManaCost
from commander_simulator.pilot import DevelopmentPilot

WAKE = "Mirari's Wake"
BEAST = "Nyxborn Behemoth"
STARFIELD = "Starfield of Nyx"


class DynamicManaTests(unittest.TestCase):
    def game(self, names):
        data = {
            "Forest": (("Land",), None, "G", ("Forest",), None),
            "Plains": (("Land",), None, "W", ("Plains",), None),
            "Golgari Rot Farm": (("Land",), None, "BG", (), None),
            "Sol Ring": (("Artifact",), "{1}", "", (), None),
            "Wild Growth": (("Enchantment",), "{G}", "G", ("Aura",), None),
            "Fertile Ground": (("Enchantment",), "{1}{G}", "G", ("Aura",), None),
            WAKE: (("Enchantment",), "{3}{G}{W}", "GW", (), None),
            BEAST: (("Enchantment", "Creature"), "{10}{G}{G}", "G", ("Beast",), ("10","10")),
            STARFIELD: (("Enchantment",), "{4}{W}", "W", (), None),
            "Enchantress's Presence": (("Enchantment",), "{2}{G}", "G", (), None),
            "Jukai Naturalist": (("Enchantment","Creature"), "{G}{W}", "GW", (), ("2","2")),
            "Starfield Mystic": (("Creature",), "{1}{W}", "W", (), ("2","2")),
            "Sanctum Weaver": (("Enchantment","Creature"), "{1}{G}", "G", (), ("0","2")),
            "Captain": (("Creature",), "{5}", "WBG", (), ("3","3")),
        }
        defs = tuple(CardDefinition(n,n,c,t,tuple(ci),(),"dynamic-fixture",Coverage.SUPPORTED,
                     subtypes=sub,power=pt[0] if pt else None,toughness=pt[1] if pt else None)
                     for n,(t,c,ci,sub,pt) in data.items())
        behaviors = reviewed_behaviors(tuple("WBG"))
        behaviors["Captain"] = Behavior()
        main = tuple(names) + ("Forest",) * (99-len(names))
        g = Game(Deck(main,("Captain",),()), CardCatalog(defs), behaviors, 5, fixed_order=main, combat=True)
        g.state.turn = 4
        g.enter_phase(Phase.MAIN1)
        return g

    def find(self,g,n,zone=Zone.HAND):
        return next(i for i in g.state.zones[zone] if g.state.definition(i).name == n)

    def put(self,g,n,**kw):
        i = self.find(g,n)
        g.state.move(i,Zone.HAND,Zone.BATTLEFIELD,**kw)
        return i

    def options(self,g,i):
        return set(next(s.options for s in g.sources() if s.source_id==i))

    def test_wake_does_not_echo_aura_mana_or_artifact(self):
        g=self.game((WAKE,"Plains","Wild Growth","Sol Ring"))
        self.put(g,WAKE)
        land=self.put(g,"Plains")
        self.put(g,"Wild Growth",attached_to=land,attached_to_version=g.state.zone_versions[land])
        ring=self.put(g,"Sol Ring")
        self.assertEqual(self.options(g,land),{mana("W","W","G")})
        self.assertEqual(self.options(g,ring),{mana("C","C")})

    def test_multiple_wakes_and_bounce_land_independent_choices(self):
        g=self.game((WAKE,"Golgari Rot Farm"))
        wake=self.put(g,WAKE)
        land=self.put(g,"Golgari Rot Farm")
        g.create_copies(wake,1,wake)
        self.assertEqual(self.options(g,land),{mana("B","B","B","G"),mana("B","B","G","G"),mana("B","G","G","G")})
        g.move_card(wake,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertEqual(self.options(g,land),{mana("B","B","G"),mana("B","G","G")})

    def test_wake_anthem_applies_and_disappears(self):
        g=self.game((WAKE,BEAST))
        wake=self.put(g,WAKE)
        beast=self.put(g,BEAST)
        self.assertEqual(battlefield_characteristics(g)[beast].power,11)
        g.move_card(wake,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertEqual(battlefield_characteristics(g)[beast].power,10)
        self.assertIn("trample",battlefield_characteristics(g)[beast].keywords)

    def test_cost_counts_copies_no_cost_tokens_and_reducers(self):
        g=self.game((WAKE,BEAST,"Jukai Naturalist","Forest"))
        wake=self.put(g,WAKE)
        beast=self.find(g,BEAST)
        self.put(g,"Jukai Naturalist")
        self.assertEqual(g.casting_cost(beast),ManaCost.parse("{4}{G}{G}"))
        g.create_tokens(TokenSpec("Blank",("Enchantment",),()),1,wake)
        self.assertEqual(g.casting_cost(beast),ManaCost.parse("{4}{G}{G}"))
        g.create_copies(wake,1,wake)
        self.assertEqual(g.casting_cost(beast),ManaCost.parse("{G}{G}"))
        g.state.mana_pool=mana("G")
        self.assertFalse(any(a.instance_id==beast for a in g.legal_actions()))
        g.state.mana_pool=mana("G","G")
        g.execute(next(a for a in g.legal_actions() if a.instance_id==beast))
        self.assertEqual(g.state.mana_spent,2)
        self.assertEqual(next(e["locked_cost"]["generic"] for e in g.events if e["kind"]=="cast"),0)

    def test_starfield_changes_discount_and_excludes_creature_enchantments(self):
        g=self.game((WAKE,BEAST,STARFIELD,"Enchantress's Presence","Jukai Naturalist","Wild Growth","Forest"))
        beast=self.find(g,BEAST)
        land=self.put(g,"Forest")
        self.put(g,WAKE)
        star=self.put(g,STARFIELD)
        self.put(g,"Enchantress's Presence")
        self.put(g,"Jukai Naturalist")
        self.put(g,"Wild Growth",attached_to=land,attached_to_version=g.state.zone_versions[land])
        # Starfield itself and the Aura remain noncreatures, Naturalist reduces one.
        self.assertEqual(g.casting_cost(beast),ManaCost.parse("{3}{G}{G}"))
        g.move_card(star,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertEqual(g.casting_cost(beast),ManaCost.parse("{G}{G}"))

    def test_sacrifice_is_not_target_and_cost_triggers_resolve_first(self):
        g=self.game((BEAST,"Starfield Mystic","Sanctum Weaver","Forest"))
        beast=self.put(g,BEAST)
        mystic=self.put(g,"Starfield Mystic")
        weaver=self.put(g,"Sanctum Weaver")
        g.state.permanents[weaver].entered_turn=3
        forest=self.put(g,"Forest")
        actions=[a for a in g.legal_actions() if a.instance_id==beast and a.kind=="activate"]
        self.assertEqual({a.sacrifice_id for a in actions},{weaver})
        action=actions[0]
        self.assertIsNone(action.target_id)
        self.assertIn(weaver,{a.source_id for a in action.payment.activations})
        g.execute(action)
        self.assertIn(weaver,g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(g.state.permanents[mystic].plus_counters,1)
        resolved=[e["stack_kind"] for e in g.events if e["kind"]=="stack_resolve"]
        self.assertEqual(resolved,["trigger","activation"])
        self.assertIn("indestructible",battlefield_characteristics(g)[beast].keywords)
        g.state.permanents[beast].damage=10
        g._priority_boundary()
        self.assertIn(beast,g.state.permanents)
        g._cleanup_effects()
        self.assertNotIn("indestructible",battlefield_characteristics(g)[beast].keywords)

    def test_sacrifice_token_ceases_and_pilot_does_not_waste_it(self):
        g=self.game((BEAST,WAKE))
        beast=self.put(g,BEAST)
        wake=self.put(g,WAKE)
        token,=g.create_copies(wake,1,wake)
        g.state.mana_pool=mana("G","G")
        acts=tuple(a for a in g.legal_actions() if a.kind=="activate")
        self.assertIsNone(DevelopmentPilot().choose(g,acts)[0])
        g.execute(next(a for a in acts if a.sacrifice_id==token))
        self.assertIn(token,g.state.ceased_tokens)
        self.assertIn("indestructible",battlefield_characteristics(g)[beast].keywords)

    def test_many_single_type_echoes_exact_and_multitype_cap_review(self):
        g=self.game((WAKE,"Forest","Golgari Rot Farm"))
        wake=self.put(g,WAKE)
        forest=self.put(g,"Forest")
        g.create_copies(wake,12,wake)
        self.assertEqual(self.options(g,forest),{mana(*("G",)*14)})
        self.put(g,"Golgari Rot Farm")
        g._priority_boundary()
        self.assertEqual(g.state.outcome,"review_required")
