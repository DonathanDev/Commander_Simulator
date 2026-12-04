"""Deterministic solo turn engine with bounded triggers, tokens and unblocked combat."""
from collections import Counter
from dataclasses import dataclass, asdict, replace
import hashlib
import json
import random
from .behaviors import Behavior, TokenSpec, EffectSpec, TARGETED_EFFECTS, BASIC_LAND_TYPES, LandAuraSpec, LandSearchSpec, LandEntrySpec, ActivationSpec, TriggerSpec
from .events import RulesEvent, StackItem, LinkedExile, DelayedExile
from .characteristics import (battlefield_characteristics, battlefield_types, battlefield_supertypes,
                              battlefield_subtypes, TemporaryAnimation, battlefield_keywords)
from .cards import CardCatalog, CardDefinition, Coverage
from .deck import Deck
from .game_state import CardInstance, GameState, Phase, Zone
from .mana import ManaSource, ManaCost, Payment, ZERO, SYMBOLS, mana, plan_payment
from .opening import opening, LandPolicy

@dataclass(frozen=True)
class Action:
    kind: str
    instance_id: str
    payment: Payment | None = None
    target_id: str | None = None
    chosen_color: str | None = None
    sacrifice_id: str | None = None
    land_from_library: bool = False

class UnsupportedCardError(ValueError):
    """Structured preflight failure; safe to hand to a separate reviewer."""
    def __init__(self, names: tuple[str, ...], review: dict):
        self.names = names
        self.review = review
        super().__init__("Unsupported in strict turn engine: " + ", ".join(names))

