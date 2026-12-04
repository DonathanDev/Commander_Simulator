"""Reviewed, handwritten real-card handlers for the four-player solo goldfish.

No behavior is inferred from Oracle text. A changed rulebook or card evidence
invalidates promotion until reviewed. Coverage is for the declared solo
auto-pass/unblocked scope, not complete multiplayer implementation.
"""
from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path

from .behaviors import Behavior, EffectSpec, LandAuraSpec, LandSearchSpec, LandEntrySpec, TokenSpec, TriggerSpec, ActivationSpec, MillRecoverySpec
from .cards import CardCatalog, Coverage
from .characteristics import AnthemSpec, AnimationSpec
from .knowledge.repository import KnowledgeRepository
from .mana import mana
from .scryfall import EvidenceCatalog

RULEBOOK_SHA256 = "246474f2a742c142225cb82e72ce3e9987e6e5602a3817a859b0c2757f83d360"
SCOPE = "four-player solo goldfish, three inert opponents, auto-pass, optional unblocked combat"
MANIFEST = Path(__file__).with_name("curated_manifest.json")

def _options(colors):
    return tuple(mana(c) for c in colors)

def _search(*subtypes, basic=False, tapped=False):
    return Behavior(resolve_effects=(EffectSpec("search_land",
        land_search=LandSearchSpec(basic_only=basic, subtypes=subtypes, enters_tapped=tapped)),))

def _aura(*symbols):
    return Behavior(land_aura=LandAuraSpec(bonus_options=(mana(*symbols),)), copyable=True)

PEGASUS = TokenSpec("Pegasus", ("Creature",), ("W",), 2, 2, ("Pegasus",))
ANGEL = TokenSpec("Angel", ("Creature",), ("W",), 4, 4, ("Angel",))
SPIRIT_CLERIC = TokenSpec("Spirit Cleric", ("Creature",), ("W",),
                         subtypes=("Spirit", "Cleric"), pt_count_subtype="Spirit")
HUMAN_WARRIOR = TokenSpec("Human Warrior Token", ("Creature",), ("W",), 1, 1, ("Human", "Warrior"))
ELF_WARRIOR = TokenSpec("Elf Warrior Token", ("Creature",), ("G",), 1, 1, ("Elf", "Warrior"))
AVACYN = TokenSpec("Avacyn", ("Creature",), ("W",), 8, 8, ("Angel",),
                  supertypes=("Legendary",), keywords=("flying", "vigilance", "indestructible"))

