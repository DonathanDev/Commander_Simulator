"""Noncast Aura attachment, copied mana Auras and simultaneous recursion."""
import unittest
from dataclasses import replace

from commander_simulator.behaviors import Behavior, LandAuraSpec
from commander_simulator.cards import CardCatalog, CardDefinition, Coverage
from commander_simulator.curated import reviewed_behaviors
from commander_simulator.deck import Deck
from commander_simulator.engine import Game
from commander_simulator.game_state import Phase, Zone
from commander_simulator.mana import mana
from commander_simulator.pilot import DevelopmentPilot

EERIE = "Eerie Ultimatum"
SPRAWL = "Utopia Sprawl"
DRYAD = "Dryad of the Ilysian Grove"
EIDOLON = "Eidolon of Blossoms"
SYTHIS = "Sythis, Harvest's Hand"

class Choices(DevelopmentPilot):
    def __init__(self, colors=("W", "B"), targets=None):
        self.colors = iter(colors)
        self.targets = iter(targets) if targets else None
        self.seen = []

    def choose_aura_attachment(self, game, source, candidates):
        self.seen.append(tuple(candidates))
        return next(self.targets) if self.targets else candidates[0]

    def choose_aura_color(self, game, source, target, proposed):
        return proposed if proposed is not None else next(self.colors)


