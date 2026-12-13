"""Use generation's original passage text, header, rank label and token estimator.

Keep whole passages in rank order, skipping candidates that do not fit.
"""
from engine.generation.context import estimate_tokens, passage_text, ranked_text


def apply_budget(ranked: list[str], texts: dict[str, str], top_k: int, token_budget: int) -> tuple[list[str], int]:
    taken: list[str] = []
    used = 0
    for pid in ranked:
        if len(taken) >= top_k:
            break
        cost = estimate_tokens(ranked_text(len(taken) + 1, texts[pid]))
        if used + cost > token_budget:
            continue
        taken.append(pid)
        used += cost
    return taken, used
