"""Synthetic integration tests: not a promotion of the real filter land."""
import unittest
from commander_simulator.behaviors import Behavior, LandAuraSpec
from commander_simulator.cards import CardDefinition, CardCatalog, Coverage
from commander_simulator.deck import Deck
from commander_simulator.engine import Game
from commander_simulator.game_state import Zone, Phase
from commander_simulator.mana import Activation, Payment, mana

class PaidEngineTests(unittest.TestCase):
    def game(self):
        data = [
            ("Filter", ("Land",), None, (), (), Behavior(mana_options=(mana("C"),), paid_mana_options=(mana("G","W"),))),
            ("Forest", ("Land",), None, ("Forest",), (), Behavior()),
            ("Rider", ("Enchantment",), "{1}", (), (), Behavior(land_mana_echo=True)),
            ("Aura", ("Enchantment",), "{G}", ("Aura",), (), Behavior(land_aura=LandAuraSpec(bonus_options=(mana("G"),)))),
            ("Types", ("Enchantment",), "{1}", (), (), Behavior(all_basic_land_types=True)),
            ("Spell", ("Enchantment",), "{G}{W}", (), (), Behavior()),
            ("Captain", ("Creature",), "{5}", (), ("Legendary",), Behavior()),
        ]
        defs = tuple(CardDefinition(n,n,c,t,tuple("GW"),(),"synthetic",Coverage.SUPPORTED,
                     subtypes=sub,supertypes=sup,power="2" if n=="Captain" else None,
                     toughness="2" if n=="Captain" else None) for n,t,c,sub,sup,b in data)
        main = tuple(n for n,*_ in data if n!="Captain") + ("Forest",)*93
        g = Game(Deck(main,("Captain",),()), CardCatalog(defs), {n:b for n,t,c,sub,sup,b in data},
                 1,fixed_order=main)
        g.state.turn=3
        g.enter_phase(Phase.MAIN1)
        return g

    def find(self,g,n):
        return next(i for i in g.state.zones[Zone.HAND] if g.state.definition(i).name==n)

    def put(self,g,n,**kwargs):
        i=self.find(g,n)
        g.state.move(i,Zone.HAND,Zone.BATTLEFIELD,**kwargs)
        return i

    def test_cast_with_filter_and_replay(self):
        g=self.game()
        f=self.put(g,"Filter")
        seed=self.put(g,"Forest")
        spell=self.find(g,"Spell")
        g.execute(next(a for a in g.legal_actions() if a.kind=="cast" and a.instance_id==spell))
        self.assertIn(spell,g.state.permanents)
        self.assertTrue(g.state.permanents[f].tapped)
        self.assertTrue(g.state.permanents[seed].tapped)
        self.assertEqual(g.state.mana_spent,3)
        self.assertEqual(g.state.mana_pool,mana())
        self.assertEqual([e["source_id"] for e in g.events if e["kind"]=="mana_activation"],[seed,f])
        self.assertEqual([e["spent"] for e in g.events if e["kind"]=="mana_activation_cost"],[list(mana("G"))])

    def test_riders_do_not_fund_own_activation(self):
        g=self.game()
        f=self.put(g,"Filter")
        self.put(g,"Rider")
        self.put(g,"Aura",attached_to=f,attached_to_version=g.state.zone_versions[f])
        src=next(s for s in g.sources() if s.source_id==f)
        self.assertEqual(set(src.options),{mana("C","C","G")})
        self.assertEqual(set(src.paid_options),{mana("G","G","G","W"),mana("G","G","W","W")})
        spell=self.find(g,"Spell")
        self.assertFalse(any(a.kind=="cast" and a.instance_id==spell for a in g.legal_actions()))

    def test_basic_types_remain_free(self):
        g=self.game()
        f=self.put(g,"Filter")
        self.put(g,"Types")
        src=next(s for s in g.sources() if s.source_id==f)
        self.assertEqual(set(src.options),{mana(c) for c in "WUBRGC"})
        self.assertEqual(src.paid_options,(mana("G","W"),))

    def test_invalid_sequence_is_atomic(self):
        g=self.game()
        f=self.put(g,"Filter")
        seed=self.put(g,"Forest")
        p=Payment((Activation(f,mana("G","W"),mana("G")),Activation(seed,mana("G"))),
                  mana("G","W"),mana())
        with self.assertRaises(ValueError):
            g._pay_mana(p,self.find(g,"Spell"))
        self.assertFalse(g.state.permanents[f].tapped)
        self.assertFalse(g.state.permanents[seed].tapped)
        self.assertEqual(g.state.mana_pool,mana())
        self.assertEqual(g.state.mana_spent,0)

    def test_malformed_payment_is_atomic(self):
        g = self.game()
        seed = self.put(g, "Forest")
        for spent, remaining in (((1,), mana()), ((0, 0, 0, 0, True, 0), mana()),
                                  (mana("G"), (0, 0, 0, 0, 0, False))):
            p = Payment((Activation(seed, mana("G")),), spent, remaining)
            before = len(g.events)
            with self.assertRaises(ValueError):
                g._pay_mana(p, self.find(g, "Spell"))
            self.assertFalse(g.state.permanents[seed].tapped)
            self.assertEqual(g.state.mana_pool, mana())
            self.assertEqual(g.state.mana_spent, 0)
            self.assertEqual(len(g.events), before)

if __name__=="__main__":
    unittest.main()
