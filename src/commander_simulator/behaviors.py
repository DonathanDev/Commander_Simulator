"""Explicit, bounded behavior primitives for curated goldfish fixtures."""
from dataclasses import dataclass
from .mana import ManaSource, ManaCost, Vector, SYMBOLS
from .characteristics import AnthemSpec, AnimationSpec, KEYWORDS

@dataclass(frozen=True)
class TokenSpec:
    name: str
    types: tuple[str, ...]
    colors: tuple[str, ...] = ()
    power: int | None = None
    toughness: int | None = None
    subtypes: tuple[str, ...] = ()
    pt_count_subtype: str | None = None
    supertypes: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.name.strip() or not self.types or not set(self.types) <= {"Creature", "Artifact", "Enchantment"}:
            raise ValueError("Unsupported token characteristics")
        if (not isinstance(self.supertypes, tuple) or not set(self.supertypes) <= {"Legendary"}
                or not isinstance(self.keywords, tuple) or not set(self.keywords) <= set(KEYWORDS)
                or len(set(self.keywords)) != len(self.keywords)
                or (self.keywords and "Creature" not in self.types)):
            raise ValueError("Invalid token supertype or keyword")
        if any(c not in SYMBOLS[:5] for c in self.colors):
            raise ValueError("Invalid token colors")
        if self.pt_count_subtype is not None:
            if ("Creature" not in self.types or not isinstance(self.pt_count_subtype, str)
                    or not self.pt_count_subtype.strip() or self.power is not None or self.toughness is not None):
                raise ValueError("Dynamic token requires a creature subtype count and no fixed P/T")
        elif "Creature" in self.types:
            if type(self.power) is not int or type(self.toughness) is not int or self.toughness <= 0:
                raise ValueError("Only fixed positive-toughness creature tokens supported")
        elif self.power is not None or self.toughness is not None:
            raise ValueError("Noncreature token cannot have power/toughness")

BASIC_LAND_TYPES = ("Plains", "Island", "Swamp", "Mountain", "Forest")

@dataclass(frozen=True)
class LandSearchSpec:
    """Search the library for lands of the stated quality; always shuffle."""
    basic_only: bool = False
    subtypes: tuple[str, ...] = ()
    enters_tapped: bool = False

    def __post_init__(self):
        if type(self.basic_only) is not bool or type(self.enters_tapped) is not bool:
            raise ValueError("Invalid land search flags")
        if (not isinstance(self.subtypes, tuple)
                or any(not isinstance(t, str) or not t.strip() for t in self.subtypes)
                or len(set(self.subtypes)) != len(self.subtypes)):
            raise ValueError("Invalid land search subtype filters")

@dataclass(frozen=True)
class LandEntrySpec:
    """Exactly one supported conditional tapped-entry replacement."""
    pay_life: int = 0
    reveal_subtypes: tuple[str, ...] = ()
    basic_count: int = 0

    def __post_init__(self):
        if (type(self.pay_life) is not int or not 0 <= self.pay_life <= 10
                or type(self.basic_count) is not int or not 0 <= self.basic_count <= 10):
            raise ValueError("Invalid land entry requirement")
        if (not isinstance(self.reveal_subtypes, tuple)
                or len(set(self.reveal_subtypes)) != len(self.reveal_subtypes)
                or any(t not in BASIC_LAND_TYPES for t in self.reveal_subtypes)):
            raise ValueError("Invalid reveal land types")
        if sum(bool(v) for v in (self.pay_life, self.reveal_subtypes, self.basic_count)) != 1:
            raise ValueError("Exactly one conditional land entry requirement")


