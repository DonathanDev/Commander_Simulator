"""Transparent first-pass greedy development policy."""
from .behaviors import BASIC_LAND_TYPES
from .mana import SYMBOLS, mana


class DevelopmentPilot:
    name = "development-v13"

    def choose(self, game, actions):
        if not actions:
            return None, "No legal supported actions"
        def score(action):
            d = game.state.definition(action.instance_id)
            b = game.behavior(action.instance_id)
            if action.kind == "land":
                bounce = any(t.effect == "return_land_hand" for t in b.triggers)
                if bounce and not any(game.state.definition(i).is_land for i in game.state.permanents):
                    return 5
                tapped = game.land_would_enter_tapped(action.instance_id)
                if (b.paid_mana_options and not b.mana_options
                        and not set(d.subtypes) & set(BASIC_LAND_TYPES)
                        and not game._all_basic_types_active()
                        and not any(game.state.mana_pool)
                        and not any(s.available and s.options for s in game.sources())):
                    # A filter without a free ability cannot seed itself.
                    # Prefer a working land drop, but still develop it if alone.
                    return 65
                return 90 if tapped else 99 if b.land_entry and b.land_entry.pay_life else 100
            if action.kind == "activate":
                spec = game.activation_spec(action.instance_id)
                if spec.effect == "equip":
                    from .game_state import Phase
                    if not game.combat_enabled or game.state.phase != Phase.MAIN1:
                        return -1
                    target = game.state.permanents[action.target_id]
                    attached = game.state.permanents[action.instance_id].attached_to
                    current = game.state.permanents.get(attached)
                    if target.tapped or target.entered_turn != game.state.turn:
                        return -1
                    if current and current.entered_turn == game.state.turn and not current.tapped:
                        return -1
                    return 45
                if spec.effect == "whip_reanimate":
                    from .game_state import Phase
                    card = game.state.definition(action.target_id)
                    handler = game.behavior(action.target_id)
                    direct = any(t.event in ("self_enter", "enter") and
                                 any(e.effect not in ("opponent_team_minus_pt",) for e in t.effects())
                                 for t in handler.triggered_abilities())
                    # A temporary creature is worth less than a permanent engine.
                    # Avoid losing an enchantment from the graveyard for weak damage.
                    power = int(card.power) if card.power and card.power.isdigit() else 0
                    combat_value = power if game.combat_enabled and game.state.phase == Phase.MAIN1 else 0
                    if direct:
                        return 49 + min(combat_value, 5)
                    if combat_value >= 4:
                        return 44 + min(combat_value, 8)
                    return -1
                if spec.sacrifice_source:
                    return 50 if game.snapshot()["draw_engines"] == 0 else -1
                if b.activation.sacrifice_other_enchantment:
                    # No opponent response windows yet: avoid speculative sacrifices.
                    return -1
                if b.activation.effect == "animate_land":
                    from .game_state import Phase
                    from .characteristics import battlefield_characteristics
                    if not game.combat_enabled or game.state.phase != Phase.MAIN1:
                        return -1
                    target = action.target_id
                    if game.state.permanents[target].tapped or target in {a.source_id for a in action.payment.activations}:
                        return -1
                    count = sum("Enchantment" in game.state.definition(i).types for i in game.state.permanents)
                    current = battlefield_characteristics(game).get(target)
                    return 40 if count >= 3 and (current is None or current.power is not None and current.power < count) else -1
                # Retrieval is below developing new engines; keep Nyx Weaver
                # milling until a valuable target is available.
                target = game.behavior(action.target_id)
                if b.activation.exile_source and not (target.token_multiplier > 1 or target.triggers
                        or target.draw_on_cast_type or target.draw_on_enter_type):
                    return -1
                return 50
            if action.kind == "cycle":
                if not d.is_land:
                    # In solo scope this removal spell has no valid target.
                    return 65 if any(t.effect == "opponent_nonland_exile" for t in b.triggers) else 20
                from .game_state import Zone
                hand_lands = sum(game.state.definition(i).is_land for i in game.state.zones[Zone.HAND])
                board_lands = sum(game.state.definition(i).is_land for i in game.state.permanents)
                return 20 if hand_lands >= 2 and board_lands >= 4 else -1
            if any(e.effect == "team_hexproof_indestructible" for e in b.resolve_effects):
                return -1
            if any(e.effect == "return_distinct_permanents" for e in b.resolve_effects):
                from .game_state import Zone
                # Hold a seven-mana recursion spell instead of wasting it
                # on an empty graveyard or a lone basic land.
                eligible = {}
                for i in game.state.zones[Zone.GRAVEYARD]:
                    card = game.state.definition(i)
                    handler = game.behavior(i)
                    if game.state.cards[i].is_token or not set(card.types) & {"Land", "Creature", "Enchantment", "Artifact"}:
                        continue
                    if handler.land_aura and not any(game._aura_target_legal(handler.land_aura, j)
                                                     for j in game.state.permanents):
                        continue
                    eligible.setdefault(card.name, i)
                values = [0 if game.state.definition(i).is_land else game.state.definition(i).fixed_cost().total
                          for i in eligible.values()]
                return 85 if sum(values) >= 7 or (len(values) >= 3 and sum(values) >= 3) else -1
            if any(any(e.effect == "draw" for e in t.effects()) and t.event != "self_enter" for t in b.triggered_abilities()):
                return 80
            if (b.mana_options or b.paid_mana_options or b.mana_count_type or b.reduce_type or b.land_aura
                    or b.extra_land_plays or b.all_basic_land_types or b.land_mana_echo or b.play_lands_from_top
                    or any(e.effect == "search_land" for e in b.resolve_effects)
                    or any(e.effect == "search_land" for t in b.triggered_abilities() for e in t.effects())):
                return 70
            if b.draw_on_resolve or b.resolve_effects or b.draw_on_self_enter or b.triggers or b.saga_chapters or b.token_multiplier != 1:
                return 60
            return 30 + min(d.fixed_cost().total, 20)
        advanced = any(a.kind == "land" and (game.behavior(a.instance_id).land_entry is not None
            or game.behavior(a.instance_id).cycling_generic
            or game.behavior(a.instance_id).triggers) for a in actions)
        deficit = self._color_needs(game) if advanced or any(a.chosen_color for a in actions) else (0,) * 5
        revealed_top = game.revealed_library_top()
        def order(action):
            # Prefer a land that will still be untapped after paying for
            # its Aura, and a chosen color that helps current hand spells.
            if action.kind == "activate":
                if action.sacrifice_id is not None:
                    return -score(action), 0, 0, action.instance_id, action.sacrifice_id, ""
                if action.target_id is None:
                    return -score(action), 0, 0, action.instance_id, "", ""
                target = game.behavior(action.target_id)
                return -score(action), 0, -target.token_multiplier, action.instance_id, action.target_id, ""
            if action.target_id is not None:
                paid = {a.source_id for a in action.payment.activations}
                tapped = game.state.permanents[action.target_id].tapped or action.target_id in paid
                color_value = deficit[SYMBOLS.index(action.chosen_color)] if action.chosen_color else 0
                return -score(action), int(tapped), -color_value, action.instance_id, action.target_id, action.chosen_color or ""
            if action.kind == "land":
                coverage = 0
                if advanced:
                    d, b = game.state.definition(action.instance_id), game.behavior(action.instance_id)
                    options = b.mana_options + tuple(mana(c) for t, c in zip(BASIC_LAND_TYPES, SYMBOLS[:5])
                                                       if t in d.subtypes)
                    coverage = sum(deficit[n] for n in range(5) if any(v[n] for v in options))
                # When the land score and coverage tie, conserve the card in
                # hand by playing a legally visible land from the library.
                land_order = ("0:" if action.instance_id == revealed_top else "1:") + action.instance_id
                return -score(action), 0, -coverage, land_order, "", ""
            return -score(action), 0, 0, action.instance_id, "", ""
        best = min(actions, key=order)
        if score(best) < 0:
            return None, "Preserve resources rather than use low-value activation"
        return best, f"Development score {score(best)}; {len(actions)} legal choices"

    def discard(self, game):
        from .game_state import Zone
        hand = game.state.zones[Zone.HAND]
        lands = sum(game.state.definition(i).is_land for i in hand)
        return min(hand, key=lambda i: (
            0 if game.state.definition(i).is_land and lands > 2 else 1 if not game.state.definition(i).is_land else 2,
            -(game.state.definition(i).fixed_cost().total if not game.state.definition(i).is_land else 0),
            i))


    def order_triggers(self, game, pending):
        # Stable default, with token creation resolving before populate when
        # both are waiting; other effects retain deterministic relative order.
        priority = {"populate": 0, "gain_life": 1, "draw": 2, "create_token": 3}
        return tuple(i.item_id for i in sorted(pending, key=lambda i: (
            2 if i.chapter_number is not None else priority.get(i.effect.effect, 2),
            -(i.chapter_number or 0))))

    def choose_trigger_mode(self, game, item, modes):
        from .characteristics import battlefield_characteristics
        # Choose at stack placement; a wider board prefers durable counters.
        if tuple(m.effect for m in modes) == ("create_token", "team_counters_vigilance"):
            multiplier = 1
            counter_multiplier = 1
            for i in game.state.permanents:
                multiplier *= game.behavior(i).token_multiplier
                counter_multiplier *= game.behavior(i).counter_multiplier
            creatures = len(battlefield_characteristics(game))
            return int(creatures > 0 and creatures * counter_multiplier >= 2 * multiplier)
        return 0

    def choose_linked_exile_target(self, game, item, candidates):
        # In the absence of pressure, preserve our development pieces.
        # Custom pilots can choose a legal own permanent to blink later.
        return None

    def choose_populate(self, game, candidates):
        # Prefer a copyable engine over a vanilla creature, then stable ID.
        def score(i):
            b = game.behavior(i)
            return (-b.token_multiplier, -len(b.triggered_abilities()), i)
        return min(candidates, key=score)


    def choose_graveyard_target(self, game, item, candidates):
        def score(i):
            b = game.behavior(i)
            unavailable_aura = (item.effect.effect == "return_enchantment_battlefield"
                                and b.land_aura is not None
                                and not any(game._aura_target_legal(b.land_aura, j)
                                            for j in game.state.permanents))
            return (unavailable_aura, -b.token_multiplier, -len(b.triggered_abilities()), i)
        return min(candidates, key=score)

    def accept_trigger(self, game, item):
        return True


    def _color_needs(self, game):
        """Current public hand/command zone demand, without reading library order."""
        from .game_state import Zone
        s = game.state
        demand = [0] * 5
        for i in s.zones[Zone.HAND] + s.zones[Zone.COMMAND]:
            d = s.definition(i)
            if not d.is_land:
                for n, required in enumerate(d.fixed_cost().color_needs[:5]):
                    demand[n] += required
        supply = [0] * 5
        for source in game.sources():
            for n in range(5):
                supply[n] += max(option[n] for option in (*source.options, *source.paid_options))
        return tuple(d / (1 + v) for d, v in zip(demand, supply))

    def choose_composer_placement(self, game, source, candidates):
        # Placement is optional and ignores casting costs. Do not replace
        # an established legendary engine merely because it is expensive.
        state = game.state
        names = {state.definition(i).name for i in state.permanents}
        eligible = tuple(i for i in candidates
                         if "Legendary" not in state.definition(i).supertypes
                         or state.definition(i).name not in names)
        if not eligible:
            return None
        land_count = sum(state.definition(i).is_land for i in state.permanents)
        def rank(i):
            d = state.definition(i)
            b = game.behavior(i)
            prefer_land = land_count < 4
            return (d.is_land != prefer_land, -len(b.triggered_abilities()),
                    -b.token_multiplier, -d.mana_value, d.name, i)
        return min(eligible, key=rank)

    def choose_tutor_enchantment(self, game, source, candidates):
        def rank(i):
            b = game.behavior(i)
            draws = any(a.event != "self_enter" and any(e.effect == "draw" for e in a.effects())
                        for a in b.triggered_abilities())
            return (not draws, -b.token_multiplier, game.state.definition(i).fixed_cost().total,
                    game.state.definition(i).name, i)
        return min(candidates, key=rank)

    def choose_tutor_graveyard(self, game, source, candidates):
        def score(i):
            d, b = game.state.definition(i), game.behavior(i)
            safe_target = ("Enchantment" in d.types and "Aura" not in d.subtypes
                           and b.copyable and ("Legendary" not in d.supertypes or not any(
                               game.state.definition(j).name == d.name for j in game.state.permanents)))
            return (not safe_target, -b.token_multiplier, -len(b.triggered_abilities()), d.name, i)
        return min(candidates, key=score)

    def choose_milled_recovery(self, game, source, candidates, life_cost):
        from .game_state import Zone
        if game.state.life <= life_cost + 5:
            return None
        need_land = not any(game.state.definition(i).is_land for i in game.state.zones[Zone.HAND])
        def score(i):
            d, b = game.state.definition(i), game.behavior(i)
            # Leave copyable multipliers in the graveyard if possible.
            return (d.is_land != need_land, b.token_multiplier > 1,
                    -len(b.triggered_abilities()), i)
        return min(candidates, key=score)

    def choose_aura_attachment(self, game, source, candidates):
        # Noncast entry chooses without targeting; prefer available mana.
        return min(candidates, key=lambda i: (
            game.state.permanents[i].tapped,
            sum(p.attached_to == i for p in game.state.permanents.values()), i))

    def choose_aura_color(self, game, source, target, proposed):
        if proposed is not None:
            return proposed
        # A freshly entering copy chooses its own color. Hand demand is
        # visible; do not recompute a full mana-source plan for every token.
        from .game_state import Zone
        demand = [0] * 5
        for i in game.state.zones[Zone.HAND] + game.state.zones[Zone.COMMAND]:
            d = game.state.definition(i)
            if not d.is_land:
                for n, required in enumerate(d.fixed_cost().color_needs[:5]):
                    demand[n] += required
        return SYMBOLS[max(range(5), key=lambda n: demand[n])]

    def choose_mass_return(self, game, source, candidates):
        unique = {}
        for i in candidates:
            unique.setdefault(game.state.definition(i).name, i)
        return tuple(unique.values())

    def choose_return_land(self, game, source, candidates):
        # A mandatory bounce may return itself. Prefer other tapped lands,
        # avoid losing Auras, then prefer simpler/replayable lands.
        def score(i):
            attached = sum(p.attached_to == i for p in game.state.permanents.values())
            return (i == source, attached, not game.state.permanents[i].tapped,
                    bool(game.behavior(i).land_entry and game.behavior(i).land_entry.pay_life), i)
        return min(candidates, key=score)

    def choose_scry_bottom(self, game, top):
        from .game_state import Zone
        # Only look at the revealed card and visible state, never future draws.
        h = sum(game.state.definition(i).is_land for i in game.state.zones[Zone.HAND])
        lands = sum(game.state.definition(i).is_land for i in game.state.permanents)
        need_land = h == 0 and lands < 5
        return game.state.definition(top).is_land != need_land

    def choose_search_lands(self, game, candidates, maximum):
        # Prioritize untapped entries and colors needed by the visible hand.
        # Candidate identities are legitimately visible while searching;
        # the pilot does not use their order in the hidden library.
        need = list(self._color_needs(game))
        selected = []
        remaining = list(candidates)
        while remaining and len(selected) < maximum:
            def options(i):
                b = game.behavior(i)
                types = game.state.definition(i).subtypes
                return tuple(set(b.mana_options) | {
                    mana(c) for t, c in zip(BASIC_LAND_TYPES, SYMBOLS[:5]) if t in types})
            def score(i):
                outs = options(i)
                coverage = sum(need[n] for n in range(5) if any(v[n] for v in outs))
                return (game.land_would_enter_tapped(i), -coverage, -len(outs),
                        game.state.definition(i).name, i)
            i = min(remaining, key=score)
            selected.append(i)
            remaining.remove(i)
            for n in range(5):
                if any(v[n] for v in options(i)):
                    need[n] /= 2
        return tuple(selected)