def reviewed_behaviors(commander_colors: tuple[str, ...]) -> dict[str, Behavior]:
    """Explicit definitions; commander-color mana is bound to this deck."""
    result = {
        "Sungrass Prairie": Behavior(paid_mana_options=(mana("G", "W"),)),
        "Composer of Spring": Behavior(triggers=(TriggerSpec("enter", "composer_place", "Enchantment"),)),
        "Forest": Behavior(), "Plains": Behavior(), "Swamp": Behavior(),
        "Island": Behavior(), "Mountain": Behavior(),
        "Bountiful Promenade": Behavior(mana_options=_options("GW")),
        "Undergrowth Stadium": Behavior(mana_options=_options("BG")),
        "Sandsteppe Citadel": Behavior(mana_options=_options("WBG"), enters_tapped=True),
        "Canopy Vista": Behavior(land_entry=LandEntrySpec(basic_count=2)),
        "Godless Shrine": Behavior(land_entry=LandEntrySpec(pay_life=2)),
        "Overgrown Tomb": Behavior(land_entry=LandEntrySpec(pay_life=2)),
        "Temple Garden": Behavior(land_entry=LandEntrySpec(pay_life=2)),
        "Fortified Village": Behavior(mana_options=_options("GW"),
            land_entry=LandEntrySpec(reveal_subtypes=("Forest", "Plains"))),
        "Necroblossom Snarl": Behavior(mana_options=_options("BG"),
            land_entry=LandEntrySpec(reveal_subtypes=("Swamp", "Forest"))),
        "Shineshadow Snarl": Behavior(mana_options=_options("WB"),
            land_entry=LandEntrySpec(reveal_subtypes=("Plains", "Swamp"))),
        "Golgari Rot Farm": Behavior(mana_options=(mana("B", "G"),), enters_tapped=True,
            triggers=(TriggerSpec("self_enter", "return_land_hand"),)),
        "Selesnya Sanctuary": Behavior(mana_options=(mana("G", "W"),), enters_tapped=True,
            triggers=(TriggerSpec("self_enter", "return_land_hand"),)),
        "Temple of Malady": Behavior(mana_options=_options("BG"), enters_tapped=True,
            triggers=(TriggerSpec("self_enter", "scry"),)),
        "Temple of Plenty": Behavior(mana_options=_options("GW"), enters_tapped=True,
            triggers=(TriggerSpec("self_enter", "scry"),)),
        "Temple of Silence": Behavior(mana_options=_options("WB"), enters_tapped=True,
            triggers=(TriggerSpec("self_enter", "scry"),)),
        "Indatha Triome": Behavior(enters_tapped=True, cycling_generic=3),
        "Battle at the Helvault": Behavior(copyable=True, saga_chapters=(
            TriggerSpec("saga_chapter", "helvault_exile"),
            TriggerSpec("saga_chapter", "helvault_exile"),
            TriggerSpec("saga_chapter", "create_token", token=AVACYN))),
        "Battle for Bretagard": Behavior(copyable=True, saga_chapters=(
            TriggerSpec("saga_chapter", "create_token", token=HUMAN_WARRIOR),
            TriggerSpec("saga_chapter", "create_token", token=ELF_WARRIOR),
            TriggerSpec("saga_chapter", "copy_distinct_tokens"))),
        "Binding the Old Gods": Behavior(copyable=True, saga_chapters=(
            TriggerSpec("saga_chapter", "opponent_nonland_destroy"),
            TriggerSpec("saga_chapter", "search_land",
                        land_search=LandSearchSpec(subtypes=("Forest",), enters_tapped=True)),
            TriggerSpec("saga_chapter", "team_deathtouch"))),
        "The Eldest Reborn": Behavior(copyable=True, saga_chapters=(
            TriggerSpec("saga_chapter", "opponent_sacrifice_creature_planeswalker"),
            TriggerSpec("saga_chapter", "opponent_discard"),
            TriggerSpec("saga_chapter", "return_creature_planeswalker_battlefield"))),
        "Grasp of Fate": Behavior(copyable=True, triggers=(
            TriggerSpec("self_enter", "grasp_exile"),)),
        "Cast Out": Behavior(copyable=True, cycling_cost="{W}", triggers=(
            TriggerSpec("self_enter", "opponent_nonland_exile"),)),
        "Greater Auramancy": Behavior(shroud_other_enchantments=True,
            shroud_enchanted_creatures=True, copyable=True),
        "Sterling Grove": Behavior(shroud_other_enchantments=True,
            activation=ActivationSpec("{1}", "tutor_enchantment_top", sacrifice_source=True),
            copyable=True),
        "Privileged Position": Behavior(hexproof_other_permanents=True, copyable=True),
        "Heroic Intervention": Behavior(resolve_effects=(EffectSpec("team_hexproof_indestructible"),)),
        "Lightning Greaves": Behavior(equipment_keywords=("haste", "shroud"), equip_cost="{0}"),
        "Whip of Erebos": Behavior(anthems=(AnthemSpec(keywords=("lifelink",)),),
            activation=ActivationSpec("{2}{B}{B}", "whip_reanimate", tap_source=True), copyable=True),
        "Courser of Kruphix": Behavior(play_lands_from_top=True,
            triggers=(TriggerSpec("enter", "gain_life", "Land"),), copyable=True),
        "Doomwake Giant": Behavior(triggers=(
            TriggerSpec("enter", "opponent_team_minus_pt", "Enchantment"),), copyable=True),
        "Authority of the Consuls": Behavior(opponent_creatures_enter_tapped=True,
            triggers=(TriggerSpec("opponent_creature_enter", "gain_life"),), copyable=True),
        "Ghostly Prison": Behavior(attack_tax=2, copyable=True),
        "Sphere of Safety": Behavior(attack_tax_enchantments=True, copyable=True),
        "Mirari's Wake": Behavior(land_mana_echo=True, anthems=(AnthemSpec(1, 1),), copyable=True),
        "Nyxborn Behemoth": Behavior(reduce_by_noncreature_enchantment_mv=True, trample=True,
            activation=ActivationSpec("{1}{G}", "self_indestructible", sacrifice_other_enchantment=True),
            copyable=True),
        "Felidar Retreat": Behavior(triggers=(TriggerSpec("enter", "choose_mode", "Land",
            modes=(EffectSpec("create_token", token=TokenSpec("Cat Beast", ("Creature",), ("W",), 2, 2, ("Cat", "Beast"))),
                   EffectSpec("team_counters_vigilance"))),), copyable=True),
        "Cacophony Unleashed": Behavior(triggers=(
            TriggerSpec("self_enter", "destroy_nonenchantment_creatures", cast_entry_only=True),
            TriggerSpec("enter", "animate_self", "Enchantment")), copyable=True),
        "Destiny Spinner": Behavior(activation=ActivationSpec("{3}{G}", "animate_land"),
            uncounterable_types=("Creature", "Enchantment"), copyable=True),
        "Starfield of Nyx": Behavior(animation=AnimationSpec(),
            triggers=(TriggerSpec("self_upkeep", "return_enchantment_battlefield", optional=True),),
            copyable=True),
        "Boon of the Spirit Realm": Behavior(
            anthems=(AnthemSpec(1, 1, counter_name="blessing"),),
            triggers=(TriggerSpec("enter", "add_named_counters", "Enchantment", counter_name="blessing"),),
            copyable=True),
        "Hallowed Haunting": Behavior(
            anthems=(AnthemSpec(keywords=("flying", "vigilance"), minimum_enchantments=7),),
            triggers=(TriggerSpec("cast", "create_token", "Enchantment", token=SPIRIT_CLERIC),),
            copyable=True),
        "Eerie Ultimatum": Behavior(resolve_effects=(EffectSpec("return_distinct_permanents"),)),
        "Entomb": Behavior(resolve_effects=(EffectSpec("search_graveyard"),)),
        "Nyx Weaver": Behavior(triggers=(TriggerSpec("self_upkeep", "mill", amount=2),),
            activation=ActivationSpec("{1}{B}{G}", "return_graveyard_hand", exile_source=True), copyable=True),
        "Ripples of Undeath": Behavior(triggers=(TriggerSpec("self_first_main", "mill_recover", amount=3,
            mill_recovery=MillRecoverySpec("{1}", 3)),), copyable=True),
        "Hall of Heliod's Generosity": Behavior(mana_options=(mana("C"),),
            activation=ActivationSpec("{1}{W}", "return_enchantment_top", tap_source=True)),
        "Starfield Mystic": Behavior(reduce_type="Enchantment", reduce_generic=1,
            triggers=(TriggerSpec("graveyard_from_battlefield", "add_plus_counters", "Enchantment"),)),
        "Neva, Stalked by Nightmares": Behavior(triggers=(
            TriggerSpec("self_enter", "return_creature_enchantment_hand"),
            TriggerSpec("graveyard_from_battlefield", "add_plus_counters", "Enchantment",
                        then=(EffectSpec("scry"),)))),
        "Sol Ring": Behavior(mana_options=(mana("C", "C"),)),
        "Farseek": _search("Plains", "Island", "Swamp", "Mountain", tapped=True),
        "Nature's Lore": _search("Forest"),
        "Rampant Growth": _search(basic=True, tapped=True),
        "Wild Growth": _aura("G"),
        "Overgrowth": _aura("G", "G"),
        "Fertile Ground": Behavior(land_aura=LandAuraSpec(bonus_options=_options("WUBRG")), copyable=True),
        "Utopia Sprawl": Behavior(land_aura=LandAuraSpec(land_subtype="Forest", choose_color=True), copyable=True),
        "Dryad of the Ilysian Grove": Behavior(extra_land_plays=1, all_basic_land_types=True, copyable=True),
        "Sanctum Weaver": Behavior(mana_count_type="Enchantment", mana_count_colors=tuple("WUBRG"), copyable=True),
        "Herald of the Pantheon": Behavior(reduce_type="Enchantment", reduce_generic=1,
            triggers=(TriggerSpec("cast", "gain_life", "Enchantment"),)),
        "Jukai Naturalist": Behavior(reduce_type="Enchantment", reduce_generic=1, lifelink=True, copyable=True),
        "Sythis, Harvest's Hand": Behavior(triggers=(
            TriggerSpec("cast", "gain_life", "Enchantment", then=(EffectSpec("draw"),)),), copyable=True),
        "Mesa Enchantress": Behavior(triggers=(TriggerSpec("cast", "draw", "Enchantment", optional=True),)),
        "Verduran Enchantress": Behavior(triggers=(TriggerSpec("cast", "draw", "Enchantment", optional=True),)),
        "Satyr Enchanter": Behavior(draw_on_cast_type="Enchantment"),
        "Enchantress's Presence": Behavior(draw_on_cast_type="Enchantment", copyable=True),
        "Eidolon of Blossoms": Behavior(draw_on_enter_type="Enchantment", copyable=True),
        "Setessan Champion": Behavior(triggers=(TriggerSpec("enter", "add_plus_counters", "Enchantment",
            then=(EffectSpec("draw"),)),)),
        "Doubling Season": Behavior(token_multiplier=2, counter_multiplier=2, copyable=True),
        "Parallel Lives": Behavior(token_multiplier=2, copyable=True),
        "Anointed Procession": Behavior(token_multiplier=2, copyable=True),
        "Archon of Sun's Grace": Behavior(lifelink=True, anthems=(AnthemSpec(subject_subtype="Pegasus",
            keywords=("lifelink",)),), triggers=(TriggerSpec("enter", "create_token", "Enchantment", token=PEGASUS),)),
        "Sigil of the Empty Throne": Behavior(triggers=(TriggerSpec("cast", "create_token", "Enchantment", token=ANGEL),),
            copyable=True),
        "Song of the Worldsoul": Behavior(triggers=(TriggerSpec("cast", "populate"),), copyable=True),
        "Ondu Spiritdancer": Behavior(triggers=(TriggerSpec("enter", "copy_subject", "Enchantment",
            optional=True, once_each_turn=True),)),
        "Anikthea, Hand of Erebos": Behavior(triggers=(TriggerSpec("self_enter", "exile_enchantment_copy"),
            TriggerSpec("self_attack", "exile_enchantment_copy")), copyable=True),
    }
    # A colorless commander gives these cards no usable mana ability; a
    # colorless Command Tower is outside the current land preflight contract.
    if commander_colors:
        for name in ("Arcane Signet", "Command Tower"):
            result[name] = Behavior(mana_options=_options(commander_colors))
    return result