@dataclass(frozen=True)
class LandAuraSpec:
    """Controlled-land Aura that adds mana when the enchanted land taps for mana."""
    land_subtype: str | None = None
    bonus_options: tuple[Vector, ...] = ()
    choose_color: bool = False

    def __post_init__(self):
        if self.land_subtype is not None and (
                not isinstance(self.land_subtype, str) or not self.land_subtype.strip()):
            raise ValueError("Invalid enchant land subtype")
        if type(self.choose_color) is not bool or not isinstance(self.bonus_options, tuple):
            raise ValueError("Invalid land Aura bonus")
        if self.choose_color == bool(self.bonus_options):
            raise ValueError("Specify fixed/selectable bonus options OR a color chosen at entry")
        if self.bonus_options:
            ManaSource("validate-aura", self.bonus_options)

TARGETED_EFFECTS = frozenset({"exile_enchantment_copy", "return_graveyard_hand",
                              "return_creature_enchantment_hand", "return_enchantment_top", "return_enchantment_battlefield", "return_creature_planeswalker_battlefield"})

@dataclass(frozen=True)
class ActivationSpec:
    """One authored mana payment with an optional source cost and typed target."""
    mana_cost: str
    effect: str
    tap_source: bool = False
    exile_source: bool = False
    sacrifice_other_enchantment: bool = False
    sacrifice_source: bool = False

    def __post_init__(self):
        ManaCost.parse(self.mana_cost)
        if (any(type(v) is not bool for v in (self.tap_source,self.exile_source,
                self.sacrifice_other_enchantment,self.sacrifice_source))
                or self.effect not in {"return_graveyard_hand", "return_enchantment_top", "animate_land",
                                       "self_indestructible", "tutor_enchantment_top", "equip", "whip_reanimate"}
                or self.sacrifice_other_enchantment != (self.effect == "self_indestructible")
                or self.sacrifice_source != (self.effect == "tutor_enchantment_top")
                or (self.effect == "whip_reanimate" and not self.tap_source)
                or (self.tap_source or self.exile_source if self.effect in
                    {"animate_land","self_indestructible","tutor_enchantment_top","equip"}
                    else self.tap_source == self.exile_source)):
            raise ValueError("Unsupported activation")


@dataclass(frozen=True)
class MillRecoverySpec:
    mana_cost: str
    life_cost: int

    def __post_init__(self):
        ManaCost.parse(self.mana_cost)
        if type(self.life_cost) is not int or not 1 <= self.life_cost <= 10:
            raise ValueError("Invalid recovery life cost")


@dataclass(frozen=True)
class EffectSpec:
    effect: str
    amount: int = 1
    token: TokenSpec | None = None
    land_search: LandSearchSpec | None = None
    mill_recovery: MillRecoverySpec | None = None
    counter_name: str | None = None

    def __post_init__(self):
        if self.effect not in ("composer_place", "draw", "gain_life", "create_token", "populate", "mill",
                               "discard", "return_graveyard_hand", "exile_enchantment_copy",
                               "copy_subject", "add_plus_counters", "add_minus_counters", "search_land", "scry", "return_land_hand", "search_graveyard",
                               "mill_recover", "return_creature_enchantment_hand", "return_enchantment_top", "return_distinct_permanents", "return_enchantment_battlefield", "add_named_counters", "team_counters_vigilance", "animate_self", "destroy_nonenchantment_creatures", "copy_distinct_tokens", "team_deathtouch",
                               "opponent_nonland_destroy", "opponent_sacrifice_creature_planeswalker", "opponent_discard",
                               "return_creature_planeswalker_battlefield", "helvault_exile", "grasp_exile", "opponent_nonland_exile", "team_hexproof_indestructible", "opponent_team_minus_pt", "whip_delayed_exile"):
            raise ValueError("Unsupported effect")
        if (self.effect == "add_named_counters") != (self.counter_name is not None):
            raise ValueError("Named counter effect requires a counter name")
        if self.counter_name is not None and (not isinstance(self.counter_name, str) or not self.counter_name.strip()):
            raise ValueError("Invalid counter name")
        if type(self.amount) is not int or not 1 <= self.amount <= 10:
            raise ValueError("Invalid effect amount")
        if (self.effect == "create_token") != (self.token is not None):
            raise ValueError("Token template required only for create_token")
        if (self.effect == "search_land") != isinstance(self.land_search, LandSearchSpec) or (self.effect != "search_land" and self.land_search is not None):
            raise ValueError("Land search effect requires a search specification")
        if (self.effect == "mill_recover") != isinstance(self.mill_recovery, MillRecoverySpec) or (self.effect != "mill_recover" and self.mill_recovery is not None):
            raise ValueError("Mill recovery requires a payment specification")
        if self.effect in TARGETED_EFFECTS | {"populate", "copy_subject", "scry", "return_land_hand", "search_graveyard", "return_distinct_permanents"} and self.amount != 1:
            raise ValueError("Single-object effect requires amount 1")

