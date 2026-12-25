"""HA4: choose a block partition and freeze the selected tree separately."""

import numpy as np

from ballot.distance import aggregate, checked, tv
from ballot.metrics import describe
from ballot.selection import compare_budgets
from ballot.stability import adjusted_rand, data_draw
from ballot.tree import tree
from ballot.tree_bank import blocks_for, build
from ballot.widths import require


def contraction(x, blocks):
    merged = [b for b in blocks if b.bit_count() > 1]
    if not merged:
        return 0.0
    totals, n = aggregate(x, merged)
    before = x[:, [j for j in range(x.shape[1]) if sum(merged) & (1 << j)]]
    maximum = 0.0
    for i in range(1, len(x)):

        def gap(a, i=i):
            return np.abs(a[i] * n[:i, None] - a[:i] * n[i]).sum(1)

        maximum = max(maximum, float(np.max((gap(before) - gap(totals)) / (2 * n[i] * n[:i]))))
    return maximum


def select_tree(counts, names, bank, seed, progress=None, *, technical=False):
    x = checked(counts, training=True, technical=technical)
    width = x.shape[1]
    require("duma", width, technical=technical)
    if "FULL" not in bank:
        raise ValueError("Нужен полный профиль всех партий.")
    distances = tv(x)
    trials = [
        [data_draw(x, names, model, seed + 10 * h + j, technical=technical) for j in range(4)]
        for h, model in enumerate(("hyper", "multi"))
    ]
    rows = []
    full = None
    for i, (mask, tags) in enumerate(bank.items()):
        if progress:
            progress(f"Дерево · состав {i + 1} из {len(bank)}")
        blocks = blocks_for(mask, width)
        if sum(blocks) != (1 << width) - 1:
            raise ValueError("Блоки дерева должны покрывать весь бюллетень.")
        labels, nodes = tree(aggregate(x, blocks)[0])
        k = int(labels.max() + 1)
        rec = dict(mask=mask, dim=len(blocks) - 1, k=k, sources=tags)
        if mask == "FULL" or 2 <= k <= 80:
            stats = describe(x, labels, distances)
            if mask == "FULL":
                scores = {name: float(v) if np.isfinite(v) else None for name, v in stats.scores.items()}
                full = dict(nodes=nodes, labels=labels.tolist(), scores=scores, **stats.details())
        if 2 <= k <= 80:
            hm = []
            for draws in trials:
                ari = []
                for draw in draws:
                    other, _ = tree(aggregate(draw, blocks)[0])
                    ari.append(adjusted_rand(labels, other) if other.max() else 0.0)
                hm.append(float(np.mean(ari)))
            rec.update(**stats.scores, loss=contraction(x, blocks), trainH=hm[0], trainM=hm[1], stability=min(hm))
        rows.append(rec)
    eligible = [r for r in rows if 2 <= r["k"] <= 80]
    if eligible:
        curves, choices = compare_budgets(eligible)
        chosen = next(r for r in choices if r["winner"])
        reason = "rank"
    else:
        chosen = next(r for r in rows if r["mask"] == "FULL")
        reason = "empty"
        choices, curves = [], []
    blocks = blocks_for(chosen["mask"], width)
    labels, nodes = tree(aggregate(x, blocks)[0])
    geom = describe(x, labels, distances)
    if "q" not in chosen:
        chosen.update({name: float(v) if np.isfinite(v) else None for name, v in geom.scores.items()})
    return dict(
        mask=chosen["mask"],
        blocks=blocks,
        chosen=chosen,
        reason=reason,
        labels=labels.tolist(),
        nodes=nodes,
        **geom.details(),
        full=full,
        bank=rows,
        curves=curves,
        decision=choices,
        seed=seed,
    )


def fit_tree(counts, names, seed, progress=None, *, technical=False):
    source = build(counts, names, progress, technical=technical)
    result = select_tree(counts, names, source["bank"], seed, progress, technical=technical)
    result["source"] = source
    return result