def evidence_digest(record: dict) -> str:
    """Pin rules-bearing fields, excluding printing identifiers and art."""
    keys = ("oracle_id", "name", "layout", "mana_cost", "type_line", "oracle_text",
            "color_identity", "colors", "keywords", "power", "toughness", "loyalty",
            "defense", "card_faces", "rulings")
    payload = {key: record[key] for key in keys if key in record}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class CuratedCatalog:
    catalog: CardCatalog
    behaviors: dict[str, Behavior]
    audit: dict[str, str]
    source_revision: str


def build_curated(repository: KnowledgeRepository, names: tuple[str, ...], commander: str) -> CuratedCatalog:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if manifest["schema_version"] != 1:
        raise ValueError("Unsupported curated manifest schema")
    checked = repository.audit(tuple(dict.fromkeys((commander, *names))))
    records = list({c["oracle_id"]: c for c in checked["cards"]}.values())
    by_name = {c["name"].casefold(): c for c in records}
    commander_record = by_name.get(commander.strip().casefold())
    identity = tuple(commander_record["color_identity"]) if commander_record else ()
    implementations = reviewed_behaviors(identity)
    rules_match = any(v["dataset"] == "comprehensive_rules" and v["sha256"] == RULEBOOK_SHA256
                      for v in repository.versions)
    metadata = EvidenceCatalog({"schema_version": 1, "provider": "scryfall",
                    "source_revision": repository.source_revision, "cards": records}).metadata_catalog()
    definitions, behaviors, status = [], {}, {}
    for name in dict.fromkeys((commander, *names)):
        record = by_name.get(name.strip().casefold())
        if record is None:
            status[name] = "ambiguous" if name in checked["ambiguous_imports"] else "unknown"
            continue
        canonical = record["name"]
        definition = metadata.resolve(canonical)
        expected = manifest["cards"].get(canonical)
        handler = implementations.get(canonical)
        if handler is None or expected is None:
            status[name] = "metadata_only"
        elif not rules_match or expected != evidence_digest(record):
            status[name] = "review_required"
        else:
            status[name] = "supported"
            definition = replace(definition, coverage=Coverage.SUPPORTED)
            behaviors[definition.card_id] = handler
        if not any(c.card_id == definition.card_id for c in definitions):
            definitions.append(definition)
    return CuratedCatalog(CardCatalog(tuple(definitions), review_provider=repository.review),
                          behaviors, status, repository.source_revision)


