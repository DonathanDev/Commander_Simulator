"""Deterministic solo turn engine; strict curated behavior coverage.

No opponents, attacks, priority, target selection, tokens, replacement
effects, or arbitrary card rules. The explicit behavior set is deliberately
small; metadata-only cards are not playable.
"""
from collections import Counter
from dataclasses import dataclass, asdict
import hashlib
import json
from .behaviors import Behavior
from .cards import CardCatalog, Coverage
from .deck import Deck
from .game_state import CardInstance, GameState, Phase, Zone
from .mana import ManaSource, Payment, ZERO, mana, plan_payment
from .opening import opening, LandPolicy

@dataclass(frozen=True)
class Action:
    kind: str
    instance_id: str
    payment: Payment | None = None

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
                 policy: LandPolicy = LandPolicy()):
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
            if not definition.is_land and "Sorcery" not in types and b.draw_on_resolve:
                raise ValueError(f"Unsupported permanent resolution draw: {definition.name}")
            if definition.is_land:
                if types != {"Land"} or not (b.mana_options or b.mana_count_type) or b.draw_on_resolve:
                    raise ValueError(f"Unsupported land behavior: {definition.name}")
            else:
                definition.fixed_cost()
                if not (types <= {"Creature", "Artifact", "Enchantment"}
                        or types == {"Sorcery"}):
                    raise ValueError(f"Unsupported spell type: {definition.name}")
                if types == {"Sorcery"} and (b.mana_options or b.enters_tapped or b.haste
                        or b.draw_on_self_enter or b.draw_on_cast_type or b.draw_on_enter_type
                        or b.mana_count_type or b.reduce_type):
                    raise ValueError(f"Unsupported sorcery behavior: {definition.name}")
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
        self.deck_digest = deck.digest()
        self.initial_zones = {z.value: list(ids) for z, ids in zones.items()}
        self.events = []
        self.snapshots = []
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
        self.emit("review_required", instance_ids=list(instance_ids), evidence=evidence)
        return evidence

    def behavior(self, instance_id: str) -> Behavior:
        return self.behaviors[self.state.definition(instance_id).card_id]

    def enter_phase(self, phase: Phase):
        if self.state.mana_pool != ZERO:
            self.emit("mana_emptied", amount=list(self.state.mana_pool))
        self.state.mana_pool = ZERO
        self.state.phase = phase
        self.emit("phase")

    def draw(self, *, extra: bool = False, source: str | None = None):
        s = self.state
        if s.outcome:
            return
        if not s.zones[Zone.LIBRARY]:
            s.outcome = "deck_out"
            self.emit("deck_out")
            return
        instance = s.zones[Zone.LIBRARY][0]
        s.move(instance, Zone.LIBRARY, Zone.HAND)
        s.extra_draws += int(extra)
        self.emit("draw", instance_id=instance, name=s.definition(instance).name,
                  extra=extra, source_id=source)

    def sources(self) -> tuple[ManaSource, ...]:
        s = self.state
        battlefield = s.zones[Zone.BATTLEFIELD]
        sources = []
        for i in battlefield:
            b = self.behavior(i)
            options = b.mana_options
            if b.mana_count_type:
                count = sum(b.mana_count_type in s.definition(j).types for j in battlefield)
                options = tuple(mana(*([symbol] * count)) for symbol in b.mana_count_colors) if count else ()
            if options:
                sources.append(ManaSource(
                    i, options, tapped=s.permanents[i].tapped,
                    creature="Creature" in s.definition(i).types,
                    summoning_sick=s.permanents[i].entered_turn == s.turn,
                    haste=b.haste))
        return tuple(sources)

    def legal_actions(self) -> tuple[Action, ...]:
        s = self.state
        if s.outcome or s.phase not in (Phase.MAIN1, Phase.MAIN2):
            return ()
        actions = []
        sources = self.sources()
        for i in s.zones[Zone.HAND] + s.zones[Zone.COMMAND]:
            d = s.definition(i)
            if d.is_land:
                if s.lands_played == 0 and i in s.zones[Zone.HAND]:
                    actions.append(Action("land", i))
                continue
            cost = d.fixed_cost()
            if i in s.zones[Zone.COMMAND]:
                if i != s.commander_id:
                    continue
                cost = cost.add_generic(2 * s.commander_casts)
            reduction = sum(self.behavior(j).reduce_generic
                            for j in s.zones[Zone.BATTLEFIELD]
                            if self.behavior(j).reduce_type in d.types)
            cost = cost.reduce_generic(reduction)
            payment = plan_payment(cost, sources, s.mana_pool)
            if payment is not None:
                actions.append(Action("cast", i, payment))
        return tuple(actions)

    def _trigger(self, event: str, subject: str, observers: tuple[str, ...]):
        types = self.state.definition(subject).types
        for i in observers:
            b = self.behavior(i)
            required = b.draw_on_cast_type if event == "cast" else b.draw_on_enter_type
            if required and required in types:
                self.emit("trigger", source_id=i, event=event, subject_id=subject)
                self.draw(extra=True, source=i)
                if self.state.outcome:
                    break

    def _enter(self, instance: str, source: Zone):
        s = self.state
        b = self.behavior(instance)
        s.move(instance, source, Zone.BATTLEFIELD, tapped=b.enters_tapped)
        self.emit("enter", instance_id=instance, name=s.definition(instance).name,
                  tapped=b.enters_tapped)
        # Existing and new permanents can observe this entrance. Self-specific
        # and general type-based triggers are separate authored primitives.
        self._trigger("enter", instance, tuple(s.zones[Zone.BATTLEFIELD]))
        for _ in range(b.draw_on_self_enter):
            if s.outcome:
                break
            self.emit("trigger", source_id=instance, event="self_enter", subject_id=instance)
            self.draw(extra=True, source=instance)

    def execute(self, action: Action, reason: str = "manual"):
        if action not in self.legal_actions():
            raise ValueError("Illegal or stale action")
        s = self.state
        i = action.instance_id
        d = s.definition(i)
        self.emit("decision", action=action.kind, instance_id=i, name=d.name, reason=reason)
        if action.kind == "land":
            s.lands_played += 1
            self._enter(i, Zone.HAND)
        else:
            payment = action.payment
            assert payment is not None
            source = Zone.COMMAND if i in s.zones[Zone.COMMAND] else Zone.HAND
            for a in payment.activations:
                s.permanents[a.source_id].tapped = True
                self.emit("mana_activation", source_id=a.source_id, output=list(a.output))
            s.mana_pool = payment.remaining
            s.mana_spent += sum(payment.spent)
            self.emit("payment", instance_id=i, spent=list(payment.spent),
                      remaining=list(payment.remaining))
            s.move(i, source, Zone.RESOLVING)
            s.spells_cast += 1
            if source == Zone.COMMAND:
                s.commander_casts += 1
            self.emit("cast", instance_id=i, name=d.name, origin=source.value)
            self._trigger("cast", i, tuple(s.zones[Zone.BATTLEFIELD]))
            if s.outcome:
                return  # Pending spell remains in resolving zone in terminal trace.
            b = self.behavior(i)
            if "Sorcery" in d.types:
                for _ in range(b.draw_on_resolve):
                    self.draw(extra=True, source=i)
                    if s.outcome:
                        return
                s.move(i, Zone.RESOLVING, Zone.GRAVEYARD)
                self.emit("resolve", instance_id=i, destination="graveyard")
            else:
                self._enter(i, Zone.RESOLVING)
                if s.outcome:
                    return
                for _ in range(b.draw_on_resolve):
                    self.draw(extra=True, source=i)
                    if s.outcome:
                        return
                self.emit("resolve", instance_id=i, destination="battlefield")
        s.assert_invariants()

    def snapshot(self):
        s = self.state
        definitions = [s.definition(i) for i in s.zones[Zone.BATTLEFIELD]]
        return {"turn": s.turn, "life": s.life,
                "hand_size": len(s.zones[Zone.HAND]),
                "library_size": len(s.zones[Zone.LIBRARY]),
                "lands": sum(d.is_land for d in definitions),
                "permanents": len(definitions),
                "enchantments": sum("Enchantment" in d.types for d in definitions),
                "creatures": sum("Creature" in d.types for d in definitions),
                "draw_engines": sum(bool(self.behavior(i).draw_on_cast_type or
                                         self.behavior(i).draw_on_enter_type)
                                    for i in s.zones[Zone.BATTLEFIELD]),
                "extra_draws": s.extra_draws, "spells_cast": s.spells_cast,
                "mana_spent": s.mana_spent, "commander_casts": s.commander_casts,
                "graveyard_size": len(s.zones[Zone.GRAVEYARD]),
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
            self.execute(action, reason)
        if not self.state.outcome and self.legal_actions():
            self.state.outcome = "action_cap"
            self.emit("action_cap")

    def run(self, pilot, turns: int = 8, action_limit: int = 300):
        if self.state.turn or self.state.outcome:
            raise ValueError("Game has already started")
        if not 1 <= turns <= 20 or not 1 <= action_limit <= 1000:
            raise ValueError("Invalid run limits")
        s = self.state
        for turn in range(1, turns + 1):
            s.turn, s.lands_played = turn, 0
            self.enter_phase(Phase.UNTAP)
            for permanent in s.permanents.values():
                permanent.tapped = False
            self.enter_phase(Phase.UPKEEP)
            self.enter_phase(Phase.DRAW)
            self.draw()
            if not s.outcome:
                self._main(Phase.MAIN1, pilot, action_limit)
            if not s.outcome:
                self.enter_phase(Phase.COMBAT)
                self.emit("combat_skipped", reason="Combat not implemented in this checkpoint")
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
            s.assert_invariants()
            self.snapshots.append(self.snapshot())
            if s.outcome:
                break
        if not s.outcome:
            s.outcome = "horizon"
        self.emit("finished", outcome=s.outcome)
        return {"schema_version": 1, "checkpoint": "M1-turn-engine",
                "seed": self.seed, "deck_digest": self.deck_digest,
                "card_data_digest": self.card_data_digest,
                "pilot": pilot.name, "turn_limit": turns,
                "initial_zones": self.initial_zones,
                "card_instances": {i: {"name": c.definition.name,
                    "definition_id": c.definition.card_id, "source_revision": c.definition.source_revision}
                    for i, c in s.cards.items()},
                "final_zones": {z.value: list(ids) for z, ids in s.zones.items()},
                "action_limit_per_main": action_limit, "outcome": s.outcome,
                "scope": "strict synthetic deck, solo main phases, no combat or opponents",
                "snapshots": self.snapshots, "events": self.events}
