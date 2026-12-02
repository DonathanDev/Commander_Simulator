"""Transparent first-pass greedy development policy."""
class DevelopmentPilot:
    name = "development-v1"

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
            if b.mana_options or b.mana_count_type or b.reduce_type:
                return 70
            if b.draw_on_resolve or b.resolve_effects or b.draw_on_self_enter or b.triggers or b.token_multiplier != 1:
                return 60
            return 30 + min(d.fixed_cost().total, 20)
        best = min(actions, key=lambda a: (-score(a), a.instance_id))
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
