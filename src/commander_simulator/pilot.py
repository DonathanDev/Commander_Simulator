"""Transparent first-pass greedy development policy."""
from .behaviors import BASIC_LAND_TYPES
from .mana import SYMBOLS, mana


class DevelopmentPilot:
    name = "development-v2"

    def choose(self, game, actions):
        if not actions:
            return None, "No legal supported actions"
        def score(action):
            d = game.state.definition(action.instance_id)
            b = game.behavior(action.instance_id)
            if action.kind == "land":
                return 100 if not b.enters_tapped else 90
            if any(any(e.effect == "draw" for e in t.effects()) and t.event != "self_enter" for t in b.triggered_abilities()):
                return 80
            if (b.mana_options or b.mana_count_type or b.reduce_type or b.land_aura
                    or b.extra_land_plays or b.all_basic_land_types
                    or any(e.effect == "search_land" for e in b.resolve_effects)
                    or any(e.effect == "search_land" for t in b.triggered_abilities() for e in t.effects())):
                return 70
            if b.draw_on_resolve or b.resolve_effects or b.draw_on_self_enter or b.triggers or b.token_multiplier != 1:
                return 60
            return 30 + min(d.fixed_cost().total, 20)
        deficit = self._color_needs(game) if any(a.chosen_color for a in actions) else (0,) * 5
        def order(action):
            # Prefer a land that will still be untapped after paying for
            # its Aura, and a chosen color that helps current hand spells.
            if action.target_id is not None:
                paid = {a.source_id for a in action.payment.activations}
                tapped = game.state.permanents[action.target_id].tapped or action.target_id in paid
                color_value = deficit[SYMBOLS.index(action.chosen_color)] if action.chosen_color else 0
                return -score(action), int(tapped), -color_value, action.instance_id, action.target_id, action.chosen_color or ""
            return -score(action), 0, 0, action.instance_id, "", ""
        best = min(actions, key=order)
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
        return tuple(i.item_id for i in sorted(pending, key=lambda i: priority.get(i.effect.effect, 2)))

    def choose_populate(self, game, candidates):
        # Prefer a copyable engine over a vanilla creature, then stable ID.
        def score(i):
            b = game.behavior(i)
            return (-b.token_multiplier, -len(b.triggered_abilities()), i)
        return min(candidates, key=score)


    def choose_graveyard_target(self, game, item, candidates):
        return min(candidates, key=lambda i: (
            -game.behavior(i).token_multiplier,
            -len(game.behavior(i).triggered_abilities()), i))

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
                for n, required in enumerate(d.fixed_cost().required[:5]):
                    demand[n] += required
        supply = [0] * 5
        for source in game.sources():
            for n in range(5):
                supply[n] += max(option[n] for option in source.options)
        return tuple(d / (1 + v) for d, v in zip(demand, supply))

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
                return (game.behavior(i).enters_tapped, -coverage, -len(outs),
                        game.state.definition(i).name, i)
            i = min(remaining, key=score)
            selected.append(i)
            remaining.remove(i)
            for n in range(5):
                if any(v[n] for v in options(i)):
                    need[n] /= 2
        return tuple(selected)