def main():
    import argparse
    from collections import Counter
    from .deck import parse_deck
    from .engine import Game, UnsupportedCardError
    from .pilot import DevelopmentPilot

    parser = argparse.ArgumentParser(description="Reviewed solo goldfish card catalog")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--deck", type=Path, required=True)
    parser.add_argument("--run", action="store_true", help="Run only if every main card and commander is supported")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--turns", type=int, default=8)
    parser.add_argument("--combat", action="store_true")
    args = parser.parse_args()
    try:
        repo = KnowledgeRepository(args.database)
        deck = parse_deck(args.deck.read_text(encoding="utf-8"))
        curated = build_curated(repo, deck.main + deck.candidates, deck.commanders[0])
        main_names = tuple(dict.fromkeys(deck.commanders + deck.main))
        audit = {"scope": SCOPE, "source_revision": curated.source_revision,
                 "deck_digest": deck.digest(), "unique_names": dict(Counter(curated.audit.values())),
                 "main_and_commander_cards": dict(Counter(curated.audit[n] for n in deck.commanders + deck.main)),
                 "main_and_commander_unique": dict(Counter(curated.audit[n] for n in main_names)),
                 "coverage": curated.audit}
        if args.run:
            try:
                game = Game(deck, curated.catalog, curated.behaviors, args.seed, combat=args.combat)
            except UnsupportedCardError as exc:
                print(json.dumps({**audit, "status": "preflight_rejected", "review": exc.review}, indent=2))
                return 2
            audit["trial"] = game.run(DevelopmentPilot(), args.turns)
        print(json.dumps(audit, indent=2))
        return 0
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