@dataclass(frozen=True)
class TriggerSpec:
    event: str
    effect: str
    subject_type: str | None = None
    amount: int = 1
    token: TokenSpec | None = None
    other_only: bool = False
    nontoken_only: bool = False
    then: tuple[EffectSpec, ...] = ()
    optional: bool = False
    once_each_turn: bool = False
    land_search: LandSearchSpec | None = None
    mill_recovery: MillRecoverySpec | None = None
    counter_name: str | None = None
    modes: tuple[EffectSpec, ...] = ()
    cast_entry_only: bool = False

    def __post_init__(self):
        if type(self.cast_entry_only) is not bool or (self.cast_entry_only and self.event != "self_enter"):
            raise ValueError("Cast entry condition requires self-enter")
        if any(type(x) is not bool for x in (self.other_only, self.nontoken_only,
                                              self.optional, self.once_each_turn)):
            raise ValueError("Trigger flags must be boolean")
        if self.event in ("self_enter", "self_attack", "self_dies", "self_upkeep", "self_first_main") and self.other_only:
            raise ValueError("Self-entry trigger cannot exclude itself")
        if self.event not in ("cast", "enter", "self_enter", "attack", "self_attack", "dies", "self_dies", "self_upkeep", "self_first_main", "graveyard_from_battlefield", "saga_chapter", "opponent_creature_enter", "self_end"):
            raise ValueError("Unsupported trigger event")
        if self.event == "saga_chapter" and (self.subject_type is not None or self.other_only or self.nontoken_only or self.once_each_turn):
            raise ValueError("Saga chapter has no separate subject filter")
        if self.event in ("self_upkeep", "self_first_main") and (self.subject_type is not None or self.nontoken_only):
            raise ValueError("Phase triggers do not filter a separate event subject")
        if self.effect == "choose_mode":
            if (not isinstance(self.modes, tuple) or len(self.modes) < 2
                    or any(not isinstance(e, EffectSpec) or e.effect in TARGETED_EFFECTS | {"copy_subject"} for e in self.modes)
                    or self.optional or self.once_each_turn or self.then or self.amount != 1
                    or any(x is not None for x in (self.token, self.land_search, self.mill_recovery, self.counter_name))):
                raise ValueError("Unsupported modal trigger")
        else:
            if self.modes:
                raise ValueError("Modes require choose_mode")
            EffectSpec(self.effect, self.amount, self.token, self.land_search, self.mill_recovery, self.counter_name)
        if not isinstance(self.then, tuple) or any(not isinstance(e, EffectSpec) for e in self.then):
            raise ValueError("Invalid compound effect")
        if self.then and (self.effect in TARGETED_EFFECTS | {"copy_subject"}
                          or any(e.effect in TARGETED_EFFECTS | {"copy_subject", "add_plus_counters", "add_minus_counters", "add_named_counters"} for e in self.then)):
            raise ValueError("Targeted or subject-copy compound effects not implemented")
        if self.effect == "copy_subject" and self.event not in ("enter", "self_enter"):
            raise ValueError("Subject copy requires entrance event")
        if self.once_each_turn and (not self.optional or self.effect != "copy_subject"):
            raise ValueError("Once-per-turn currently supported only for optional subject copy")

    def effects(self, mode_index: int | None = None) -> tuple[EffectSpec, ...]:
        if self.modes:
            return self.modes if mode_index is None else (self.modes[mode_index],)
        return (EffectSpec(self.effect, self.amount, self.token, self.land_search, self.mill_recovery, self.counter_name),) + self.then

