"""Fixed-configuration contrasts and two-stage minimax ranking (a18d560b)."""

from itertools import combinations

import numpy as np
from scipy.stats import rankdata

from ballot.control import fits
from ballot.distance import rank, shares, tv
from ballot.metrics import describe
from ballot.stability import adjusted_rand
from ballot.widths import budgets, permitted

CRITERIA = {"q": 1, "c10": -1, "sil": -1, "unjustified": 1, "loss": 1, "stability": -1}


def mask_key(mask):
    return () if mask == "FULL" else tuple(map(int, mask.split(".")))


def encode(blocks):
    return ".".join(map(str, sorted(blocks)))


def fixed_fit(d, config):
    return next(fits(d, only=config))[1]


def rank_rows(rows, fields):
    if not rows:
        raise ValueError("Пустой набор кандидатов.")
    if len({r["mask"] for r in rows}) != len(rows):
        raise ValueError("Повтор маски.")
    values = np.array([[r[col] * direction for col, direction in fields.items()] for r in rows], dtype=float)
    if not np.isfinite(values).all():
        raise ValueError("Нет обязательного показателя ранжирования.")
    positions = rankdata(np.round(values, 12), method="min", axis=0).astype(int)
    vectors = [tuple(sorted(r, reverse=True)) for r in positions.tolist()]
    first = min(range(len(rows)), key=lambda i: (vectors[i], mask_key(rows[i]["mask"])))
    return [
        dict(row, rank_vector="/".join(map(str, v)), winner=(i == first))
        for i, (row, v) in enumerate(zip(rows, vectors, strict=True))
    ]


def select(rows):
    if not rows or len(set(r["mask"] for r in rows)) != len(rows) or not any(r["mask"] == "FULL" for r in rows):
        raise ValueError("Нужны уникальные кандидаты и FULL.")
    return compare_budgets(rows)


def compare_budgets(rows):
    curves = []
    for size in sorted({r["dim"] for r in rows}):
        curves.extend(rank_rows([r for r in rows if r["dim"] == size], CRITERIA))
    return curves, rank_rows([r for r in curves if r["winner"]], dict(CRITERIA, dim=1))


def effects(x, config, progress=None):
    """Delta is new minus baseline. C10 and silhouette have opposite harm signs."""
    p = shares(x)
    width = p.shape[1]
    d = tv(x)
    original, _ = fixed_fit(d, config)
    base = describe(x, original, d).scores
    cut = np.array([min(0.01, 0.1 * max(base["q"], 0.05)), 0.02, 0.02])
    result = []

    def measure(indices, merge=False):
        if progress:
            progress(f"Эффекты позиций · операция {len(result) + 1}")
        blocks = [1 << j for j in range(width) if j not in indices]
        if merge:
            blocks.append(sum(1 << j for j in indices))
        labels, _ = fixed_fit(tv(x, blocks), config)
        metrics = describe(x, labels, d).scores
        delta = np.array([metrics[name] - base[name] for name in ("q", "c10", "sil")])
        harm = delta * [1, -1, -1]
        entry = dict(
            s=encode(blocks),
            operation="merge_pair" if merge else "omit_pair" if len(indices) == 2 else "omit_one",
            indices=list(indices),
            delta_Q=delta[0],
            delta_C=delta[1],
            delta_sil=delta[2],
            ARI_base=adjusted_rand(original, labels),
            harm=harm.tolist(),
            weak=bool(np.all(np.abs(harm) <= cut + 1e-12)),
        )
        if len(indices) == 2 and not merge:
            a, b = (result[j] for j in indices)
            interaction = harm - (np.array(a["harm"]) + b["harm"])
            entry.update(
                interaction_delta_Q=interaction[0],
                interaction_delta_C=-interaction[1],
                interaction_delta_sil=-interaction[2],
                interchangeable=bool(a["weak"] and b["weak"] and np.any(harm > cut + 1e-12)),
                excess_harm=bool(((interaction > cut + 1e-12) & (harm > cut + 1e-12)).any()),
            )
        result.append(entry)

    for j in range(width):
        measure([j])
    q = min(4, width)
    for pair in combinations(sorted(np.argsort(p.mean(0), kind="stable")[:q].tolist()), 2):
        measure(pair)
        measure(pair, True)
    return result


def nominate(x, operations, *, technical=False):
    p = shares(x)
    width = p.shape[1]
    if not (permitted("president", width, technical=technical) or permitted("duma", width, technical=technical)):
        raise ValueError("Нет проверенного бюджета.")
    singles = sorted((r for r in operations if r["operation"] == "omit_one"), key=lambda r: r["indices"][0])
    if [r["indices"] for r in singles] != [[i] for i in range(width)]:
        raise ValueError("Нет полного набора одиночных эффектов.")
    pos = rankdata(-np.round([r["harm"] for r in singles], 12), method="min", axis=0)
    order = sorted(range(width), key=lambda j: (sorted(pos[j], reverse=True), j))
    sources = {
        "mass": np.argsort(-p.mean(0), kind="stable"),
        "variance": np.argsort(-p.var(0), kind="stable"),
        "utility": order,
    }
    pairs = sorted(
        [r for r in operations if r["operation"] == "omit_pair" and r["interaction_delta_Q"] > 0],
        key=lambda r: (-r["interaction_delta_Q"], r["s"]),
    )
    bank = {}

    def add(blocks, source):
        rank(blocks, width)
        bank.setdefault(encode(blocks), []).append(source)

    for size in budgets(width):
        for method, ranking in sources.items():
            add([1 << int(j) for j in ranking[:size]], method)
        keep = [1 << j for j in order[:size]]
        add(keep + [((1 << width) - 1) ^ sum(keep)], "utility_aggregate")
        if size >= 2:
            for pair in pairs:
                if set(pair["indices"]).isdisjoint(order[:size]):
                    first = next(j for j in order if j in pair["indices"])
                    add(keep[:-1] + [1 << first], "joint_utility")
                    break
    return bank


def practical(native, replays):
    """Only original metrics and rep 0–3 enter the choice. Never use holdout metrics."""
    import math

    masks = {r["mask"] for r in native}
    pairs = {}
    for row in replays:
        if row["rep"] >= 4:
            continue
        key = (row["mask"], row["model"], row["rep"])
        if key in pairs or not np.isfinite(row["ari"]):
            raise ValueError("Повтор измерения или отсутствует ARI.")
        pairs[key] = row["ari"]
    if set(pairs) != {(m, h, j) for m in masks for h in ("hyper", "multi") for j in range(4)}:
        raise ValueError("Нужны все первые 4+4 повтора для каждого состава.")
    measured = []
    for row in native:
        h, m = (math.fsum(pairs[row["mask"], model, j] for j in range(4)) / 4 for model in ("hyper", "multi"))
        measured.append(dict(row, H=h, M=m, stability=min(h, m)))
    return select(measured)