class Game:
    def __init__(self, deck: Deck, catalog: CardCatalog,
                 behaviors: dict[str, Behavior], seed: int,
                 *, fixed_order: tuple[str, ...] | None = None,
                 policy: LandPolicy = LandPolicy(),
                 token_limit: int = 8192, stack_limit: int = 50000, combat: bool = False):
        if type(combat) is not bool:
            raise ValueError("Combat option must be boolean")
        if type(token_limit) is not int or not 1 <= token_limit <= 50000:
            raise ValueError("Invalid token limit")
        if type(stack_limit) is not int or not 1 <= stack_limit <= 100000:
            raise ValueError("Invalid stack limit")
        deck.validate()
        names = deck.main + deck.commanders
        definitions = {}
        unsupported = []
        for name in sorted(set(names)):
            try:
                definition = catalog.resolve(name)
                definitions[name] = definition
            except ValueError:
                unsupported.append(name)
                continue
            if definition.coverage != Coverage.SUPPORTED or definition.card_id not in behaviors:
                unsupported.append(name)
        if unsupported:
            raise UnsupportedCardError(tuple(unsupported), catalog.review_context(
                tuple(unsupported), "Which card behaviors must be implemented or reviewed before simulation?"))
        identity = set(definitions[deck.commanders[0]].color_identity)
        for definition in definitions.values():
            if not set(definition.color_identity) <= identity:
                raise ValueError(f"Outside commander color identity: {definition.name}")
            types = set(definition.types)
            b = behaviors[definition.card_id]
            if bool(b.saga_chapters) != ("Saga" in definition.subtypes):
                raise ValueError(f"Saga requires authored chapter abilities: {definition.name}")
            if (b.land_entry is not None or b.cycling_generic) and not definition.is_land:
                raise ValueError(f"Land-only entry or cycling behavior: {definition.name}")
            if b.land_aura is not None and (types != {"Enchantment"} or "Aura" not in definition.subtypes
                    or b.mana_options or b.paid_mana_options or b.mana_count_type or b.enters_tapped or b.all_basic_land_types):
                raise ValueError(f"Unsupported land Aura behavior: {definition.name}")
            if not definition.is_land and not types & {"Sorcery", "Instant"} and (b.draw_on_resolve or b.resolve_effects):
                raise ValueError(f"Unsupported permanent resolution draw: {definition.name}")
            if b.equip_cost is not None and ("Artifact" not in types or "Equipment" not in definition.subtypes):
                raise ValueError(f"Equipment behavior requires Equipment artifact: {definition.name}")
            if definition.is_land:
                if types != {"Land"} or not (b.mana_options or b.paid_mana_options or b.mana_count_type or set(definition.subtypes) & set(BASIC_LAND_TYPES)) or b.draw_on_resolve or b.resolve_effects:
                    raise ValueError(f"Unsupported land behavior: {definition.name}")
            else:
                definition.fixed_cost()
                if types == {"Instant"} and not (b.resolve_effects or b.draw_on_resolve):
                    raise ValueError(f"Unsupported instant without authored resolution: {definition.name}")
                if not (types <= {"Creature", "Artifact", "Enchantment"}
                        or types in ({"Sorcery"}, {"Instant"})):
                    raise ValueError(f"Unsupported spell type: {definition.name}")
                if types in ({"Sorcery"}, {"Instant"}) and (b.mana_options or b.paid_mana_options or b.enters_tapped or b.haste
                        or b.draw_on_self_enter or b.draw_on_cast_type or b.draw_on_enter_type
                        or b.mana_count_type or b.reduce_type or b.triggers or b.token_multiplier != 1
                        or b.anthems or b.counter_multiplier != 1 or b.vigilance or b.lifelink or b.indestructible
                        or b.extra_land_plays or b.all_basic_land_types or b.land_aura or b.activation
                        or b.animation or b.pt_count_subtype or b.uncounterable_types
                        or b.land_mana_echo or b.trample or b.flying or b.menace or b.deathtouch or b.saga_chapters
                        or b.shroud or b.hexproof or b.shroud_other_enchantments or b.shroud_enchanted_creatures
                        or b.hexproof_other_permanents or b.equip_cost is not None
                        or b.play_lands_from_top or b.opponent_creatures_enter_tapped
                        or b.attack_tax or b.attack_tax_enchantments):
                    raise ValueError(f"Unsupported nonpermanent spell behavior: {definition.name}")
        if definitions[deck.commanders[0]].is_land:
            raise ValueError("Land commander unsupported")

        if fixed_order is not None:
            if Counter(fixed_order) != Counter(deck.main):
                raise ValueError("Fixed draw order must contain exactly the main deck")
            hand, library = fixed_order[:7], fixed_order[7:]
            attempts, bottomed = (hand,), ()
        else:
            lands = frozenset(n for n in deck.main if definitions[n].is_land)
            result = opening(deck, lands, seed, policy)
            hand, library = result.hand, result.library
            attempts, bottomed = result.attempts, result.bottomed

        cards = {}
        zones = {z: [] for z in Zone}
        for index, (zone, name) in enumerate(
                [(Zone.HAND, n) for n in hand] +
                [(Zone.LIBRARY, n) for n in library] +
                [(Zone.COMMAND, deck.commanders[0])]):
            instance_id = f"card-{index:03}"
            cards[instance_id] = CardInstance(instance_id, definitions[name])
            zones[zone].append(instance_id)
        commander_id = zones[Zone.COMMAND][0]
        self.state = GameState(cards, zones, commander_id)
        self.behaviors = dict(behaviors)
        self.catalog = catalog
        data = [
            (asdict(d), asdict(behaviors[d.card_id]))
            for d in sorted(definitions.values(), key=lambda value: value.card_id)]
        self.card_data_digest = hashlib.sha256(
            json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.seed = seed
        self._shuffle_rng = random.Random(f"library-shuffle:{seed}")
        self.deck_digest = deck.digest()
        self.initial_zones = {z.value: list(ids) for z, ids in zones.items()}
        self.events = []
        self.stack: list[StackItem] = []
        self.linked_exiles: list[LinkedExile] = []
        self.delayed_exiles: list[DelayedExile] = []
        self.combat_enabled = combat
        self._combat_turn = -1
        self._commander_pending: tuple[Zone, int] | None = None
        self._pending_triggers: list[StackItem] = []
        self._resolving = False
        self._current_item: StackItem | None = None
        self._draw_failed = False
        self._once_used: set[tuple[int, str, int, int]] = set()
        self.token_limit = token_limit
        self.stack_limit = stack_limit
        self._next_item = 0
        self._next_token = 0
        self._pilot = None
        self.snapshots = []
        self._last_library_reveal: tuple[bool, str | None, int | None] = (False, None, None)
        self.state.assert_invariants()
        self.emit("opening", hand=list(hand), attempts=[list(a) for a in attempts],
                  bottomed=list(bottomed), fixed_order=fixed_order is not None)

    def emit(self, kind: str, **payload):
        self.events.append({"sequence": len(self.events), "turn": self.state.turn,
                            "phase": self.state.phase.value, "kind": kind, **payload})

    def request_review(self, instance_ids: tuple[str, ...], question: str) -> dict:
        """Stop a trial on a newly encountered unsupported interaction.
        
        Future handlers should call this before making an uncertain state change.
        No response from a model is executed automatically.
        """
        if self.state.outcome:
            raise ValueError("Cannot request review in a finished trial")
        names = tuple(dict.fromkeys(self.state.definition(i).name for i in instance_ids))
        evidence = self.catalog.review_context(names, question)
        self.state.outcome = "review_required"
        self.emit("review_required", instance_ids=list(instance_ids), evidence=evidence,
                  context={"seed": self.seed, "card_data_digest": self.card_data_digest,
                           "state": self.snapshot(), "pending_stack": [asdict(i) for i in self.stack],
                           "waiting_triggers": [asdict(i) for i in self._pending_triggers],
                           "linked_exiles": [asdict(i) for i in self.linked_exiles],
                           "delayed_exiles": [asdict(i) for i in self.delayed_exiles],
                           "resolving_item": asdict(self._current_item) if self._current_item else None,
                           "zones": {z.value: list(ids) for z, ids in self.state.zones.items()},
                           "permanents": [{"instance_id": i, "name": self.state.definition(i).name,
                                           "is_token": self.state.cards[i].is_token,
                                           **asdict(self.state.permanents[i])}
                                          for i in self.state.zones[Zone.BATTLEFIELD]]})
        return evidence

    def behavior(self, instance_id: str) -> Behavior:
        return self.behaviors[self.state.definition(instance_id).card_id]

    def _supported_layout(self, instance_id):
        d = self.state.definition(instance_id)
        return d.layout == "normal" or (d.layout == "saga" and bool(self.behavior(instance_id).saga_chapters))

    def enter_phase(self, phase: Phase):
        if self.stack or self._pending_triggers or self._resolving:
            raise ValueError("Cannot advance phase with a pending stack")
        if self.state.mana_pool != ZERO:
            self.emit("mana_emptied", amount=list(self.state.mana_pool))
        self.state.mana_pool = ZERO
        self.state.phase = phase
        self.emit("phase")
        if phase in (Phase.UPKEEP, Phase.MAIN1) and not self.state.outcome:
            event = "upkeep" if phase == Phase.UPKEEP else "first_main"
            if phase == Phase.MAIN1:
                self._advance_sagas()
            self._queue_triggers(RulesEvent(event, tuple(self.state.permanents)), defer=True)
            self.resolve_stack()
        elif phase == Phase.END and not self.state.outcome:
            self._queue_delayed_exiles()
            self.resolve_stack()

    def _queue_delayed_exiles(self):
        due = tuple(x for x in self.delayed_exiles if x.due_turn <= self.state.turn)
        for link in due:
            if len(self._pending_triggers) + len(self.stack) >= self.stack_limit:
                self._cap("stack_cap", limit=self.stack_limit, stage="delayed_exile")
                return
            self.delayed_exiles.remove(link)
            item = StackItem(self._next_item, "trigger", link.source_id, link.target_id,
                             "self_end", TriggerSpec("self_end", "whip_delayed_exile"),
                             link.source_version, link.target_version)
            self._next_item += 1
            self._pending_triggers.append(item)
            self.emit("delayed_exile_trigger", item_id=item.item_id, **asdict(link))

    def opponent_entry_tapped(self, types):
        """Static query for a future opponent entry; no opponent permanents created."""
        return "Creature" in types and any(self.behavior(i).opponent_creatures_enter_tapped
                                           for i in self.state.permanents)

    def opponent_attack_tax(self, *, planeswalker=False):
        """Current generic mana tax per opposing attacker at this player/planeswalker."""
        enchantments = sum("Enchantment" in t for t in battlefield_types(self).values())
        return sum((0 if planeswalker else self.behavior(i).attack_tax)
                   + (enchantments if self.behavior(i).attack_tax_enchantments else 0)
                   for i in self.state.permanents)

    def draw(self, *, extra: bool = False, source: str | None = None):
        s = self.state
        if s.outcome:
            return
        if not s.zones[Zone.LIBRARY]:
            if self._resolving:
                self._draw_failed = True
                self.emit("draw_failed", source_id=source)
            else:
                s.outcome = "deck_out"
                self.emit("deck_out")
            return
        # Draws occur one at a time, including multi-card instructions (CR 121.2).
        self._observe_revealed_library_top()
        instance = s.zones[Zone.LIBRARY][0]
        s.move(instance, Zone.LIBRARY, Zone.HAND)
        s.extra_draws += int(extra)
        self.emit("draw", instance_id=instance, name=s.definition(instance).name,
                  extra=extra, source_id=source)
        self._observe_revealed_library_top()

    def _library_reveal_active(self) -> bool:
        return any(self.behavior(i).play_lands_from_top for i in self.state.permanents)

    def revealed_library_top(self) -> str | None:
        """The publicly revealed top card, never a peek into a hidden library."""
        library = self.state.zones[Zone.LIBRARY]
        return library[0] if library and self._library_reveal_active() else None

    def _observe_revealed_library_top(self, *, force: bool = False):
        """Emit a changed reveal at a stable rules point, not during a special action."""
        s = self.state
        active = self._library_reveal_active()
        library = s.zones[Zone.LIBRARY]
        top = library[0] if active and library else None
        version = s.zone_versions[top] if top is not None else None
        current = (active, top, version)
        if current != self._last_library_reveal or (force and active):
            self._last_library_reveal = current
            self.emit("library_top_reveal", active=active, instance_id=top,
                      name=s.definition(top).name if top is not None else None,
                      zone_version=version)

    def land_play_limit(self) -> int:
        return 1 + sum(self.behavior(i).extra_land_plays for i in self.state.permanents)

    def _all_basic_types_active(self) -> bool:
        return any(self.behavior(i).all_basic_land_types for i in self.state.permanents)

    def land_types(self, instance_id: str) -> frozenset[str]:
        """Effective battlefield land subtypes; library metadata stays unchanged."""
        s = self.state
        d = s.definition(instance_id)
        types = frozenset(d.subtypes)
        if d.is_land and instance_id in s.permanents and self._all_basic_types_active():
            return types | frozenset(BASIC_LAND_TYPES)
        return types

    def can_target(self, instance_id, *, by_opponent=False, keywords=None):
        """Check authored battlefield targeting restrictions for a controller."""
        if instance_id not in self.state.permanents:
            return False
        flags = (battlefield_keywords(self) if keywords is None else keywords)[instance_id]
        return "shroud" not in flags and not (by_opponent and "hexproof" in flags)

    def activation_spec(self, instance_id):
        b = self.behavior(instance_id)
        return b.activation or (ActivationSpec(b.equip_cost, "equip") if b.equip_cost is not None else None)

    def _aura_target_legal(self, spec: LandAuraSpec, target: str | None,
                           version: int | None = None, *, all_types: bool | None = None,
                           targeted=False, keywords=None) -> bool:
        s = self.state
        if target not in s.permanents or not s.definition(target).is_land:
            return False
        if version is not None and s.zone_versions[target] != version:
            return False
        if targeted and not self.can_target(target, keywords=keywords):
            return False
        if spec.land_subtype is None or spec.land_subtype in s.definition(target).subtypes:
            return True
        return spec.land_subtype in BASIC_LAND_TYPES and (
            self._all_basic_types_active() if all_types is None else all_types)

    def _noncast_aura_attachment(self, instance: str, spec: LandAuraSpec):
        """Choose a legal existing land as the Aura enters, without targeting.

        No former attachment or chosen color is inherited by a new object.
        Call before any members of a simultaneous entry batch move.
        """
        s = self.state
        candidates = tuple(i for i in s.zones[Zone.BATTLEFIELD]
                           if self._aura_target_legal(spec, i))
        if not candidates:
            return None
        choose = getattr(self._pilot, "choose_aura_attachment", None)
        target = choose(self, instance, candidates) if choose else candidates[0]
        if target not in candidates:
            raise ValueError("Invalid mandatory Aura attachment choice")
        color = None
        if spec.choose_color:
            choose_color = getattr(self._pilot, "choose_aura_color", None)
            color = choose_color(self, instance, target, None) if choose_color else "G"
            if color not in SYMBOLS[:5]:
                raise ValueError("Illegal Aura entry color")
        return target, s.zone_versions[target], color

    def _record_attachment(self, instance: str, attachment):
        target, version, color = attachment
        self.emit("attach", instance_id=instance, target_id=target,
                  target_version=version, chosen_color=color)

    def _attached_land_bonuses(self, all_types: bool) -> dict:
        s = self.state
        bonuses = {}
        for i, p in s.permanents.items():
            spec = self.behavior(i).land_aura
            if spec is None or not self._aura_target_legal(
                    spec, p.attached_to, p.attached_to_version, all_types=all_types):
                continue
            options = (mana(p.chosen_color),) if spec.choose_color and p.chosen_color else spec.bonus_options
            if not options:
                continue
            bonuses.setdefault(p.attached_to, []).append(options)
        return bonuses

    def sources(self) -> tuple[ManaSource, ...]:
        s = self.state
        battlefield = s.zones[Zone.BATTLEFIELD]
        sources = []
        stats = battlefield_characteristics(self)
        effective = battlefield_types(self)
        all_types = self._all_basic_types_active()
        bonuses = self._attached_land_bonuses(all_types)
        echoes = sum(self.behavior(i).land_mana_echo for i in battlefield)
        for i in battlefield:
            b = self.behavior(i)
            options = b.mana_options
            paid_options = b.paid_mana_options
            if b.mana_count_type:
                count = sum(b.mana_count_type in effective[j] for j in battlefield)
                options = tuple(mana(*([symbol] * count)) for symbol in b.mana_count_colors) if count else ()
            if s.definition(i).is_land:
                # Adding a type grants an intrinsic tap ability, without
                # removing previously authored abilities or original types.
                types = BASIC_LAND_TYPES if all_types else s.definition(i).subtypes
                options = tuple(sorted(set(options) | {
                    mana(c) for t, c in zip(BASIC_LAND_TYPES, SYMBOLS[:5]) if t in types}))
                # Apply mana triggers independently to each ability's output.
                # A paid ability must still pay its input before any rider.
                def expand(base_options):
                    if echoes:
                        expanded = set()
                        for base in base_options:
                            produced = tuple(n for n, amount in enumerate(base) if amount)
                            if len(produced) == 1:
                                expanded.add(tuple(v + (echoes if n == produced[0] else 0)
                                                   for n, v in enumerate(base)))
                            else:
                                choices = {base}
                                for _ in range(echoes):
                                    choices = {tuple(v + (n == color) for n, v in enumerate(option))
                                               for option in choices for color in produced}
                                expanded.update(choices)
                        base_options = tuple(sorted(expanded))
                    for choices in bonuses.get(i, ()):
                        base_options = tuple(sorted({tuple(a + b for a, b in zip(base, bonus))
                                                    for base in base_options for bonus in choices}))
                    return base_options
                options = expand(options)
                paid_options = expand(paid_options)
            if options or paid_options:
                sources.append(ManaSource(
                    i, options, tapped=s.permanents[i].tapped,
                    creature=i in stats,
                    summoning_sick=s.permanents[i].entered_turn == s.turn,
                    haste="haste" in stats[i].keywords if i in stats else b.haste,
                    paid_options=paid_options))
        return tuple(sources)

    def casting_cost(self, instance_id: str) -> ManaCost:
        """Compute the total cost against current effective battlefield types."""
        s = self.state
        d = s.definition(instance_id)
        cost = d.fixed_cost()
        if instance_id in s.zones[Zone.COMMAND]:
            cost = cost.add_generic(2 * s.commander_casts)
        reduction = sum(self.behavior(j).reduce_generic for j in s.permanents
                        if self.behavior(j).reduce_type in d.types)
        if self.behavior(instance_id).reduce_by_noncreature_enchantment_mv:
            reduction += sum(s.definition(j).fixed_cost().total
                             for j, types in battlefield_types(self).items()
                             if "Enchantment" in types and "Creature" not in types
                             and s.definition(j).mana_cost is not None)
        return cost.reduce_generic(reduction)

    def legal_actions(self) -> tuple[Action, ...]:
        s = self.state
        if s.outcome or self.stack or self._pending_triggers or self._resolving or s.phase not in (Phase.MAIN1, Phase.MAIN2):
            return ()
        actions = []
        sources = self.sources()
        payments = {}
        land_limit = self.land_play_limit()
        all_types = self._all_basic_types_active()
        effective = battlefield_characteristics(self)
        keywords = battlefield_keywords(self, stats=effective)
        top = self.revealed_library_top()
        if top is not None and s.lands_played < land_limit and s.definition(top).is_land:
            actions.append(Action("land", top, land_from_library=True))
        for i in s.zones[Zone.HAND] + s.zones[Zone.COMMAND]:
            d = s.definition(i)
            behavior = self.behavior(i)
            cycling = (ManaCost.parse(behavior.cycling_cost) if behavior.cycling_cost is not None
                       else ManaCost(behavior.cycling_generic) if behavior.cycling_generic else None)
            if cycling is not None and i in s.zones[Zone.HAND]:
                if cycling not in payments:
                    payments[cycling] = plan_payment(cycling, sources, s.mana_pool)
                if payments[cycling] is not None:
                    actions.append(Action("cycle", i, payments[cycling]))
            if d.is_land:
                if s.lands_played < land_limit and i in s.zones[Zone.HAND]:
                    actions.append(Action("land", i))
                continue
            if i in s.zones[Zone.COMMAND] and i != s.commander_id:
                continue
            cost = self.casting_cost(i)
            if cost not in payments:
                payments[cost] = plan_payment(cost, sources, s.mana_pool)
            payment = payments[cost]
            if payment is not None:
                aura = self.behavior(i).land_aura
                if aura is None:
                    actions.append(Action("cast", i, payment))
                else:
                    for target in s.zones[Zone.BATTLEFIELD]:
                        if self._aura_target_legal(aura, target, all_types=all_types, targeted=True, keywords=keywords):
                            colors = tuple(SYMBOLS[:5]) if aura.choose_color else (None,)
                            actions.extend(Action("cast", i, payment, target, color) for color in colors)
        for i in s.zones[Zone.BATTLEFIELD]:
            spec = self.activation_spec(i)
            if spec is None:
                continue
            if spec.tap_source and (s.permanents[i].tapped or
                (i in effective and s.permanents[i].entered_turn == s.turn
                 and "haste" not in effective[i].keywords)):
                continue
            if spec.effect == "equip":
                candidates = tuple(j for j in effective if j != i and self.can_target(j, keywords=keywords)) if i not in effective else ()
            elif spec.sacrifice_source:
                candidates = (None,)
            elif spec.sacrifice_other_enchantment:
                candidates = tuple(j for j, types in battlefield_types(self).items()
                                   if j != i and "Enchantment" in types)
            else:
                candidates = (tuple(j for j in s.permanents if s.definition(j).is_land and self.can_target(j, keywords=keywords))
                              if spec.effect == "animate_land" else self._graveyard_candidates(spec.effect))
            if not candidates:
                continue
            eligible = tuple(source for source in sources if not (spec.tap_source and source.source_id == i))
            payment = plan_payment(ManaCost.parse(spec.mana_cost), eligible, s.mana_pool)
            if payment is not None:
                if spec.sacrifice_other_enchantment:
                    actions.extend(Action("activate", i, payment, sacrifice_id=j) for j in candidates)
                else:
                    actions.extend(Action("activate", i, payment, target) for target in candidates)
                if spec.effect == "animate_land":
                    # Preserve a target for combat when another legal payment
                    # exists; still allow plans that tap the target itself.
                    used = {a.source_id for a in payment.activations}
                    for target in candidates:
                        if target not in used:
                            continue
                        alternate = plan_payment(ManaCost.parse(spec.mana_cost),
                            tuple(source for source in eligible if source.source_id != target), s.mana_pool)
                        if alternate is not None:
                            actions.append(Action("activate", i, alternate, target))
        return tuple(actions)

    def _item(self, kind, source, subject, event=None, effect=None, ability_index=0):
        versions = self.state.zone_versions
        item = StackItem(self._next_item, kind, source, subject, event, effect,
                         versions[source], versions[subject], ability_index)
        self._next_item += 1
        return item

    def _cap(self, kind: str, **payload):
        self.state.outcome = kind
        self.emit(kind, **payload)

    def _once_key(self, item: StackItem):
        return self.state.turn, item.source_id, item.source_version, item.ability_index

    def _queue_triggers(self, event: RulesEvent, *, defer: bool = False):
        """Discover against event-time state, defer stack placement until boundary."""
        s = self.state
        if s.outcome:
            return
        pending = self._pending_triggers
        observers = [(i, self.behavior(i).triggered_abilities())
                     for i in s.zones[Zone.BATTLEFIELD]]
        observers = [(i, abilities) for i, abilities in observers
                     if any(a.event in (event.kind, "self_" + event.kind) for a in abilities)]
        phase_observers = dict(observers) if event.kind in ("upkeep", "first_main") else None
        effective = battlefield_types(self)
        for subject in event.subjects:
            types = effective.get(subject, s.definition(subject).types)
            if phase_observers is None:
                matching_observers = observers
            else:
                matching_observers = [(subject, phase_observers[subject])] if subject in phase_observers else []
            for i, abilities in matching_observers:
                for ability_index, ability in enumerate(abilities):
                    if ability.once_each_turn and (s.turn, i, s.zone_versions[i], ability_index) in self._once_used:
                        continue
                    matches = ability.event == event.kind or (
                        ability.event == "self_" + event.kind and i == subject)
                    if (matches and (ability.subject_type is None or ability.subject_type in types)
                            and not (ability.other_only and i == subject)
                            and not (ability.nontoken_only and s.cards[subject].is_token)
                            and (not ability.cast_entry_only or event.cast_entry)):
                        if len(pending) + len(self.stack) >= self.stack_limit:
                            self._cap("stack_cap", limit=self.stack_limit, stage="discovery")
                            return
                        pending.append(self._item("trigger", i, subject, ability.event, ability, ability_index))
        if not self._resolving and not defer:
            self._priority_boundary()

    def _lore_replacements(self):
        return tuple((i, self.behavior(i).counter_multiplier) for i in self.state.permanents
                     if self.behavior(i).counter_multiplier != 1)

    def _queue_saga_chapters(self, i, before, after):
        for n, ability in enumerate(self.behavior(i).saga_chapters, 1):
            if before < n <= after:
                if len(self._pending_triggers) + len(self.stack) >= self.stack_limit:
                    self._cap("stack_cap", limit=self.stack_limit, stage="saga_discovery")
                    return
                item = replace(self._item("trigger", i, i, "saga_chapter", ability, n-1),
                               chapter_number=n)
                self._pending_triggers.append(item)
                self.emit("saga_chapter_triggered", instance_id=i, chapter=n, item_id=item.item_id)

    def _place_lore(self, ids, amount, replacements, reason):
        """Place a simultaneous lore batch, then discover all crossed chapters."""
        s = self.state
        changes = []
        for i in ids:
            if not self.behavior(i).saga_chapters:
                continue
            count = amount
            for source, factor in replacements:
                previous = count
                count *= factor
                self.emit("replacement", event="add_named_counters", source_id=source,
                          counter_name="lore", before=previous, after=count)
                if count > 1_000_000_000:
                    self._cap("counter_cap", limit=1_000_000_000)
                    return
            before = s.permanents[i].named_counters.get("lore", 0)
            if before + count > 1_000_000_000:
                self._cap("counter_cap", limit=1_000_000_000)
                return
            changes.append((i, before, before+count))
        for i, before, after in changes:
            s.permanents[i].named_counters["lore"] = after
            self.emit("lore_counter", instance_id=i, before=before, after=after, reason=reason)
        for i, before, after in changes:
            self._queue_saga_chapters(i, before, after)
            if s.outcome:
                return

    def _advance_sagas(self):
        # Turn-based action, not a spell or ability effect: no counter multipliers.
        self._place_lore(tuple(self.state.permanents), 1, (), "first_main")

    def _entry_lore(self, ids, replacements):
        self._place_lore(ids, 1, replacements, "entry")

    def _priority_boundary(self):
        """Perform supported state checks before collecting waiting triggers."""
        if self.state.outcome:
            return
        self._observe_revealed_library_top()
        self._release_linked_exiles()
        self._state_based_actions()
        self._observe_revealed_library_top()
        if self.state.outcome:
            return
        if self._draw_failed:
            self.state.outcome = "deck_out"
            self.emit("deck_out")
            return
        pending = self._pending_triggers
        self._pending_triggers = []
        if not pending:
            return
        # Order bottom-to-top: the final entry resolves first. Hooks receive
        # immutable items and must return each ID exactly once.
        order = getattr(self._pilot, "order_triggers", None)
        chosen = tuple(order(self, tuple(pending))) if order else tuple(i.item_id for i in pending)
        by_id = {i.item_id: i for i in pending}
        if Counter(chosen) != Counter(by_id.keys()):
            raise ValueError("Invalid trigger ordering")
        self.emit("trigger_order", item_ids=list(chosen), order="bottom_to_top")
        skipped_chapter = False
        for key in chosen:
            item = by_id[key]
            if item.effect.effect in ("opponent_nonland_destroy", "opponent_nonland_exile"):
                self.emit("trigger_no_legal_target", item_id=item.item_id,
                          reason="inert_opponents", chapter=item.chapter_number)
                skipped_chapter |= item.chapter_number is not None
                continue
            if item.effect.effect == "helvault_exile":
                candidates = self._linked_exile_candidates()
                chooser = getattr(self._pilot, "choose_linked_exile_target", None)
                selected = chooser(self, item, candidates) if chooser and candidates else None
                if selected is not None and selected not in candidates:
                    raise ValueError("Invalid Helvault target")
                item = replace(item, target_id=selected,
                               target_version=self.state.zone_versions[selected] if selected is not None else None)
                self.emit("helvault_targets", item_id=item.item_id, source_id=item.source_id,
                          selected_ids=[selected] if selected is not None else [],
                          reason="own_target" if selected is not None else "zero_target_goldfish_policy")
            if item.effect.effect == "grasp_exile":
                self.emit("grasp_targets", item_id=item.item_id, source_id=item.source_id,
                          selected_ids=[], reason="inert_opponents")
            if item.effect.modes:
                chooser = getattr(self._pilot, "choose_trigger_mode", None)
                mode = chooser(self, item, item.effect.modes) if chooser else 0
                if type(mode) is not int or not 0 <= mode < len(item.effect.modes):
                    raise ValueError("Invalid trigger mode choice")
                item = replace(item, mode_index=mode)
                self.emit("trigger_mode", item_id=item.item_id, source_id=item.source_id,
                          mode_index=mode, effect=item.effect.modes[mode].effect)
            if item.effect.effect in TARGETED_EFFECTS:
                candidates = self._graveyard_candidates(item.effect.effect)
                chooser = getattr(self._pilot, "choose_graveyard_target", None)
                selected = chooser(self, item, candidates) if chooser and candidates else (
                    candidates[0] if candidates else None)
                if selected is None:
                    if item.effect.effect != "exile_enchantment_copy":
                        if candidates:
                            raise ValueError("Mandatory graveyard target required")
                        self.emit("trigger_no_legal_target", item_id=item.item_id)
                        skipped_chapter |= item.chapter_number is not None
                        continue
                elif selected not in candidates:
                    raise ValueError("Invalid graveyard target")
                item = replace(item, target_id=selected,
                               target_version=self.state.zone_versions[selected] if selected is not None else None)
                self.emit("trigger_target", item_id=item.item_id, target_id=item.target_id,
                          target_version=item.target_version)
            self.stack.append(item)
            self.emit("trigger", item_id=item.item_id, source_id=item.source_id,
                      event=item.event, subject_id=item.subject_id,
                      effect=item.effect.effect, target_id=item.target_id,
                      chapter=item.chapter_number)
        # A mandatory final chapter with no legal target may have just
        # left the stack. Repeat SBA/trigger collection before priority.
        if skipped_chapter:
            self._priority_boundary()

    def _move_to_graveyard_batch(self, victims: tuple[str, ...], reasons: dict[str, str],
                                 *, defer_linked_returns: bool = False):
        """Capture dies listeners before any of the simultaneous departures."""
        s = self.state
        effective = battlefield_types(self)
        # Replacement effects alter the destination BEFORE leaves/dies discovery.
        graveyard = tuple(i for i in victims if not s.permanents[i].whip_reanimated)
        graveyard_ids = set(graveyard)
        creatures = tuple(i for i in graveyard if "Creature" in effective[i])
        creature_ids = set(creatures)
        if creatures:
            self._queue_triggers(RulesEvent("dies", creatures), defer=True)
        self._queue_triggers(RulesEvent("graveyard_from_battlefield", graveyard), defer=True)
        if s.outcome:
            return
        for i in victims:
            destination = Zone.GRAVEYARD if i in graveyard_ids else Zone.EXILE
            if destination == Zone.EXILE:
                self.emit("whip_exile_replacement", instance_id=i, intended_destination="graveyard")
            s.move(i, Zone.BATTLEFIELD, destination)
            self.emit("zone_move", instance_id=i, source="battlefield", destination=destination.value,
                      zone_version=s.zone_versions[i], reason=reasons[i])
            if i in creature_ids:
                self.emit("dies", instance_id=i, reason=reasons[i])
            if i == s.commander_id:
                self._commander_pending = (destination, s.zone_versions[i])
        if not defer_linked_returns:
            self._release_linked_exiles()

    def _state_based_actions(self):
        """Restricted simultaneous SBA waves, with re-evaluation to a fixed point."""
        s = self.state
        while not s.outcome:
            if s.life <= 0:
                s.outcome = "life_loss"
                self.emit("life_loss", life=s.life)
                return
            stats = battlefield_characteristics(self)
            reasons = {}
            for i, c in stats.items():
                p = s.permanents[i]
                if c.toughness is None:
                    if self.combat_enabled or p.damage or p.plus_counters or p.minus_counters:
                        self.request_review((i,), "Unknown or variable toughness requires an authored characteristic")
                        return
                    continue
                if c.toughness <= 0:
                    reasons[i] = "zero_toughness"
                elif p.damage >= c.toughness and "indestructible" not in c.keywords:
                    reasons[i] = "lethal_damage"
            active_chapters = {(item.source_id, item.source_version)
                               for item in (*self.stack, *self._pending_triggers)
                               if item.chapter_number is not None}
            for i, p in s.permanents.items():
                chapters = self.behavior(i).saga_chapters
                if (chapters and p.named_counters.get("lore", 0) >= len(chapters)
                        and (i, s.zone_versions[i]) not in active_chapters):
                    reasons.setdefault(i, "saga_complete")
            all_types = self._all_basic_types_active()
            for i, p in s.permanents.items():
                aura = self.behavior(i).land_aura
                if aura is not None and (
                        not self._aura_target_legal(aura, p.attached_to, p.attached_to_version,
                                                   all_types=all_types)
                        or (aura.choose_color and p.chosen_color is None)):
                    reasons[i] = "illegal_attachment"
            detached = tuple(i for i, p in s.permanents.items()
                             if self.behavior(i).equip_cost is not None and p.attached_to is not None
                             and (i in stats or p.attached_to not in stats or p.attached_to == i
                                  or s.zone_versions.get(p.attached_to) != p.attached_to_version))
            legendary = {}
            supertypes = battlefield_supertypes(self)
            for i in s.zones[Zone.BATTLEFIELD]:
                d = s.definition(i)
                if "Legendary" in supertypes[i]:
                    legendary.setdefault(d.name, []).append(i)
            for group in legendary.values():
                if len(group) < 2:
                    continue
                choose = getattr(self._pilot, "choose_legend", None)
                keep = choose(self, tuple(group)) if choose else group[0]
                if keep not in group:
                    raise ValueError("Invalid legend choice")
                for i in group:
                    if i != keep:
                        reasons.setdefault(i, "legend_rule")
                self.emit("legend_choice", candidates=group, kept=keep)

            cancel = [(i, min(p.plus_counters, p.minus_counters))
                      for i, p in s.permanents.items() if p.plus_counters and p.minus_counters]
            prior_commander = self._commander_pending
            self._commander_pending = None
            commander_move = False
            if prior_commander:
                zone, version = prior_commander
                i = s.commander_id
                if i in s.zones[zone] and s.zone_versions[i] == version:
                    choose = getattr(self._pilot, "choose_commander_zone", None)
                    accepted = choose(self, zone) if choose else True
                    if type(accepted) is not bool:
                        raise ValueError("Invalid commander zone choice")
                    self.emit("commander_zone_choice", destination=zone.value, return_to_command=accepted)
                    if accepted:
                        commander_move = True
            # Capture pre-event observers BEFORE counter cancellation or removal.
            # All victims are chosen from the same initial battlefield.
            if reasons:
                self._move_to_graveyard_batch(tuple(reasons), reasons, defer_linked_returns=True)
                if s.outcome:
                    return
            for i in detached:
                if i in s.permanents:
                    p = s.permanents[i]
                    self.emit("equipment_detached", instance_id=i, target_id=p.attached_to)
                    p.attached_to = p.attached_to_version = None
            for i, n in cancel:
                if i in s.permanents:
                    p = s.permanents[i]
                    p.plus_counters -= n
                    p.minus_counters -= n
                    self.emit("counters_cancelled", instance_id=i, pairs=n)
            if commander_move:
                s.move(s.commander_id, prior_commander[0], Zone.COMMAND)
                self.emit("commander_return", instance_id=s.commander_id, source=prior_commander[0].value)
            ceased = s.cease_tokens()
            for i in ceased:
                self.emit("token_ceased", instance_id=i)
            # Complete the entire simultaneous SBA wave (including commander
            # choices) before duration effects return any cards.
            returned = self._release_linked_exiles()
            if not (reasons or cancel or prior_commander or ceased or returned or detached):
                break
        if not s.outcome:
            echoes = tuple(i for i in s.permanents if self.behavior(i).land_mana_echo)
            if len(echoes) > 12:
                multi = tuple(i for i in s.permanents if s.definition(i).is_land and
                              any(sum(v > 0 for v in option) > 1 for option in (*self.behavior(i).mana_options, *self.behavior(i).paid_mana_options)))
                if multi:
                    self.request_review((*multi, *echoes), "Too many selectable land mana echoes for bounded payment planning")
                    return
            flexible = {}
            for i, p in s.permanents.items():
                aura = self.behavior(i).land_aura
                if aura is not None and len(aura.bonus_options) > 1:
                    flexible.setdefault(p.attached_to, []).append(i)
            for host, ids in flexible.items():
                multi_output = any(sum(v > 0 for v in option) > 1
                                   for option in (*self.behavior(host).mana_options, *self.behavior(host).paid_mana_options))
                if len(ids) + (len(echoes) if multi_output else 0) > 12:
                    self.request_review((host, *ids), "Too many independently selectable Aura mana bonuses for bounded payment planning")
                    return

    def add_counters(self, instance_id: str, *, plus: int = 0, minus: int = 0):
        s = self.state
        if s.outcome:
            return
        if instance_id not in s.permanents or any(type(n) is not int or n < 0 for n in (plus, minus)):
            raise ValueError("Invalid counter placement")
        if not (plus or minus):
            return
        for i in s.zones[Zone.BATTLEFIELD]:
            factor = self.behavior(i).counter_multiplier
            if factor != 1:
                before = (plus, minus)
                plus, minus = plus * factor, minus * factor
                self.emit("replacement", event="add_counters", source_id=i,
                          before=list(before), after=[plus, minus])
            if max(plus, minus) > 1_000_000_000:
                self._cap("counter_cap", limit=1_000_000_000)
                return
        p = s.permanents[instance_id]
        if max(p.plus_counters + plus, p.minus_counters + minus) > 1_000_000_000:
            self._cap("counter_cap", limit=1_000_000_000)
            return
        p.plus_counters += plus
        p.minus_counters += minus
        self.emit("add_counters", instance_id=instance_id, plus=plus, minus=minus)
        if not self._resolving:
            self._priority_boundary()

    def add_named_counters(self, instance_id: str, name: str, amount: int = 1):
        s = self.state
        if s.outcome:
            return
        if (instance_id not in s.permanents or not isinstance(name, str) or not name.strip()
                or name in ("+1/+1", "-1/-1") or type(amount) is not int or amount < 1):
            raise ValueError("Invalid named counter placement")
        if name == "lore" and self.behavior(instance_id).saga_chapters:
            self._place_lore((instance_id,), amount, self._lore_replacements(), "effect")
            if not self._resolving:
                self._priority_boundary()
            return
        for i in s.permanents:
            factor = self.behavior(i).counter_multiplier
            if factor != 1:
                previous = amount
                amount *= factor
                self.emit("replacement", event="add_named_counters", source_id=i,
                          counter_name=name, before=previous, after=amount)
            if amount > 1_000_000_000:
                self._cap("counter_cap", limit=1_000_000_000)
                return
        counters = s.permanents[instance_id].named_counters
        if counters.get(name, 0) + amount > 1_000_000_000:
            self._cap("counter_cap", limit=1_000_000_000)
            return
        counters[name] = counters.get(name, 0) + amount
        self.emit("add_named_counters", instance_id=instance_id, counter_name=name, amount=amount)
        if not self._resolving:
            self._priority_boundary()

    def _animate(self, instance_id, power, subtypes, keywords, supertypes=()):
        s = self.state
        if instance_id not in s.permanents:
            return
        effect = TemporaryAnimation(s.next_timestamp(), power, power, subtypes, supertypes, keywords)
        s.permanents[instance_id].temporary_animation = effect
        self.emit("temporary_animation", instance_id=instance_id, **asdict(effect))

    def _animate_land(self, item: StackItem):
        s = self.state
        i = item.target_id
        if (i not in s.permanents or not s.definition(i).is_land
                or s.zone_versions[i] != item.target_version or not self.can_target(i)):
            self.emit("ability_fizzled", item_id=item.item_id, target_id=i)
            return
        count = sum("Enchantment" in t for t in battlefield_types(self).values())
        self._animate(i, count, ("Elemental",), ("trample", "haste"))

    def _equip(self, item):
        s = self.state
        i, target = item.source_id, item.target_id
        stats = battlefield_characteristics(self)
        if (i not in s.permanents or s.zone_versions[i] != item.source_version
                or self.behavior(i).equip_cost is None or i in stats
                or target not in stats or target == i
                or s.zone_versions[target] != item.target_version or not self.can_target(target)):
            self.emit("ability_fizzled", item_id=item.item_id, target_id=target)
            return
        p = s.permanents[i]
        p.attached_to, p.attached_to_version = target, item.target_version
        self.emit("equip", instance_id=i, target_id=target, target_version=item.target_version)

    def _tutor_enchantment_top(self, source):
        s = self.state
        library = s.zones[Zone.LIBRARY]
        candidates = tuple(sorted((i for i in library if "Enchantment" in s.definition(i).types),
                                  key=lambda i: (s.definition(i).name, i)))
        choose = getattr(self._pilot, "choose_tutor_enchantment", None)
        selected = choose(self, source, candidates) if choose and candidates else (candidates[0] if candidates else None)
        if selected is not None and selected not in candidates:
            raise ValueError("Invalid enchantment tutor choice")
        if selected is not None:
            library.remove(selected)
            self.emit("reveal", source_id=source, instance_id=selected)
        self._shuffle_rng.shuffle(library)
        self.emit("shuffle", source_id=source, library_order=list(library))
        if selected is not None:
            library.insert(0, selected)
        self.emit("tutor_enchantment_top", source_id=source, selected_id=selected)
        self._observe_revealed_library_top(force=True)

    def spell_is_uncounterable(self, instance_id: str) -> bool:
        """Current static protection, not a general counterspell implementation."""
        s = self.state
        return (instance_id in s.zones[Zone.RESOLVING]
                and any(set(self.behavior(i).uncounterable_types) & set(s.definition(instance_id).types)
                        for i in s.permanents))

    def _cleanup_effects(self):
        """Damage and until-end-of-turn effects expire together before SBAs."""
        s = self.state
        for i, p in s.permanents.items():
            if p.damage:
                self.emit("damage_cleared", instance_id=i, amount=p.damage)
                p.damage = 0
            if p.temporary_animation or p.temporary_keywords:
                self.emit("temporary_effects_expired", instance_id=i)
                p.temporary_animation = None
                p.temporary_keywords = ()

    def mark_damage(self, instance_id: str, amount: int):
        s = self.state
        if s.outcome:
            return
        if (instance_id not in s.permanents or "Creature" not in battlefield_types(self)[instance_id]
                or type(amount) is not int or amount <= 0):
            raise ValueError("Invalid creature damage")
        s.permanents[instance_id].damage += amount
        self.emit("mark_damage", instance_id=instance_id, amount=amount)
        if not self._resolving:
            self._priority_boundary()

    def legal_attackers(self) -> tuple[str, ...]:
        s = self.state
        if (not self.combat_enabled or s.outcome or s.phase != Phase.COMBAT or self.stack
                or self._pending_triggers or self._resolving or self._combat_turn == s.turn):
            return ()
        stats = battlefield_characteristics(self)
        return tuple(i for i, c in stats.items() if not s.permanents[i].tapped
                     and (s.permanents[i].entered_turn < s.turn or "haste" in c.keywords))

    def combat(self, attackers: tuple[str, ...], *, pilot=None):
        """One unblocked goldfish combat phase. Damage is a metric, not a win."""
        s = self.state
        if (not self.combat_enabled or s.outcome or s.phase != Phase.COMBAT or self.stack
                or self._pending_triggers or self._resolving or self._combat_turn == s.turn):
            raise ValueError("Combat declaration not available")
        self._pilot = pilot
        self._priority_boundary()
        if s.outcome:
            return
        if self.stack:
            self.resolve_stack()
            if s.outcome:
                return
        legal = self.legal_attackers()
        if len(set(attackers)) != len(attackers) or any(i not in legal for i in attackers):
            raise ValueError("Illegal attack declaration")
        stats = battlefield_characteristics(self)
        unknown = tuple(i for i in attackers if stats[i].power is None)
        if unknown:
            self.request_review(unknown, "Unknown creature power in combat")
            return
        self._combat_turn = s.turn
        roster = tuple((i, s.zone_versions[i]) for i in attackers)
        for i in attackers:
            if "vigilance" not in stats[i].keywords:
                s.permanents[i].tapped = True
        s.attacks_declared += len(attackers)
        self.emit("declare_attackers", instance_ids=list(attackers),
                  tapped_ids=[i for i in attackers if s.permanents[i].tapped])
        if attackers:
            self._queue_triggers(RulesEvent("attack", attackers))
            self.resolve_stack()
        if s.outcome:
            return
        stats = battlefield_characteristics(self)
        damage = []
        for i, version in roster:
            if i not in stats or s.zone_versions[i] != version:
                continue
            c = stats[i]
            if c.power is None:
                self.request_review((i,), "Unknown creature power at combat damage")
                return
            if c.power > 0:
                damage.append((i, c.power, "lifelink" in c.keywords))
        total = sum(n for _, n, _ in damage)
        s.combat_damage += total
        s.turn_combat_damage += total
        s.commander_damage += sum(n for i, n, _ in damage if i == s.commander_id)
        s.life += sum(n for _, n, link in damage if link)
        self.emit("combat_damage_batch", damage=[{"instance_id": i, "amount": n,
                  "commander": i == s.commander_id, "lifelink": link} for i, n, link in damage],
                  total=total, target="unblocked_goldfish")
        for i, n, link in damage:
            if link:
                self.emit("gain_life", source_id=i, amount=n, reason="lifelink")
        self._priority_boundary()
        self.resolve_stack()

    def _reveal_candidates(self, instance: str, spec: LandEntrySpec) -> tuple[str, ...]:
        # Printed hand subtypes, not effective battlefield types, and never itself.
        return tuple(i for i in self.state.zones[Zone.HAND] if i != instance
                     and set(self.state.definition(i).subtypes) & set(spec.reveal_subtypes))

    def _basic_lands(self) -> int:
        return sum(self.state.definition(i).is_land and "Basic" in self.state.definition(i).supertypes
                   for i in self.state.permanents)

    def land_would_enter_tapped(self, instance: str, *, force_tapped: bool = False) -> bool:
        """Pure preview of the default entry choice; never pays or reveals."""
        b, spec = self.behavior(instance), self.behavior(instance).land_entry
        if force_tapped or b.enters_tapped:
            return True
        if spec is None:
            return False
        if spec.pay_life:
            return self.state.life <= spec.pay_life
        if spec.reveal_subtypes:
            return not self._reveal_candidates(instance, spec)
        return self._basic_lands() < spec.basic_count

    def _entry_tapped(self, instance: str, *, force_tapped: bool = False) -> bool:
        s = self.state
        b, spec = self.behavior(instance), self.behavior(instance).land_entry
        if spec is None:
            return force_tapped or b.enters_tapped
        if spec.pay_life:
            can_pay = s.life >= spec.pay_life
            choose = getattr(self._pilot, "choose_pay_entry_life", None)
            paid = (choose(self, instance, spec.pay_life, force_tapped)
                    if choose and can_pay else can_pay and s.life > spec.pay_life and not force_tapped)
            if type(paid) is not bool:
                raise ValueError("Invalid entry life choice")
            if paid:
                s.life -= spec.pay_life
                self.emit("pay_life", source_id=instance, amount=spec.pay_life, reason="land_entry")
            self.emit("land_entry_choice", instance_id=instance, requirement="pay_life",
                      paid=paid, forced_tapped=force_tapped)
            return force_tapped or not paid
        if spec.reveal_subtypes:
            candidates = self._reveal_candidates(instance, spec)
            choose = getattr(self._pilot, "choose_reveal_land", None)
            selected = (choose(self, instance, candidates, force_tapped) if choose and candidates
                        else candidates[0] if candidates and not force_tapped else None)
            if selected is not None and selected not in candidates:
                raise ValueError("Invalid land reveal choice")
            self.emit("land_entry_choice", instance_id=instance, requirement="reveal",
                      revealed_id=selected, forced_tapped=force_tapped)
            return force_tapped or selected is None
        count = self._basic_lands()
        self.emit("land_entry_choice", instance_id=instance, requirement="basic_count",
                  count=count, required=spec.basic_count, forced_tapped=force_tapped)
        return force_tapped or count < spec.basic_count

    def _enter(self, instance: str, source: Zone, *, force_tapped: bool = False, land_play: bool = False,
               whip_item: StackItem | None = None):
        s = self.state
        tapped = self._entry_tapped(instance, force_tapped=force_tapped)
        if land_play:
            s.lands_played += 1
        aura = self.behavior(instance).land_aura
        attachment = self._noncast_aura_attachment(instance, aura) if aura else None
        if aura is not None and attachment is None:
            self.emit("aura_entry_failed", instance_id=instance, source_zone=source.value)
            return
        target, version, color = attachment or (None, None, None)
        lore_replacements = self._lore_replacements()
        s.move(instance, source, Zone.BATTLEFIELD, tapped=tapped,
               attached_to=target, attached_to_version=version, chosen_color=color,
               whip_reanimated=whip_item is not None)
        if whip_item is not None:
            link = DelayedExile(whip_item.source_id, whip_item.source_version, instance,
                                s.zone_versions[instance], s.turn)
            self.delayed_exiles.append(link)
            self.emit("whip_reanimate", **asdict(link))
        if attachment is not None:
            self._record_attachment(instance, attachment)
        self.emit("enter", instance_id=instance, name=s.definition(instance).name,
                  tapped=tapped, is_token=False)
        self._entry_lore((instance,), lore_replacements)
        self._release_linked_exiles()
        self._queue_triggers(RulesEvent("enter", (instance,)))

    def _token_definition(self, spec: TokenSpec):
        digest = hashlib.sha256(json.dumps(asdict(spec), sort_keys=True).encode()).hexdigest()
        # Generated plain tokens have no abilities. Color identity is not
        # a token color field; the original spec retains actual colors.
        return CardDefinition("token-" + digest, spec.name, None, spec.types, (), (),
                              "authored-token-v1", Coverage.SUPPORTED,
                              colors=spec.colors, subtypes=spec.subtypes, supertypes=spec.supertypes,
                              power="*" if spec.pt_count_subtype else str(spec.power) if spec.power is not None else None,
                              toughness="*" if spec.pt_count_subtype else str(spec.toughness) if spec.toughness is not None else None)

    def _create_batch(self, definition: CardDefinition, spec: TokenSpec | None,
                      count: int, source_id: str, *, copied_from: str | None = None):
        s = self.state
        if s.outcome:
            return ()
        if source_id not in s.cards:
            raise ValueError("Unknown token creation source")
        if type(count) is not int or count < 1:
            raise ValueError("Token count must be positive")
        # Only unconditional, controller-owned multiply replacements are
        # supported. Snapshot BEFORE entry; each source applies once.
        replacements = [(i, self.behavior(i).token_multiplier)
                        for i in s.zones[Zone.BATTLEFIELD]
                        if self.behavior(i).token_multiplier != 1]
        aura = self.behaviors.get(definition.card_id, Behavior()).land_aura
        if aura is not None and not any(self._aura_target_legal(aura, i) for i in s.permanents):
            self.emit("aura_token_not_created", source_id=source_id, copied_from=copied_from,
                      requested=count)
            return ()
        requested = count
        for i, factor in replacements:
            before = count
            count *= factor
            self.emit("replacement", event="create_token", source_id=i,
                      before=before, after=count)
            if count + self._next_token > self.token_limit:
                self._cap("token_cap", limit=self.token_limit, requested=count)
                return ()
        if count + self._next_token > self.token_limit:
            self._cap("token_cap", limit=self.token_limit, requested=count)
            return ()
        if spec is not None:
            self.behaviors.setdefault(definition.card_id, Behavior(pt_count_subtype=spec.pt_count_subtype, **{k: True for k in spec.keywords}))
        instances = tuple(CardInstance(f"token-{self._next_token + n:06}", definition,
                                       is_token=True, token_spec=spec)
                          for n in range(count))
        attachments = (tuple(self._noncast_aura_attachment(copied_from, aura) for _ in range(count))
                       if aura is not None else None)
        self._next_token += count
        ids = tuple(c.instance_id for c in instances)
        tapped = self.behaviors[definition.card_id].enters_tapped
        lore_replacements = self._lore_replacements()
        s.add_tokens(instances, tapped=tapped, attachments=attachments)
        self.emit("create_tokens", source_id=source_id, requested=requested,
                  count=count, instance_ids=list(ids), copied_from=copied_from)
        for index, i in enumerate(ids):
            if attachments is not None:
                self._record_attachment(i, attachments[index])
            self.emit("enter", instance_id=i, name=definition.name, tapped=tapped, is_token=True)
        self._entry_lore(ids, lore_replacements)
        self._queue_triggers(RulesEvent("enter", ids))
        return ids

    def create_tokens(self, spec: TokenSpec, count: int, source_id: str):
        """Handler primitive, not a free player action; caller resolves stack."""
        return self._create_batch(self._token_definition(spec), spec, count, source_id)

    def create_copies(self, instance_id: str, count: int, source_id: str):
        """Copy an authored battlefield object without mutable state.

        Only explicitly copy-safe card definitions and known token templates;
        the supported legend SBA runs before priority. Not a generic clone
        or continuous-effect rules implementation.
        Must only be invoked by a verified effect handler.
        """
        s = self.state
        if instance_id not in s.permanents:
            raise ValueError("Copy source must be on battlefield")
        card = s.cards[instance_id]
        if s.outcome:
            return ()
        if not self._copy_supported(instance_id):
            self.request_review((source_id, instance_id), "Unsupported copy source; verify copiable values or attachment rules.")
            return ()
        return self._create_batch(card.definition, card.token_spec, count, source_id,
                                  copied_from=instance_id)

    def create_distinct_copies(self, ids, source_id):
        """Create a heterogeneous token batch with one pre-entry snapshot."""
        s = self.state
        if s.outcome or not ids:
            return ()
        effective = battlefield_types(self)
        if (source_id not in s.cards or any(i not in s.permanents or not s.cards[i].is_token
                or not {"Creature", "Artifact"} & set(effective[i]) for i in ids)
                or len({s.definition(i).name for i in ids}) != len(ids)):
            raise ValueError("Invalid distinct-name token copy selection")
        for i in ids:
            if not self._copy_supported(i):
                self.request_review((source_id, i), "Unsupported distinct token copy")
                return ()
        replacements = tuple((i, self.behavior(i).token_multiplier) for i in s.permanents
                             if self.behavior(i).token_multiplier != 1)
        lore_replacements = self._lore_replacements()
        groups = []
        total = 0
        for i in ids:
            card = s.cards[i]
            aura = self.behavior(i).land_aura
            if aura is not None and not any(self._aura_target_legal(aura, j) for j in s.permanents):
                self.emit("aura_token_not_created", source_id=source_id, copied_from=i, requested=1)
                continue
            count = 1
            for replacement_source, factor in replacements:
                before = count
                count *= factor
                self.emit("replacement", event="create_token", source_id=replacement_source,
                          before=before, after=count)
                if total + count + self._next_token > self.token_limit:
                    self._cap("token_cap", limit=self.token_limit, requested=total+count)
                    return ()
            if total + count + self._next_token > self.token_limit:
                self._cap("token_cap", limit=self.token_limit, requested=total+count)
                return ()
            groups.append((i, card, aura, count))
            total += count
        instances, attachments, tapped, event_groups = [], [], [], []
        for original, card, aura, count in groups:
            start = self._next_token + len(instances)
            batch = [CardInstance(f"token-{start+n:06}", card.definition, True, card.token_spec)
                     for n in range(count)]
            instances.extend(batch)
            attachments.extend(self._noncast_aura_attachment(original, aura) if aura else None
                               for _ in range(count))
            tapped.extend([self.behavior(original).enters_tapped] * count)
            event_groups.append((original, [c.instance_id for c in batch]))
        if not instances:
            return ()
        ids_created = tuple(c.instance_id for c in instances)
        self._next_token += len(instances)
        s.add_tokens(tuple(instances), tapped=tuple(tapped), attachments=tuple(attachments))
        for original, batch_ids in event_groups:
            self.emit("create_tokens", source_id=source_id, requested=1,
                      count=len(batch_ids), instance_ids=batch_ids, copied_from=original)
        for i, attachment, is_tapped in zip(ids_created, attachments, tapped):
            if attachment is not None:
                self._record_attachment(i, attachment)
            self.emit("enter", instance_id=i, name=s.definition(i).name,
                      tapped=is_tapped, is_token=True)
        self._entry_lore(ids_created, lore_replacements)
        self._queue_triggers(RulesEvent("enter", ids_created))
        return ids_created

    def _copy_supported(self, instance_id: str) -> bool:
        card = self.state.cards[instance_id]
        d = card.definition
        # Commander designation belongs to the original instance, never to
        # its copied definition. Explicitly authored legendary copies use
        # the same simultaneous entrance and legend-rule SBA as other copies.
        return (not d.is_land and ("Aura" not in d.subtypes or self.behavior(instance_id).land_aura is not None)
                and self._supported_layout(instance_id) and (card.is_token or self.behavior(instance_id).copyable))

    def _graveyard_candidates(self, effect: str) -> tuple[str, ...]:
        s = self.state
        return tuple(i for i in s.zones[Zone.GRAVEYARD]
                     if not s.cards[i].is_token and (
                         effect == "return_graveyard_hand" or
                         (effect == "whip_reanimate" and "Creature" in s.definition(i).types) or
                         (effect == "return_creature_enchantment_hand" and
                          bool({"Creature", "Enchantment"} & set(s.definition(i).types))) or
                         (effect == "return_creature_planeswalker_battlefield" and
                          bool({"Creature", "Planeswalker"} & set(s.definition(i).types))) or
                         (effect in ("return_enchantment_top", "return_enchantment_battlefield") and "Enchantment" in s.definition(i).types) or
                         (effect == "exile_enchantment_copy" and "Enchantment" in s.definition(i).types and
                          "Aura" not in s.definition(i).subtypes)))

    def move_card(self, instance_id: str, source: Zone, destination: Zone):
        """Supported effect-handler move, not a general player action."""
        s = self.state
        if s.outcome:
            return
        if (source not in s.zones or destination not in s.zones
                or source == destination or instance_id not in s.zones[source]):
            raise ValueError("Invalid zone transition")
        if (source == Zone.BATTLEFIELD and destination not in (Zone.GRAVEYARD, Zone.EXILE)
                and s.permanents[instance_id].whip_reanimated):
            self.emit("whip_exile_replacement", instance_id=instance_id, intended_destination=destination.value)
            destination = Zone.EXILE
        if (source in (Zone.COMMAND, Zone.RESOLVING) or destination in (Zone.COMMAND, Zone.RESOLVING)
                or (instance_id == s.commander_id and destination not in (Zone.GRAVEYARD, Zone.EXILE, Zone.BATTLEFIELD))):
            self.request_review((instance_id,), "Commander or stack zone movement outside supported casting")
            return
        if destination == Zone.BATTLEFIELD:
            d = s.definition(instance_id)
            if (not self._supported_layout(instance_id) or ("Aura" in d.subtypes and self.behavior(instance_id).land_aura is None)
                    or not set(d.types) <= {"Land", "Artifact", "Creature", "Enchantment"}):
                self.request_review((instance_id,), "Unsupported battlefield entry")
                return
            self._enter(instance_id, source)
        else:
            if source == Zone.BATTLEFIELD and destination == Zone.GRAVEYARD:
                self._move_to_graveyard_batch((instance_id,), {instance_id: "effect"})
                if not self._resolving:
                    self._priority_boundary()
                return
            s.move(instance_id, source, destination)
            if instance_id == s.commander_id and destination in (Zone.GRAVEYARD, Zone.EXILE):
                self._commander_pending = (destination, s.zone_versions[instance_id])
            self.emit("zone_move", instance_id=instance_id, source=source.value,
                      destination=destination.value, zone_version=s.zone_versions[instance_id])
            self._release_linked_exiles()
            if not self._resolving:
                self._priority_boundary()

    def _linked_exile_candidates(self):
        """Only controlled nonland non-Saga permanents in the solo scope."""
        types = battlefield_types(self)
        keywords = battlefield_keywords(self)
        return tuple(i for i, t in types.items()
                     if "Land" not in t and "Saga" not in self.state.definition(i).subtypes
                     and self.can_target(i, keywords=keywords))

    def _linked_exile(self, item: StackItem):
        s = self.state
        i, source = item.target_id, item.source_id
        if i is None:
            self.emit("helvault_exile_skipped", source_id=source, item_id=item.item_id,
                      selected_ids=[], reason="zero_target_goldfish_policy")
            return
        if source not in s.permanents or s.zone_versions[source] != item.source_version:
            self.emit("linked_exile_skipped", source_id=source, target_id=i, reason="source_departed")
            return
        if i not in self._linked_exile_candidates() or s.zone_versions[i] != item.target_version:
            self.emit("trigger_fizzled", item_id=item.item_id, target_id=i)
            return
        # Move before registering the link, so any links from the exiled
        # object itself end immediately. No priority until resolution ends.
        s.move(i, Zone.BATTLEFIELD, Zone.EXILE)
        self.emit("zone_move", instance_id=i, source="battlefield", destination="exile",
                  zone_version=s.zone_versions[i], reason="linked_exile")
        link = LinkedExile(source, item.source_version, i, s.zone_versions[i])
        self.linked_exiles.append(link)
        self.emit("linked_exile", **asdict(link), item_id=item.item_id)
        if i == s.commander_id:
            self._commander_pending = (Zone.EXILE, s.zone_versions[i])
        self._release_linked_exiles()

    def _release_linked_exiles(self):
        """End duration effects on departure; return all eligible cards at once.

        Call immediately after a movement event (or after the complete SBA
        wave), not as a triggered ability. Stale exile objects never return.
        """
        if not self.linked_exiles or self.state.outcome:
            return ()
        s = self.state
        remaining, returning = [], []
        for link in self.linked_exiles:
            i = link.target_id
            if (s.cards[i].is_token or i not in s.zones[Zone.EXILE]
                    or s.zone_versions[i] != link.target_version):
                self.emit("linked_exile_expired", **asdict(link),
                          reason="token" if s.cards[i].is_token else "target_departed_exile")
                continue
            if link.source_id not in s.permanents or s.zone_versions[link.source_id] != link.source_version:
                returning.append(link)
            else:
                remaining.append(link)
        self.linked_exiles = remaining
        if not returning:
            return ()
        # Snapshot pre-entry replacements/attachment choices across all
        # eligible objects; an entering replacement cannot affect its peers.
        lore_replacements = self._lore_replacements()
        entries = []
        for link in returning:
            i = link.target_id
            d, b = s.definition(i), self.behavior(i)
            if (not self._supported_layout(i) or not set(d.types) <= {"Creature", "Artifact", "Enchantment", "Land"}
                    or ("Aura" in d.subtypes and b.land_aura is None)):
                self.request_review((link.source_id, i), "Unsupported duration-exile return")
                return ()
            attachment = self._noncast_aura_attachment(i, b.land_aura) if b.land_aura else None
            if b.land_aura is not None and attachment is None:
                self.emit("linked_return_failed", **asdict(link), reason="no_legal_aura_attachment")
                continue
            entries.append((link, self._entry_tapped(i), attachment))
        for link, tapped, attachment in entries:
            i = link.target_id
            target, version, color = attachment or (None, None, None)
            s.move(i, Zone.EXILE, Zone.BATTLEFIELD, tapped=tapped,
                   attached_to=target, attached_to_version=version, chosen_color=color)
            self.emit("zone_move", instance_id=i, source="exile", destination="battlefield",
                      zone_version=s.zone_versions[i], reason="linked_return")
            self.emit("linked_return", **asdict(link), returned_version=s.zone_versions[i])
            if attachment is not None:
                self._record_attachment(i, attachment)
            self.emit("enter", instance_id=i, name=s.definition(i).name, tapped=tapped, is_token=False)
        ids = tuple(link.target_id for link, _, _ in entries)
        if ids:
            self._entry_lore(ids, lore_replacements)
            self._queue_triggers(RulesEvent("enter", ids), defer=True)
        return ids

    def _exile_enchantment_copy(self, item: StackItem):
        i = item.target_id
        if i is None:
            return
        s = self.state
        d = s.definition(i)
        if not self._copy_supported(i):
            # Explicit opt-in confirms the authored abilities are safe to carry.
            self.request_review((item.source_id, i), "Modified enchantment copy requires supported copiable values")
            return
        types = tuple(dict.fromkeys((*d.types, "Creature")))
        subtypes = tuple(dict.fromkeys((*d.subtypes, "Zombie")))
        spec = TokenSpec(d.name, types, ("B",), 3, 3, subtypes)
        digest = hashlib.sha256((d.card_id + ":" + d.source_revision + ":black-zombie-3-3").encode()).hexdigest()
        derived = replace(d, card_id="modified-" + digest, types=types, colors=("B",),
                          subtypes=subtypes, power="3", toughness="3")
        # Copyable values remain on the new definition, and its inherited
        # authored abilities are retained by future token copies.
        self.behaviors[derived.card_id] = self.behavior(i)
        self.move_card(i, Zone.GRAVEYARD, Zone.EXILE)
        if not s.outcome:
            self._create_batch(derived, spec, 1, item.source_id, copied_from=i)

    def _populate(self, source: str):
        s = self.state
        types = battlefield_types(self)
        choices = tuple(i for i in s.zones[Zone.BATTLEFIELD]
                        if s.cards[i].is_token and "Creature" in types[i])
        if not choices:
            self.emit("populate", source_id=source, chosen_id=None)
            return
        choose = getattr(self._pilot, "choose_populate", None)
        selected = choose(self, choices) if choose else choices[0]
        if selected not in choices:
            raise ValueError("Invalid populate choice")
        self.emit("populate", source_id=source, chosen_id=selected)
        self.create_copies(selected, 1, source)

    def _search_land(self, spec: LandSearchSpec, maximum: int, source: str):
        s = self.state
        def matches(i):
            d = s.definition(i)
            return (d.is_land and (not spec.basic_only or "Basic" in d.supertypes)
                    and (not spec.subtypes or bool(set(spec.subtypes) & set(d.subtypes))))
        candidates = tuple(sorted((i for i in s.zones[Zone.LIBRARY] if matches(i)),
                                  key=lambda i: (s.definition(i).name, i)))
        choose = getattr(self._pilot, "choose_search_lands", None)
        selected = tuple(choose(self, candidates, maximum)) if choose else candidates[:maximum]
        if len(selected) > maximum or len(set(selected)) != len(selected) or any(i not in candidates for i in selected):
            raise ValueError("Invalid land search choice")
        for i in selected:
            d = s.definition(i)
            if d.layout != "normal" or set(d.types) != {"Land"}:
                self.request_review((source, i), "Unsupported searched land entry")
                return
        self.emit("search_land", source_id=source, selected_ids=list(selected), maximum=maximum,
                  basic_only=spec.basic_only, subtypes=list(spec.subtypes), enters_tapped=spec.enters_tapped)
        # Choose every replacement before moving any land in the batch.
        # Earlier choices may pay life, but no simultaneously entering land
        # counts toward another's pre-entry basic-land requirement.
        entries = [(i, self._entry_tapped(i, force_tapped=spec.enters_tapped)) for i in selected]
        for i, tapped in entries:
            s.move(i, Zone.LIBRARY, Zone.BATTLEFIELD, tapped=tapped)
            self.emit("enter", instance_id=i, name=s.definition(i).name, tapped=tapped, is_token=False)
        if selected:
            self._queue_triggers(RulesEvent("enter", selected), defer=True)
        # Even a qualified search that finds nothing must shuffle.
        self._shuffle_rng.shuffle(s.zones[Zone.LIBRARY])
        self.emit("shuffle", source_id=source, library_order=list(s.zones[Zone.LIBRARY]))
        self._observe_revealed_library_top(force=True)

    def _return_distinct_permanents(self, source: str):
        """Non-targeting, simultaneous return of distinct-name permanents.

        All choices are made on resolution. A returning Aura may attach only
        to an already present legal land, not another member of this batch.
        """
        s = self.state
        permanent_types = {"Land", "Artifact", "Creature", "Enchantment", "Planeswalker", "Battle"}
        candidates = tuple(i for i in s.zones[Zone.GRAVEYARD]
                           if not s.cards[i].is_token and permanent_types.intersection(s.definition(i).types))
        choose = getattr(self._pilot, "choose_mass_return", None)
        if choose:
            selected = tuple(choose(self, source, candidates))
        else:
            unique = {}
            for i in candidates:
                unique.setdefault(s.definition(i).name, i)
            selected = tuple(unique.values())
        if (any(i not in candidates for i in selected)
                or len({s.definition(i).name for i in selected}) != len(selected)):
            raise ValueError("Mass return requires distinct permanent names")
        for i in selected:
            d = s.definition(i)
            if (not self._supported_layout(i) or not set(d.types) <= {"Land", "Artifact", "Creature", "Enchantment"}
                    or ("Aura" in d.subtypes and self.behavior(i).land_aura is None)):
                self.request_review((source, i), "Unsupported simultaneous battlefield entry")
                return
        entries = []
        for i in selected:
            aura = self.behavior(i).land_aura
            attachment = self._noncast_aura_attachment(i, aura) if aura else None
            if aura is not None and attachment is None:
                self.emit("aura_entry_failed", instance_id=i, source_zone="graveyard")
                continue
            entries.append((i, self._entry_tapped(i), attachment))
        self.emit("mass_return", source_id=source, selected_ids=list(selected),
                  returned_ids=[i for i, _, _ in entries])
        lore_replacements = self._lore_replacements()
        for i, tapped, attachment in entries:
            target, version, color = attachment or (None, None, None)
            s.move(i, Zone.GRAVEYARD, Zone.BATTLEFIELD, tapped=tapped,
                   attached_to=target, attached_to_version=version, chosen_color=color)
            if attachment is not None:
                self._record_attachment(i, attachment)
            self.emit("enter", instance_id=i, name=s.definition(i).name, tapped=tapped, is_token=False)
        if entries:
            ids = tuple(i for i, _, _ in entries)
            self._entry_lore(ids, lore_replacements)
            self._queue_triggers(RulesEvent("enter", ids), defer=True)

    def _pay_mana(self, payment: Payment, source: str):
        s = self.state
        # Validate the full sequence before mutating state. The output of
        # an activation is not available to pay that activation's own cost.
        available = {a.source_id: a for a in self.sources() if a.available}
        pool = s.mana_pool
        used = set()
        for activation in payment.activations:
            i = activation.source_id
            ability = available.get(i)
            input_mana = activation.input_mana
            if (ability is None or i in used or len(input_mana) != 6
                    or any(type(n) is not int or n < 0 for n in input_mana)
                    or any(n > v for n, v in zip(input_mana, pool))):
                raise ValueError("Illegal mana activation sequence")
            if sum(input_mana) == 1:
                options = ability.paid_options
            elif input_mana == ZERO:
                options = ability.options
            else:
                raise ValueError("Unsupported mana activation cost")
            if (len(activation.output) != 6
                    or any(type(n) is not int or n < 0 for n in activation.output)
                    or activation.output not in options):
                raise ValueError("Illegal mana ability output")
            used.add(i)
            pool = tuple(v - n + o for v,n,o in zip(pool,input_mana,activation.output))
        if (len(payment.spent) != 6 or len(payment.remaining) != 6
                or any(type(n) is not int or n < 0 or n > v
                       for n, v in zip(payment.spent, pool))
                or any(type(n) is not int or n < 0 for n in payment.remaining)
                or tuple(v-n for v,n in zip(pool,payment.spent)) != payment.remaining):
            raise ValueError("Inconsistent mana payment")
        for activation in payment.activations:
            s.permanents[activation.source_id].tapped = True
            if activation.input_mana != ZERO:
                self.emit("mana_activation_cost", source_id=activation.source_id,
                          spent=list(activation.input_mana))
            self.emit("mana_activation", source_id=activation.source_id, output=list(activation.output))
        s.mana_pool = payment.remaining
        s.mana_spent += sum(payment.spent) + sum(sum(a.input_mana) for a in payment.activations)
        self.emit("payment", instance_id=source, spent=list(payment.spent), remaining=list(payment.remaining))

    def _mill_cards(self, source: str, amount: int) -> tuple[str, ...]:
        s = self.state
        milled = tuple(s.zones[Zone.LIBRARY][:amount])
        for i in milled:
            self.move_card(i, Zone.LIBRARY, Zone.GRAVEYARD)
            self.emit("mill", source_id=source, instance_id=i)
            if s.outcome:
                break
        self._observe_revealed_library_top()
        return tuple(i for i in milled if i in s.zones[Zone.GRAVEYARD])

    def _return_graveyard(self, effect: str, item: StackItem):
        s = self.state
        i = item.target_id
        if i is None:
            return
        if (i not in self._graveyard_candidates(effect) or s.zone_versions[i] != item.target_version):
            self.emit("ability_fizzled", item_id=item.item_id, target_id=i)
            return
        if effect == "whip_reanimate":
            self._enter(i, Zone.GRAVEYARD, whip_item=item)
        elif effect in ("return_enchantment_battlefield", "return_creature_planeswalker_battlefield"):
            self.move_card(i, Zone.GRAVEYARD, Zone.BATTLEFIELD)
            if not s.outcome and i in s.permanents:
                self.emit("return_graveyard_battlefield", source_id=item.source_id, target_id=i)
        elif effect == "return_enchantment_top":
            self.move_card(i, Zone.GRAVEYARD, Zone.LIBRARY)
            if not s.outcome:
                s.zones[Zone.LIBRARY].remove(i)
                s.zones[Zone.LIBRARY].insert(0, i)
                self.emit("return_library_top", source_id=item.source_id, target_id=i)
                self._observe_revealed_library_top()
        else:
            self.move_card(i, Zone.GRAVEYARD, Zone.HAND)
            if not s.outcome:
                self.emit("return_graveyard_hand", source_id=item.source_id, target_id=i)

    def _resolve_effect(self, effect: EffectSpec, source: str, item: StackItem):
        s = self.state
        if effect.effect == "draw":
            for _ in range(effect.amount):
                self.draw(extra=True, source=source)
                if s.outcome:
                    break
        elif effect.effect == "composer_place":
            # The threshold and the choice are determined on resolution.
            # This is placement, not casting or playing a land.
            count = sum("Enchantment" in t for t in battlefield_types(self).values())
            candidates = tuple(i for i in s.zones[Zone.HAND]
                               if s.definition(i).is_land or
                               (count >= 6 and "Creature" in s.definition(i).types))
            choose = getattr(self._pilot, "choose_composer_placement", None)
            selected = choose(self, source, candidates) if choose and candidates else (
                candidates[0] if candidates else None)
            if selected is not None and selected not in candidates:
                raise ValueError("Invalid Composer placement choice")
            self.emit("composer_place", source_id=source, selected_id=selected,
                      enchantments=count)
            if selected is not None:
                if not self._supported_layout(selected) or (
                        "Aura" in s.definition(selected).subtypes and
                        self.behavior(selected).land_aura is None):
                    self.request_review((source, selected), "Unsupported Composer entry")
                    return
                self._enter(selected, Zone.HAND, force_tapped=True)
        elif effect.effect == "opponent_team_minus_pt":
            self.emit("opponent_team_minus_pt", source_id=source, amount=effect.amount,
                      affected_ids=[], reason="inert_opponents")
        elif effect.effect == "whip_delayed_exile":
            target = item.subject_id
            matched = target in s.permanents and s.zone_versions[target] == item.subject_version
            if matched:
                self.move_card(target, Zone.BATTLEFIELD, Zone.EXILE)
            self.emit("whip_delayed_exile", instance_id=target, matched=matched)
        elif effect.effect == "return_distinct_permanents":
            self._return_distinct_permanents(source)
        elif effect.effect == "search_land":
            self._search_land(effect.land_search, effect.amount, source)
        elif effect.effect == "scry":
            library = s.zones[Zone.LIBRARY]
            if library:
                top = library[0]
                choose = getattr(self._pilot, "choose_scry_bottom", None)
                bottom = choose(self, top) if choose else False
                if type(bottom) is not bool:
                    raise ValueError("Invalid scry choice")
                if bottom:
                    library.append(library.pop(0))
                self.emit("scry", source_id=source, looked_id=top, bottom=bottom)
            else:
                self.emit("scry", source_id=source, looked_id=None, bottom=False)
            self._observe_revealed_library_top()
        elif effect.effect == "return_land_hand":
            candidates = tuple(i for i in s.permanents if s.definition(i).is_land)
            if candidates:
                choose = getattr(self._pilot, "choose_return_land", None)
                selected = choose(self, source, candidates) if choose else candidates[0]
                if selected not in candidates:
                    raise ValueError("Invalid mandatory return-land choice")
                self.emit("return_land", source_id=source, selected_id=selected)
                self.move_card(selected, Zone.BATTLEFIELD, Zone.HAND)
        elif effect.effect == "gain_life":
            s.life += effect.amount
            self.emit("gain_life", source_id=source, amount=effect.amount)
        elif effect.effect == "create_token":
            self.create_tokens(effect.token, effect.amount, source)
        elif effect.effect == "populate":
            self._populate(source)
        elif effect.effect == "mill":
            self._mill_cards(source, effect.amount)
        elif effect.effect == "mill_recover":
            candidates = self._mill_cards(source, effect.amount)
            if s.outcome:
                return
            spec = effect.mill_recovery
            payment = plan_payment(ManaCost.parse(spec.mana_cost), self.sources(), s.mana_pool)
            selected = None
            if payment is not None and s.life >= spec.life_cost:
                choose = getattr(self._pilot, "choose_milled_recovery", None)
                selected = (choose(self, source, candidates, spec.life_cost) if choose and candidates
                            else candidates[0] if candidates and s.life > spec.life_cost else None)
            if selected is not None:
                if selected not in candidates:
                    raise ValueError("Recovery must select a card milled by this effect")
                self._pay_mana(payment, source)
                s.life -= spec.life_cost
                self.emit("pay_life", source_id=source, amount=spec.life_cost, reason="mill_recovery")
                self.move_card(selected, Zone.GRAVEYARD, Zone.HAND)
            self.emit("mill_recovery", source_id=source, milled=list(candidates), selected_id=selected)
        elif effect.effect == "search_graveyard":
            # Unrestricted search: if the library is nonempty one card must
            # be found. Candidates are shown only during this search.
            candidates = tuple(sorted(s.zones[Zone.LIBRARY], key=lambda i: (s.definition(i).name, i)))
            choose = getattr(self._pilot, "choose_tutor_graveyard", None)
            selected = choose(self, source, candidates) if choose and candidates else (candidates[0] if candidates else None)
            if (candidates and selected not in candidates) or (not candidates and selected is not None):
                raise ValueError("Unrestricted tutor must find a card if possible")
            if selected is not None:
                self.move_card(selected, Zone.LIBRARY, Zone.GRAVEYARD)
            self.emit("search_graveyard", source_id=source, selected_id=selected)
            self._shuffle_rng.shuffle(s.zones[Zone.LIBRARY])
            self.emit("shuffle", source_id=source, library_order=list(s.zones[Zone.LIBRARY]))
            self._observe_revealed_library_top(force=True)
        elif effect.effect == "discard":
            for _ in range(min(effect.amount, len(s.zones[Zone.HAND]))):
                choose = getattr(self._pilot, "discard", None)
                i = choose(self) if choose else s.zones[Zone.HAND][0]
                if i not in s.zones[Zone.HAND]:
                    raise ValueError("Invalid discard choice")
                self.move_card(i, Zone.HAND, Zone.GRAVEYARD)
                self.emit("discard", source_id=source, instance_id=i)
                if s.outcome:
                    break
        elif effect.effect in ("return_graveyard_hand", "return_creature_enchantment_hand", "return_enchantment_top", "return_enchantment_battlefield", "return_creature_planeswalker_battlefield"):
            self._return_graveyard(effect.effect, item)
        elif effect.effect == "exile_enchantment_copy":
            self._exile_enchantment_copy(item)
        elif effect.effect in ("add_plus_counters", "add_minus_counters"):
            if source in s.permanents and s.zone_versions[source] == item.source_version:
                self.add_counters(source, plus=effect.amount if effect.effect == "add_plus_counters" else 0,
                                  minus=effect.amount if effect.effect == "add_minus_counters" else 0)
        elif effect.effect == "add_named_counters":
            if source in s.permanents and s.zone_versions[source] == item.source_version:
                self.add_named_counters(source, effect.counter_name, effect.amount)
        elif effect.effect == "team_counters_vigilance":
            # The affected set is fixed at resolution, not on trigger or later entries.
            affected = tuple(i for i, t in battlefield_types(self).items() if "Creature" in t)
            for i in affected:
                self.add_counters(i, plus=effect.amount)
                if s.outcome:
                    return
            for i in affected:
                p = s.permanents[i]
                p.temporary_keywords = tuple(dict.fromkeys((*p.temporary_keywords, "vigilance")))
            self.emit("temporary_keywords", instance_ids=list(affected), keywords=["vigilance"])
        elif effect.effect == "team_hexproof_indestructible":
            affected = tuple(s.permanents)
            for i in affected:
                p = s.permanents[i]
                p.temporary_keywords = tuple(sorted(set(p.temporary_keywords) | {"hexproof", "indestructible"}))
            self.emit("temporary_keywords", instance_ids=list(affected), keywords=["hexproof", "indestructible"])
        elif effect.effect == "animate_self":
            if source in s.permanents and s.zone_versions[source] == item.source_version:
                self._animate(source, 6, ("Nightmare", "God"), ("menace", "deathtouch"), ("Legendary",))
        elif effect.effect == "destroy_nonenchantment_creatures":
            types = battlefield_types(self)
            stats = battlefield_characteristics(self)
            victims = tuple(i for i, t in types.items() if "Creature" in t and "Enchantment" not in t
                            and "indestructible" not in stats[i].keywords)
            self.emit("destroy_batch", source_id=source, instance_ids=list(victims))
            if victims:
                self._move_to_graveyard_batch(victims, {i: "destroy" for i in victims})
        elif effect.effect == "copy_subject":
            i = item.subject_id
            if i not in s.permanents or s.zone_versions[i] != item.subject_version:
                self.request_review((source, i), "Copy of departed object requires last-known information")
            else:
                self.create_copies(i, 1, source)
        elif effect.effect == "helvault_exile":
            self._linked_exile(item)
        elif effect.effect == "grasp_exile":
            self.emit("grasp_exile_skipped", source_id=source, item_id=item.item_id,
                      selected_ids=[], reason="inert_opponents")
        else:
            from .saga_effects import resolve_saga_effect
            if not resolve_saga_effect(self, effect, source, item):
                raise ValueError(f"Unhandled authored effect: {effect.effect}")

    def _resolve_trigger(self, item: StackItem):
        ability = item.effect
        assert ability is not None
        s = self.state
        if item.target_id is not None and ability.effect in TARGETED_EFFECTS and (
                item.target_id not in self._graveyard_candidates(ability.effect)
                or s.zone_versions[item.target_id] != item.target_version):
            self.emit("trigger_fizzled", item_id=item.item_id, target_id=item.target_id)
            return
        if ability.once_each_turn and self._once_key(item) in self._once_used:
            self.emit("trigger_once_used", item_id=item.item_id, source_id=item.source_id)
            return
        if ability.optional:
            accept = getattr(self._pilot, "accept_trigger", None)
            if accept and not accept(self, item):
                self.emit("trigger_declined", item_id=item.item_id)
                return
        if ability.once_each_turn:
            self._once_used.add(self._once_key(item))
        if ability.modes and item.mode_index is None:
            raise ValueError("Modal trigger has no chosen mode")
        if item.chapter_number is not None:
            self.emit("saga_chapter_resolved", instance_id=item.source_id,
                      chapter=item.chapter_number, item_id=item.item_id)
        for effect in ability.effects(item.mode_index):
            if s.outcome:
                break
            self._resolve_effect(effect, item.source_id, item)

    def _resolve_spell(self, item: StackItem):
        i = item.source_id
        s = self.state
        b = self.behavior(i)
        d = s.definition(i)
        if {"Sorcery", "Instant"} & set(s.definition(i).types):
            for _ in range(b.draw_on_resolve):
                self.draw(extra=True, source=i)
                if s.outcome:
                    return
            for effect in b.resolve_effects:
                self._resolve_effect(effect, i, item)
                if s.outcome:
                    return
            s.move(i, Zone.RESOLVING, Zone.GRAVEYARD)
            self.emit("resolve", instance_id=i, destination="graveyard")
        elif b.land_aura is not None:
            if not self._aura_target_legal(b.land_aura, item.target_id, item.target_version, targeted=True):
                s.move(i, Zone.RESOLVING, Zone.GRAVEYARD)
                self.emit("aura_fizzled", instance_id=i, target_id=item.target_id)
                return
            color = item.chosen_color
            if b.land_aura.choose_color:
                choose = getattr(self._pilot, "choose_aura_color", None)
                color = choose(self, i, item.target_id, color) if choose else color
                if color not in tuple(SYMBOLS[:5]):
                    raise ValueError("Illegal Aura entry color")
            s.move(i, Zone.RESOLVING, Zone.BATTLEFIELD, tapped=b.enters_tapped,
                   attached_to=item.target_id, attached_to_version=item.target_version, chosen_color=color)
            self.emit("attach", instance_id=i, target_id=item.target_id,
                      target_version=item.target_version, chosen_color=color)
            self.emit("enter", instance_id=i, name=d.name, tapped=b.enters_tapped, is_token=False)
            self.emit("resolve", instance_id=i, destination="battlefield")
            self._queue_triggers(RulesEvent("enter", (i,), cast_entry=True))
        else:
            # Record the spell resolution before its newly discovered ETB
            # triggers are placed on the stack.
            lore_replacements = self._lore_replacements()
            s.move(i, Zone.RESOLVING, Zone.BATTLEFIELD, tapped=b.enters_tapped)
            self.emit("enter", instance_id=i, name=s.definition(i).name, tapped=b.enters_tapped, is_token=False)
            self.emit("resolve", instance_id=i, destination="battlefield")
            self._entry_lore((i,), lore_replacements)
            self._queue_triggers(RulesEvent("enter", (i,), cast_entry=True))

    def resolve_stack(self):
        """Solo auto-pass priority; no responses or multiplayer APNAP."""
        if self._resolving:
            raise ValueError("Cannot resolve stack recursively")
        resolved = 0
        self._priority_boundary()
        while self.stack and not self.state.outcome:
            if resolved >= self.stack_limit:
                self._cap("stack_cap", limit=self.stack_limit, stage="resolution")
                break
            item = self.stack.pop()
            resolved += 1
            self.emit("stack_resolve", item_id=item.item_id, stack_kind=item.kind,
                      source_id=item.source_id)
            self._resolving = True
            self._current_item = item
            try:
                if item.kind == "spell":
                    self._resolve_spell(item)
                elif item.kind == "cycle":
                    self.draw(extra=True, source=item.source_id)
                elif item.kind == "activation":
                    if item.event == "animate_land":
                        self._animate_land(item)
                    elif item.event == "equip":
                        self._equip(item)
                    elif item.event == "tutor_enchantment_top":
                        self._tutor_enchantment_top(item.source_id)
                    elif item.event == "self_indestructible":
                        i = item.source_id
                        if i in self.state.permanents and self.state.zone_versions[i] == item.source_version:
                            p = self.state.permanents[i]
                            p.temporary_keywords = tuple(sorted(set(p.temporary_keywords) | {"indestructible"}))
                            self.emit("temporary_keyword", instance_id=i, keyword="indestructible")
                    else:
                        self._return_graveyard(item.event, item)
                else:
                    self._resolve_trigger(item)
            finally:
                self._resolving = False
                self._current_item = None
            self._priority_boundary()

    def execute(self, action: Action, reason: str = "manual", *, pilot=None):
        if action not in self.legal_actions():
            raise ValueError("Illegal or stale action")
        self._pilot = pilot
        s = self.state
        i = action.instance_id
        d = s.definition(i)
        if not self._supported_layout(i) or ("Aura" in d.subtypes and self.behavior(i).land_aura is None):
            self.request_review((i,), "Unsupported card layout or Aura targeting")
            return
        if action.kind == "land":
            source = Zone.LIBRARY if action.land_from_library else Zone.HAND
            self.emit("decision", action=action.kind, instance_id=i, name=d.name, reason=reason,
                      origin=source.value)
            self._enter(i, source, land_play=True)
        else:
            self.emit("decision", action=action.kind, instance_id=i, name=d.name, reason=reason)
            payment = action.payment
            assert payment is not None
            source = Zone.COMMAND if i in s.zones[Zone.COMMAND] else Zone.HAND
            locked_cost = self.casting_cost(i) if action.kind == "cast" else None
            self._pay_mana(payment, i)
            if action.kind == "activate":
                spec = self.activation_spec(i)
                item = replace(self._item("activation", i, i, event=spec.effect),
                               target_id=action.target_id, target_version=s.zone_versions[action.target_id] if action.target_id is not None else None)
                if spec.tap_source:
                    s.permanents[i].tapped = True
                if spec.exile_source:
                    s.move(i, Zone.BATTLEFIELD, Zone.EXILE)
                    self.emit("zone_move", instance_id=i, source="battlefield", destination="exile",
                              zone_version=s.zone_versions[i], reason="activation_cost")
                    if i == s.commander_id:
                        self._commander_pending = (Zone.EXILE, s.zone_versions[i])
                    self._release_linked_exiles()
                victim = i if spec.sacrifice_source else action.sacrifice_id
                if victim is not None:
                    self._move_to_graveyard_batch((victim,), {victim: "sacrifice_cost"})
                    if s.outcome:
                        return
                    self.emit("sacrifice", instance_id=victim, source_id=i, reason="activation_cost")
                self.emit("activate", instance_id=i, target_id=action.target_id, effect=spec.effect,
                          tap_source=spec.tap_source, exile_source=spec.exile_source,
                          sacrifice_id=victim)
                self.stack.append(item)
                self.emit("stack_push", item_id=item.item_id, stack_kind="activation", source_id=i)
                self._priority_boundary()
                self.resolve_stack()
                s.assert_invariants()
                return
            if action.kind == "cycle":
                s.move(i, Zone.HAND, Zone.GRAVEYARD)
                self.emit("cycle", instance_id=i, name=d.name)
                self.emit("discard", instance_id=i, name=d.name, reason="cycling_cost")
                item = self._item("cycle", i, i)
                self.stack.append(item)
                self.emit("stack_push", item_id=item.item_id, stack_kind="cycle", source_id=i)
                self._priority_boundary()
                self.resolve_stack()
                s.assert_invariants()
                return
            s.move(i, source, Zone.RESOLVING)
            s.spells_cast += 1
            if source == Zone.COMMAND:
                s.commander_casts += 1
            self.emit("cast", instance_id=i, name=d.name, origin=source.value,
                      target_id=action.target_id, uncounterable=self.spell_is_uncounterable(i),
                      locked_cost=asdict(locked_cost))
            item = self._item("spell", i, i)
            if action.target_id is not None:
                item = replace(item, target_id=action.target_id,
                               target_version=s.zone_versions[action.target_id],
                               chosen_color=action.chosen_color)
                self.emit("spell_target", item_id=item.item_id, target_id=item.target_id,
                          target_version=item.target_version)
            self.stack.append(item)
            self.emit("stack_push", item_id=item.item_id, stack_kind="spell", source_id=i)
            self._queue_triggers(RulesEvent("cast", (i,)))
        self.resolve_stack()
        s.assert_invariants()

    def snapshot(self):
        s = self.state
        definitions = [s.definition(i) for i in s.zones[Zone.BATTLEFIELD]]
        return {"turn": s.turn, "life": s.life,
                "hand_size": len(s.zones[Zone.HAND]),
                "library_size": len(s.zones[Zone.LIBRARY]),
                "lands": sum(d.is_land for d in definitions),
                "lands_played": s.lands_played, "land_play_limit": self.land_play_limit(),
                "permanents": len(definitions),
                "enchantments": sum("Enchantment" in d.types for d in definitions),
                "creatures": sum("Creature" in t for t in battlefield_types(self).values()),
                "opponent_attack_tax": self.opponent_attack_tax(),
                "opponent_creature_entry_tapped": self.opponent_entry_tapped(("Creature",)),
                "revealed_library_top": self.revealed_library_top(),
                "draw_engines": sum(any(any(e.effect == "draw" for e in a.effects()) and a.event != "self_enter"
                                        for a in self.behavior(i).triggered_abilities())
                                    for i in s.zones[Zone.BATTLEFIELD]),
                "tokens": sum(s.cards[i].is_token for i in s.zones[Zone.BATTLEFIELD]),
                "extra_draws": s.extra_draws, "spells_cast": s.spells_cast,
                "mana_spent": s.mana_spent, "commander_casts": s.commander_casts,
                "graveyard_size": len(s.zones[Zone.GRAVEYARD]),
                "exile_size": len(s.zones[Zone.EXILE]),
                "ceased_tokens": len(s.ceased_tokens),
                "combat_damage": s.combat_damage, "commander_damage": s.commander_damage,
                "turn_combat_damage": s.turn_combat_damage, "attacks_declared": s.attacks_declared,
                "outcome": s.outcome}

    def _main(self, phase, pilot, action_limit):
        self.enter_phase(phase)
        for _ in range(action_limit):
            if self.state.outcome:
                return
            action, reason = pilot.choose(self, self.legal_actions())
            if action is None:
                self.emit("pass", reason=reason)
                return
            self.execute(action, reason, pilot=pilot)
        if not self.state.outcome and self.legal_actions():
            self.state.outcome = "action_cap"
            self.emit("action_cap")

    def run(self, pilot, turns: int = 8, action_limit: int = 300):
        if self.state.turn or self.state.outcome:
            raise ValueError("Game has already started")
        if not 1 <= turns <= 20 or not 1 <= action_limit <= 1000:
            raise ValueError("Invalid run limits")
        s = self.state
        self._pilot = pilot
        for turn in range(1, turns + 1):
            s.turn, s.lands_played = turn, 0
            self._once_used.clear()
            s.turn_combat_damage = 0
            self.enter_phase(Phase.UNTAP)
            for permanent in s.permanents.values():
                permanent.tapped = False
            self.enter_phase(Phase.UPKEEP)
            if not s.outcome:
                self.enter_phase(Phase.DRAW)
                self.draw()
            if not s.outcome:
                self._main(Phase.MAIN1, pilot, action_limit)
            if not s.outcome:
                self.enter_phase(Phase.COMBAT)
                if self.combat_enabled:
                    choose = getattr(pilot, "choose_attackers", None)
                    candidates = self.legal_attackers()
                    attackers = tuple(choose(self, candidates)) if choose else candidates
                    self.combat(attackers, pilot=pilot)
                else:
                    self.emit("combat_skipped", reason="Combat disabled for noncombat benchmark")
                if not s.outcome:
                    self._main(Phase.MAIN2, pilot, action_limit)
            if not s.outcome:
                self.enter_phase(Phase.END)
                self.enter_phase(Phase.CLEANUP)
                while len(s.zones[Zone.HAND]) > 7:
                    i = pilot.discard(self)
                    if i not in s.zones[Zone.HAND]:
                        raise ValueError("Pilot selected invalid discard")
                    s.move(i, Zone.HAND, Zone.GRAVEYARD)
                    self.emit("discard", instance_id=i, name=s.definition(i).name)
                self._cleanup_effects()
                self._priority_boundary()
                self.resolve_stack()
            s.assert_invariants()
            self.snapshots.append(self.snapshot())
            if s.outcome:
                break
        if not s.outcome:
            s.outcome = "horizon"
        self.emit("finished", outcome=s.outcome)
        effective = battlefield_types(self)
        stats = battlefield_characteristics(self)
        subtypes = battlefield_subtypes(self)
        supertypes = battlefield_supertypes(self)
        keywords = battlefield_keywords(self, stats=stats)
        return {"schema_version": 16, "checkpoint": "M1-paid-mana",
                "seed": self.seed, "deck_digest": self.deck_digest,
                "card_data_digest": self.card_data_digest,
                "pilot": pilot.name, "turn_limit": turns,
                "initial_zones": self.initial_zones,
                "card_instances": {i: {"name": c.definition.name,
                    "definition_id": c.definition.card_id, "source_revision": c.definition.source_revision,
                    "is_token": c.is_token, "token_spec": asdict(c.token_spec) if c.token_spec else None,
                    "zone_version": s.zone_versions[i], "ceased": i in s.ceased_tokens}
                    for i, c in s.cards.items()},
                "final_zones": {z.value: list(ids) for z, ids in s.zones.items()},
                "final_permanents": {i: asdict(p) for i, p in s.permanents.items()},
                "final_characteristics": {i: {"types": list(t), "subtypes": list(subtypes[i]),
                    "supertypes": list(supertypes[i]), "keywords": sorted(keywords[i]), **(
                    {"power": stats[i].power, "toughness": stats[i].toughness} if i in stats else {})}
                    for i, t in effective.items()},
                "action_limit_per_main": action_limit, "outcome": s.outcome,
                "token_limit": self.token_limit, "stack_limit": self.stack_limit,
                "combat_enabled": self.combat_enabled,
                "pending_stack": [asdict(i) for i in self.stack],
                "waiting_triggers": [asdict(i) for i in self._pending_triggers],
                "linked_exiles": [asdict(i) for i in self.linked_exiles],
                "delayed_exiles": [asdict(i) for i in self.delayed_exiles],
                "scope": ("strict curated deck, solo unblocked combat metric, no opponents" if self.combat_enabled
                          else "strict curated deck, solo auto-pass stack, combat disabled, no opponents"),
                "snapshots": self.snapshots, "events": self.events}
