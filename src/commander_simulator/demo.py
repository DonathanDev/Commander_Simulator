"""Executable, original synthetic benchmark; no real-card rules asserted."""
import argparse
import json
from dataclasses import replace
from .behaviors import Behavior, EffectSpec, LandSearchSpec, LandAuraSpec
from .cards import CardCatalog, CardDefinition, Coverage
from .deck import Deck
from .engine import Game
from .mana import mana
from .pilot import DevelopmentPilot

def fixture():
    definitions = []
    behaviors = {}
    main = []
    def add(name, cost, types, identity, behavior, count=1, commander=False):
        card_id = f"synthetic-{len(definitions):03}"
        definitions.append(CardDefinition(card_id, name, cost, types, identity,
                            (), "synthetic-turn-demo-v1", Coverage.SUPPORTED,
                            power="2" if "Creature" in types else None,
                            toughness="2" if "Creature" in types else None))
        behaviors[card_id] = behavior
        if not commander:
            main.extend([name] * count)

    add("Workshop Grove", None, ("Land",), ("G",), Behavior(mana_options=(mana("G"),)), 16)
    add("Ivory Meadow", None, ("Land",), ("W",), Behavior(mana_options=(mana("W"),)), 12)
    add("Twilight Field", None, ("Land",), ("G", "W"),
        Behavior(mana_options=(mana("G"), mana("W")), enters_tapped=True), 8)
    for i in range(10):
        add(f"Workshop Apprentice {i}", "{G}", ("Creature",), ("G",),
            Behavior(mana_options=(mana("G"),)))
    for i in range(7):
        add(f"Archivist {i}", "{G}{W}", ("Creature", "Enchantment"), ("G", "W"),
            Behavior(draw_on_cast_type="Enchantment"))
    for i in range(6):
        add(f"Observatory {i}", "{2}{G}", ("Enchantment",), ("G",),
            Behavior(draw_on_enter_type="Enchantment"))
    for i in range(10):
        add(f"Field Notes {i}", "{1}{G}", ("Sorcery",), ("G",), Behavior(draw_on_resolve=2))
    for i in range(18):
        add(f"Garden Ornament {i}", "{1}{W}", ("Enchantment",), ("W",), Behavior())
    for i in range(12):
        add(f"Expedition Monument {i}", "{3}{G}{W}", ("Artifact",), ("G", "W"), Behavior())
    add("Expedition Captain", "{2}{G}{W}", ("Creature",), ("G", "W"), Behavior(), commander=True)
    deck = Deck(tuple(main), ("Expedition Captain",), ())
    deck.validate()
    return deck, CardCatalog(tuple(definitions)), behaviors

def ramp_fixture():
    """Synthetic variants to exercise land ramp, not actual MTG implementations."""
    deck, catalog, behaviors = fixture()
    updates = {
        "Workshop Grove": {"supertypes": ("Basic",), "subtypes": ("Forest",)},
        "Ivory Meadow": {"supertypes": ("Basic",), "subtypes": ("Plains",)},
        "Twilight Field": {"subtypes": ("Forest", "Plains")},
        "Garden Ornament 0": {"subtypes": ("Aura",), "mana_cost": "{G}"},
        "Garden Ornament 1": {"subtypes": ("Aura",), "mana_cost": "{G}"},
        "Garden Ornament 2": {"subtypes": ("Aura",), "mana_cost": "{1}{G}"},
    }
    definitions = tuple(replace(catalog.resolve(n), **updates.get(n, {}))
                        for n in dict.fromkeys(deck.main + deck.commanders))
    for name, spec in (
        ("Field Notes 0", LandSearchSpec(basic_only=True, enters_tapped=True)),
        ("Field Notes 1", LandSearchSpec(subtypes=("Forest",))),
        ("Field Notes 2", LandSearchSpec(subtypes=("Plains",), enters_tapped=True)),
        ("Field Notes 3", LandSearchSpec(basic_only=True, enters_tapped=True)),
    ):
        behaviors[catalog.resolve(name).card_id] = Behavior(
            resolve_effects=(EffectSpec("search_land", land_search=spec),))
    for name, spec in (
        ("Garden Ornament 0", LandAuraSpec(bonus_options=(mana("G"),))),
        ("Garden Ornament 1", LandAuraSpec(land_subtype="Forest", choose_color=True)),
        ("Garden Ornament 2", LandAuraSpec(bonus_options=tuple(mana(c) for c in "WUBRG"))),
    ):
        behaviors[catalog.resolve(name).card_id] = Behavior(land_aura=spec)
    behaviors[catalog.resolve("Garden Ornament 3").card_id] = Behavior(
        extra_land_plays=1, all_basic_land_types=True, copyable=True)
    return deck, CardCatalog(definitions), behaviors


def main():
    p = argparse.ArgumentParser(description="Synthetic eight-turn replay")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--turns", type=int, default=8)
    p.add_argument("--combat", action="store_true", help="Measure unblocked combat (no win claims)")
    p.add_argument("--ramp", action="store_true", help="Use the synthetic expanded land/ramp fixture")
    args = p.parse_args()
    deck, catalog, behaviors = ramp_fixture() if args.ramp else fixture()
    game = Game(deck, catalog, behaviors, args.seed, combat=args.combat)
    report = game.run(DevelopmentPilot(), args.turns)
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    main()