class MassReturnTests(unittest.TestCase):
    def game(self, initial, *, extra=(), overrides=None):
        reviewed = reviewed_behaviors(tuple("WBG"))
        definitions, behaviors = [], {}
        def add(name, types, cost=None, colors=(), subtypes=(), supers=(), behavior=None):
            definitions.append(CardDefinition(name, name, cost, types, tuple(colors), (),
                "synthetic-mass-return", Coverage.SUPPORTED, subtypes=subtypes, supertypes=supers,
                power="2" if "Creature" in types else None, toughness="3" if "Creature" in types else None))
            behaviors[name] = reviewed[name] if behavior is None else behavior
        for name, color in (("Forest","G"),("Plains","W"),("Swamp","B")):
            add(name,("Land",),colors=color,subtypes=(name,),supers=("Basic",))
        add("Canopy Vista",("Land",),subtypes=("Forest","Plains"))
        add("Temple Garden",("Land",),subtypes=("Forest","Plains"))
        add("Golgari Rot Farm",("Land",))
        add(EERIE,("Sorcery",),"{W}{W}{B}{B}{B}{G}{G}","WBG")
        add("Entomb",("Instant",),"{B}","B")
        for name in (SPRAWL,"Wild Growth","Fertile Ground"):
            add(name,("Enchantment",),"{G}","G",("Aura",))
        add("Unreviewed Aura",("Enchantment",),"{G}","G",("Aura",),behavior=Behavior(copyable=True))
        add("Doubling Season",("Enchantment",),"{4}{G}","G")
        add("Ondu Spiritdancer",("Creature",),"{4}{W}","W")
        add(DRYAD,("Enchantment","Creature"),"{2}{G}","G")
        add(EIDOLON,("Enchantment","Creature"),"{2}{G}{G}","G")
        add(SYTHIS,("Enchantment","Creature"),"{W}{G}","WG",supers=("Legendary",))
        add("Captain",("Creature",),"{5}","WBG",behavior=Behavior())
        main = tuple(initial) + ("Forest",)*(7-len(initial)) + tuple(extra)
        main += ("Forest",)*(99-len(main))
        g = Game(Deck(main,("Captain",),()),CardCatalog(tuple(definitions)),behaviors | (overrides or {}),
                 3,fixed_order=main)
        g.state.turn=4
        g.enter_phase(Phase.MAIN1)
        return g

    def take(self,g,name,dest=Zone.BATTLEFIELD,zone=Zone.HAND,**kw):
        i=next(i for i in g.state.zones[zone] if g.state.definition(i).name==name)
        g.state.move(i,zone,dest,**kw)
        return i

    def cast_eerie(self,g,pilot=None):
        g.state.mana_pool=mana("W","W","B","B","B","G","G")
        a=next(a for a in g.legal_actions() if g.state.definition(a.instance_id).name==EERIE)
        g.execute(a,pilot=pilot or DevelopmentPilot())

    def test_doubled_sprawl_copies_choose_independent_hosts_and_colors(self):
        g=self.game(("Forest","Forest",SPRAWL,"Doubling Season"))
        a=self.take(g,"Forest"); b=self.take(g,"Forest")
        original=self.take(g,SPRAWL,attached_to=a,attached_to_version=g.state.zone_versions[a],chosen_color="G")
        self.take(g,"Doubling Season")
        g._pilot=Choices(targets=(a,b))
        x,y=g.create_copies(original,1,original)
        self.assertEqual([(g.state.permanents[i].attached_to,g.state.permanents[i].chosen_color)
                          for i in (x,y)],[(a,"W"),(b,"B")])
        self.assertEqual(g.state.permanents[original].chosen_color,"G")
        options={s.source_id:s.options for s in g.sources()}
        self.assertEqual(options[a],(mana("G","G","W"),))
        self.assertEqual(options[b],(mana("G","B"),))
        self.assertEqual(g.state.spells_cast,0)
        g.move_card(a,Zone.BATTLEFIELD,Zone.GRAVEYARD)
        self.assertIn(original,g.state.zones[Zone.GRAVEYARD])
        self.assertIn(x,g.state.ceased_tokens)
        self.assertIn(y,g.state.permanents)

    def test_no_legal_land_does_not_create_token(self):
        g=self.game((SPRAWL,"Plains"))
        original=self.take(g,SPRAWL)
        self.take(g,"Plains")
        self.assertEqual(g.create_copies(original,1,original),())
        self.assertEqual(g._next_token,0)
        self.assertTrue(any(e["kind"]=="aura_token_not_created" for e in g.events))

    def test_noncast_aura_no_host_remains_in_origin_zone(self):
        g=self.game((SPRAWL,"Plains"))
        self.take(g,"Plains")
        aura=self.take(g,SPRAWL,Zone.GRAVEYARD)
        before=g.state.zone_versions[aura]
        g.move_card(aura,Zone.GRAVEYARD,Zone.BATTLEFIELD)
        self.assertIn(aura,g.state.zones[Zone.GRAVEYARD])
        self.assertEqual(g.state.zone_versions[aura],before)
        self.assertIsNone(g.state.outcome)

    def test_unimplemented_aura_copy_is_still_review_gated(self):
        g=self.game(("Unreviewed Aura","Forest"))
        self.take(g,"Forest")
        aura=self.take(g,"Unreviewed Aura")
        self.assertEqual(g.create_copies(aura,1,aura),())
        self.assertEqual(g.state.outcome,"review_required")

    def test_mass_return_distinct_names_and_no_instant_return(self):
        g=self.game((EERIE,"Forest","Forest","Plains","Entomb",EIDOLON,SYTHIS))
        ids=[self.take(g,n,Zone.GRAVEYARD) for n in ("Forest","Forest","Plains","Entomb",EIDOLON,SYTHIS)]
        self.cast_eerie(g)
        self.assertEqual(set(g.state.permanents),{ids[0],ids[2],ids[4],ids[5]})
        self.assertIn(ids[1],g.state.zones[Zone.GRAVEYARD])
        self.assertIn(ids[3],g.state.zones[Zone.GRAVEYARD])
        # Eidolon sees itself AND Sythis; returned enchantments are not casts.
        self.assertEqual(g.state.extra_draws,2)
        self.assertEqual(g.state.life,40)
        self.assertEqual(g.state.spells_cast,1)
        self.assertEqual(g.state.lands_played,0)
        self.assertEqual(sum(e["kind"]=="mass_return" for e in g.events),1)

    def test_mass_return_aura_cannot_attach_to_simultaneous_land(self):
        g=self.game((EERIE,SPRAWL,"Forest"))
        aura=self.take(g,SPRAWL,Zone.GRAVEYARD)
        forest=self.take(g,"Forest",Zone.GRAVEYARD)
        self.cast_eerie(g)
        self.assertIn(aura,g.state.zones[Zone.GRAVEYARD])
        self.assertIn(forest,g.state.permanents)
        self.assertIsNone(g.state.outcome)

    def test_mass_return_existing_land_and_independent_color(self):
        g=self.game((EERIE,SPRAWL,"Forest","Forest"))
        host=self.take(g,"Forest")
        aura=self.take(g,SPRAWL,Zone.GRAVEYARD)
        other=self.take(g,"Forest",Zone.GRAVEYARD)
        pilot=Choices(colors=("B",))
        self.cast_eerie(g,pilot)
        self.assertEqual(pilot.seen,[(host,)])
        self.assertEqual(g.state.permanents[aura].attached_to,host)
        self.assertEqual(g.state.permanents[aura].chosen_color,"B")
        self.assertIn(other,g.state.permanents)

    def test_simultaneous_dryad_does_not_enable_sprawl_on_existing_plains(self):
        g=self.game((EERIE,SPRAWL,DRYAD,"Plains"))
        self.take(g,"Plains")
        aura=self.take(g,SPRAWL,Zone.GRAVEYARD)
        dryad=self.take(g,DRYAD,Zone.GRAVEYARD)
        self.cast_eerie(g)
        self.assertIn(dryad,g.state.permanents)
        self.assertIn(aura,g.state.zones[Zone.GRAVEYARD])

    def test_existing_dryad_allows_sprawl_on_plains(self):
        g=self.game((EERIE,SPRAWL,DRYAD,"Plains"))
        self.take(g,DRYAD)
        host=self.take(g,"Plains")
        aura=self.take(g,SPRAWL,Zone.GRAVEYARD)
        self.cast_eerie(g,Choices(colors=("B",)))
        self.assertEqual(g.state.permanents[aura].attached_to,host)

    def test_returned_basic_does_not_count_for_canopy_vista(self):
        g=self.game((EERIE,"Canopy Vista","Forest","Plains"))
        self.take(g,"Forest")
        self.take(g,"Plains",Zone.GRAVEYARD)
        vista=self.take(g,"Canopy Vista",Zone.GRAVEYARD)
        self.cast_eerie(g)
        self.assertTrue(g.state.permanents[vista].tapped)

    def test_mass_return_may_choose_none(self):
        class NonePilot(DevelopmentPilot):
            def choose_mass_return(self,game,source,candidates):
                return ()
        g=self.game((EERIE,"Forest"))
        land=self.take(g,"Forest",Zone.GRAVEYARD)
        self.cast_eerie(g,NonePilot())
        self.assertIn(land,g.state.zones[Zone.GRAVEYARD])
        self.assertIsNone(g.state.outcome)

    def test_mass_return_rejects_duplicate_names_before_moving(self):
        class Bad(DevelopmentPilot):
            def choose_mass_return(self,game,source,candidates):
                return candidates
        g=self.game((EERIE,"Forest","Forest"))
        lands=[self.take(g,"Forest",Zone.GRAVEYARD) for _ in range(2)]
        with self.assertRaisesRegex(ValueError,"distinct"):
            self.cast_eerie(g,Bad())
        self.assertTrue(all(i in g.state.zones[Zone.GRAVEYARD] for i in lands))

    def test_mass_return_gates_unknown_aura_before_any_entry(self):
        g=self.game((EERIE,"Forest","Unreviewed Aura"))
        land=self.take(g,"Forest",Zone.GRAVEYARD)
        aura=self.take(g,"Unreviewed Aura",Zone.GRAVEYARD)
        self.cast_eerie(g)
        self.assertEqual(g.state.outcome,"review_required")
        self.assertTrue(all(i in g.state.zones[Zone.GRAVEYARD] for i in (land,aura)))

    def test_flexible_aura_explosion_review_gate(self):
        g=self.game(("Forest","Fertile Ground"))
        land=self.take(g,"Forest")
        aura=self.take(g,"Fertile Ground",attached_to=land,attached_to_version=g.state.zone_versions[land])
        g.create_copies(aura,12,aura)
        self.assertEqual(g.state.outcome,"review_required")
        self.assertTrue(any("selectable Aura mana bonuses" in e["evidence"]["question"]
                            for e in g.events if e["kind"]=="review_required"))

    def test_pilot_holds_ultimatum_with_empty_or_low_value_graveyard(self):
        g=self.game((EERIE,"Forest"))
        self.take(g,"Forest",Zone.GRAVEYARD)
        g.state.mana_pool=mana("W","W","B","B","B","G","G")
        action, _ = DevelopmentPilot().choose(g,tuple(a for a in g.legal_actions() if a.kind == "cast" and g.state.definition(a.instance_id).name == EERIE))
        self.assertIsNone(action)

    def test_pilot_casts_ultimatum_for_valuable_graveyard(self):
        g=self.game((EERIE,"Doubling Season",EIDOLON))
        self.take(g,"Doubling Season",Zone.GRAVEYARD)
        self.take(g,EIDOLON,Zone.GRAVEYARD)
        g.state.mana_pool=mana("W","W","B","B","B","G","G")
        action, _ = DevelopmentPilot().choose(g,tuple(a for a in g.legal_actions() if a.kind == "cast" and g.state.definition(a.instance_id).name == EERIE))
        self.assertEqual(g.state.definition(action.instance_id).name,EERIE)
