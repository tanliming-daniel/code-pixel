"""Small-case baselines. Only candidates explicitly listed are feasible."""
from code_pixel.schemas import Decision, count

STRATEGIES = ("fixed", "greedy", "global")


def plan(shots, assets, strategy, budget):
    """Minimize estimated cost. The first option encodes the fixed rule."""
    count(budget, "budget")
    if strategy not in STRATEGIES:
        raise ValueError(f"Unknown strategy: {strategy}")
    frontier = {frozenset(): (0, ())}
    for shot in shots:
        next_states = {}
        for built, (spent, history) in frontier.items():
            for option in shot.options[:1] if strategy == "fixed" else shot.options:
                new = tuple(a for a in option.builds if a not in built)
                choice = Decision(shot.id, option, new, sum(assets[a]["setup"] for a in new))
                cost = spent + choice.cost
                updated = built.union(new)
                if updated not in next_states or cost < next_states[updated][0]:
                    next_states[updated] = (cost, history + (choice,))
        if strategy == "greedy":
            best = min(next_states, key=lambda k: next_states[k][0])
            next_states = {best: next_states[best]}
        frontier = next_states
    total, decisions = min(frontier.values(), key=lambda x: x[0])
    if total > budget:
        raise ValueError(f"{strategy} estimated cost {total} exceeds budget {budget}")
    return decisions
