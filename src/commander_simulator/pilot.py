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
            if b.draw_on_cast_type or b.draw_on_enter_type:
                return 80
            if b.mana_options or b.mana_count_type or b.reduce_type:
                return 70
            if b.draw_on_resolve or b.draw_on_self_enter:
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
