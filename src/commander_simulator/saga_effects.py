"""Authored chapter effects in the four-player inert-opponent scope.

Opponent-facing effects intentionally do not synthesize resources or targets.
Battle at the Helvault's optional targets are fixed to zero by the solo policy;
linked exile/return remains outside this engine's supported interaction scope.
"""
from .characteristics import battlefield_types


def _default_distinct_token_choices(game, candidates):
    """Copy one nonlegendary token per name; retain deterministic ordering.

    Avoid gratuitous legend-rule sacrifices. A pilot may override this
    conservative choice when copying a legend would create useful triggers.
    """
    selected = {}
    for i in candidates:
        definition = game.state.definition(i)
        if "Legendary" not in definition.supertypes:
            selected.setdefault(definition.name, i)
    return tuple(selected.values())


def resolve_saga_effect(game, effect, source, item):
    """Resolve new non-target chapter effects; return whether handled.

    Targeted graveyard returns and no-legal-target placement are handled by
    the engine rather than this resolver. Shared token, land-search and
    battlefield-entry primitives remain under the engine's rules boundary.
    """
    s = game.state
    if effect.effect == "copy_distinct_tokens":
        # Chapter III's choice is not a target and uses *effective* current
        # artifact/creature types, even if those are not part of a copy's
        # copiable values. Snapshot before creating any copies.
        candidates = tuple(i for i, types in battlefield_types(game).items()
                           if s.cards[i].is_token and {"Artifact", "Creature"} & set(types))
        choose = getattr(game._pilot, "choose_distinct_tokens", None)
        selected = tuple(choose(game, source, candidates)) if choose else _default_distinct_token_choices(game, candidates)
        if (any(i not in candidates for i in selected)
                or len({s.definition(i).name for i in selected}) != len(selected)):
            raise ValueError("Distinct token copying requires eligible tokens with different names")
        game.emit("copy_distinct_tokens", source_id=source, item_id=item.item_id,
                  candidate_ids=list(candidates), selected_ids=list(selected))
        if selected:
            game.create_distinct_copies(selected, source)
        return True
    if effect.effect == "team_deathtouch":
        # A resolving duration effect that grants an ability applies only to
        # the set of objects currently affected, not creatures entering later.
        affected = tuple(i for i, types in battlefield_types(game).items() if "Creature" in types)
        for i in affected:
            p = s.permanents[i]
            p.temporary_keywords = tuple(dict.fromkeys((*p.temporary_keywords, "deathtouch")))
        game.emit("temporary_keywords", instance_ids=list(affected), keywords=["deathtouch"])
        return True
    if effect.effect in ("opponent_sacrifice_creature_planeswalker", "opponent_discard"):
        # These are untargeted mandatory chapter abilities. The three inert
        # opponents have neither tracked hands nor permanents; the abilities
        # resolve but cannot change represented state.
        game.emit("opponent_scope_noop", source_id=source, item_id=item.item_id,
                  effect=effect.effect, reason="inert_opponents_no_tracked_resources")
        return True
    if effect.effect == "helvault_exile":
        # Zero targets is legal; this policy is established at stack placement
        # and never changed at resolution. No own-card blink choice is offered
        # until a linked duration-exile subsystem is implemented.
        game.emit("helvault_exile_skipped", source_id=source, item_id=item.item_id,
                  selected_ids=[], reason="zero_target_goldfish_policy")
        return True
    return False