@dataclass(frozen=True)
class Behavior:
    mana_options: tuple[Vector, ...] = ()
    paid_mana_options: tuple[Vector, ...] = ()
    enters_tapped: bool = False
    haste: bool = False
    draw_on_cast_type: str | None = None
    draw_on_enter_type: str | None = None
    draw_on_resolve: int = 0
    draw_on_self_enter: int = 0
    mana_count_type: str | None = None
    mana_count_colors: tuple[str, ...] = ()
    reduce_type: str | None = None
    reduce_generic: int = 0
    triggers: tuple[TriggerSpec, ...] = ()
    token_multiplier: int = 1
    copyable: bool = False
    resolve_effects: tuple[EffectSpec, ...] = ()
    vigilance: bool = False
    lifelink: bool = False
    indestructible: bool = False
    anthems: tuple[AnthemSpec, ...] = ()
    counter_multiplier: int = 1
    extra_land_plays: int = 0
    all_basic_land_types: bool = False
    land_aura: LandAuraSpec | None = None
    land_entry: LandEntrySpec | None = None
    cycling_generic: int = 0
    activation: ActivationSpec | None = None
    animation: AnimationSpec | None = None
    pt_count_subtype: str | None = None
    uncounterable_types: tuple[str, ...] = ()
    land_mana_echo: bool = False
    reduce_by_noncreature_enchantment_mv: bool = False
    trample: bool = False
    flying: bool = False
    menace: bool = False
    deathtouch: bool = False
    saga_chapters: tuple[TriggerSpec, ...] = ()
    cycling_cost: str | None = None
    shroud: bool = False
    hexproof: bool = False
    shroud_other_enchantments: bool = False
    shroud_enchanted_creatures: bool = False
    hexproof_other_permanents: bool = False
    equipment_keywords: tuple[str, ...] = ()
    equip_cost: str | None = None
    play_lands_from_top: bool = False
    opponent_creatures_enter_tapped: bool = False
    attack_tax: int = 0
    attack_tax_enchantments: bool = False

    def __post_init__(self):
        if type(self.attack_tax) is not int or not 0 <= self.attack_tax <= 10:
            raise ValueError("Invalid attack tax")
        if (not isinstance(self.saga_chapters, tuple) or len(self.saga_chapters) > 10
                or any(not isinstance(t, TriggerSpec) or t.event != "saga_chapter" for t in self.saga_chapters)
                or any(isinstance(t, TriggerSpec) and t.event == "saga_chapter" for t in self.triggers)):
            raise ValueError("Saga chapters must be a separate ordered tuple")
        if (not isinstance(self.uncounterable_types, tuple)
                or not set(self.uncounterable_types) <= {"Creature", "Enchantment"}):
            raise ValueError("Unsupported counter protection")
        if self.animation is not None and not isinstance(self.animation, AnimationSpec):
            raise ValueError("Invalid animation specification")
        if self.pt_count_subtype is not None and (not isinstance(self.pt_count_subtype, str)
                or not self.pt_count_subtype.strip()):
            raise ValueError("Invalid characteristic-defining subtype")
        if self.activation is not None and not isinstance(self.activation, ActivationSpec):
            raise ValueError("Invalid activation specification")
        if self.land_entry is not None and (not isinstance(self.land_entry, LandEntrySpec) or self.enters_tapped):
            raise ValueError("Conditional land entry cannot combine with unconditional tapped entry")
        if (not isinstance(self.equipment_keywords, tuple)
                or not set(self.equipment_keywords) <= set(KEYWORDS)
                or bool(self.equipment_keywords) != (self.equip_cost is not None)
                or (self.equip_cost is not None and self.activation is not None)):
            raise ValueError("Invalid equipment behavior")
        if self.equip_cost is not None:
            ManaCost.parse(self.equip_cost)
        if self.cycling_cost is not None:
            if not isinstance(self.cycling_cost, str) or self.cycling_generic:
                raise ValueError("Use a single fixed cycling cost")
            ManaCost.parse(self.cycling_cost)
        if type(self.cycling_generic) is not int or not 0 <= self.cycling_generic <= 10:
            raise ValueError("Invalid cycling cost")
        if type(self.extra_land_plays) is not int or not 0 <= self.extra_land_plays <= 10:
            raise ValueError("Invalid extra land play allowance")
        if type(self.all_basic_land_types) is not bool:
            raise ValueError("Invalid all-basic-land-types flag")
        if self.land_aura is not None and not isinstance(self.land_aura, LandAuraSpec):
            raise ValueError("Invalid land Aura specification")
        if any(type(x) is not bool for x in (self.haste, self.vigilance, self.lifelink,
                                              self.indestructible, self.trample, self.flying, self.menace, self.deathtouch, self.land_mana_echo,
                                              self.reduce_by_noncreature_enchantment_mv, self.shroud, self.hexproof,
                                              self.shroud_other_enchantments, self.shroud_enchanted_creatures,
                                              self.hexproof_other_permanents, self.play_lands_from_top,
                                              self.opponent_creatures_enter_tapped, self.attack_tax_enchantments)):
            raise ValueError("Invalid keyword flag")
        if not isinstance(self.anthems, tuple) or any(not isinstance(a, AnthemSpec) for a in self.anthems):
            raise ValueError("Invalid anthem specification")
        if type(self.counter_multiplier) is not int or not 1 <= self.counter_multiplier <= 10:
            raise ValueError("Invalid counter multiplier")
        if (not isinstance(self.resolve_effects, tuple)
                or any(not isinstance(e, EffectSpec) or e.effect in TARGETED_EFFECTS | {"copy_subject", "add_plus_counters", "add_minus_counters", "add_named_counters", "animate_self"}
                       for e in self.resolve_effects)):
            raise ValueError("Only untargeted resolution effects without a permanent source supported")
        if type(self.copyable) is not bool:
            raise ValueError("Copy safety flag must be boolean")
        if any(not isinstance(a, TriggerSpec) for a in self.triggers):
            raise ValueError("Invalid trigger specification")
        if type(self.token_multiplier) is not int or not 1 <= self.token_multiplier <= 10:
            raise ValueError("Invalid token creation multiplier")
        if bool(self.mana_count_type) != bool(self.mana_count_colors):
            raise ValueError("Count-based mana requires both type and color choices")
        if any(len(c) != 1 or c not in SYMBOLS for c in self.mana_count_colors):
            raise ValueError("Invalid count-based mana symbol")
        if (self.mana_options or self.paid_mana_options) and self.mana_count_type:
            raise ValueError("Use either fixed or count-based mana for a source")
        if type(self.reduce_generic) is not int or not 0 <= self.reduce_generic <= 10:
            raise ValueError("Invalid generic reducer")
        if bool(self.reduce_type) != bool(self.reduce_generic):
            raise ValueError("Reduction needs both a spell type and positive amount")
        if self.mana_options or self.paid_mana_options:
            ManaSource("validate", self.mana_options, paid_options=self.paid_mana_options)
        if any(type(n) is not int or not 0 <= n <= 10
               for n in (self.draw_on_resolve, self.draw_on_self_enter)):
            raise ValueError("Draw primitives require 0–10 cards")


    def triggered_abilities(self) -> tuple[TriggerSpec, ...]:
        """Translate legacy draw fields into the same stack-backed primitives."""
        result = list(self.triggers)
        if self.draw_on_cast_type:
            result.append(TriggerSpec("cast", "draw", self.draw_on_cast_type))
        if self.draw_on_enter_type:
            result.append(TriggerSpec("enter", "draw", self.draw_on_enter_type))
        if self.draw_on_self_enter:
            result.append(TriggerSpec("self_enter", "draw", amount=self.draw_on_self_enter))
        return tuple(result)
