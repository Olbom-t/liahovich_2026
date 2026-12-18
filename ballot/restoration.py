"""Coordinates_final. A fixed feature partition, with fold-specific estimators."""

import numpy as np
from scipy.spatial.distance import pdist

from ballot.coordinates import decode, encode, fit_local
from ballot.distance import aggregate, checked, shares
from ballot.ha import MODELS, clean
from ballot.stability import data_draw
from ballot.tree import route, tree

FIELDS = ("mae", "median", "q95", "c2", "c5", "c10", "c15", "pairMAE", "bias", "hit", "pairs", "drift")
NOISE_KEYS = {("X", "X3")} | {(mode, tag) for mode in ("FIX", "CV", "REFIT") for tag in ("G3", "M0")}


def folds(n):
    return np.random.default_rng(97831).permutation(n) % 8


def predict(x, blocks, labels=None):
    """No labels means CV. Supplied labels only condition the decoder check."""
    x = checked(x, training=True)
    total = aggregate(x, blocks)[0]
    p = shares(x)
    fold = folds(len(x))
    output = {key: np.full_like(p, np.nan) for key in ("M0", "G3")}
    missing = 0
    for part in range(8):
        tr, te = np.flatnonzero(fold != part), np.flatnonzero(fold == part)
        if labels is None:
            y, nodes = tree(total[tr])
            if not np.array_equal(route(total[tr], nodes), y):
                raise ValueError("Разметка дерева не воспроизведена.")
            z = route(total[te], nodes)
        else:
            y, z = labels[tr], labels[te]
        for group in np.unique(z):
            fit = tr[y == group]
            ix = te[z == group]
            if not len(fit):
                if labels is None:
                    raise ValueError("Неизвестный лист.")
                missing += len(ix)
                for a in output.values():
                    a[ix] = p[tr].mean(0)
                continue
            model = fit_local(x[fit], blocks)
            output["M0"][ix] = model["mu"]
            output["G3"][ix] = decode(encode(total[ix], model), model)
    for a in output.values():
        if np.any(a < 0) or not np.allclose(a.sum(1), 1, atol=1e-12, rtol=0):
            raise ValueError("Неполный прогноз.")
    return output, missing


def errors(p, estimate, fold, reference):
    diff = estimate - p
    e = np.abs(diff).sum(1) / 2
    count = 0
    bias = mae = 0.0
    for i in range(8):
        idx = fold == i
        delta = (pdist(estimate[idx], "cityblock") - pdist(p[idx], "cityblock")) / 2
        count += len(delta)
        bias += delta.sum()
        mae += abs(delta).sum()
    stats = dict(
        mae=e.mean(),
        median=np.median(e),
        q95=np.quantile(e, 0.95),
        **{f"c{level}": (e <= level / 100 + 1e-12).mean() for level in (2, 5, 10, 15)},
        hit=int((e <= 0.1 + 1e-12).sum()),
        pairs=count,
        bias=bias / count,
        pairMAE=mae / count,
        drift=None if reference is None else abs(estimate - reference).sum(1).mean() / 2,
        party=[dict(mae=abs(v).mean(), q95=np.quantile(abs(v), 0.95), bias=v.mean()) for v in diff.T],
    )
    return stats, e


def aggregate_trials(trials):
    keys = {(r["state"], r["tag"], r["model"], r["rep"]) for r in trials}
    if len(keys) != len(trials) or keys != {(s, t, m, j) for s, t in NOISE_KEYS for m in "HM" for j in range(1, 5)}:
        raise ValueError("Требуются полные парные повторы восстановления 4+4.")
    out = []
    for state, tag in sorted(NOISE_KEYS):
        for model in "HM":
            batch = [r for r in trials if (r["state"], r["tag"], r["model"]) == (state, tag, model)]
            nums = np.asarray([[r[k] for k in FIELDS] for r in batch], dtype=float)
            if not np.isfinite(nums).all():
                raise ValueError("Пропуск в серии восстановления.")
            hits = [r["c10"] for r in batch]
            out.append(
                dict(
                    state=state,
                    tag=tag,
                    model=model,
                    worst=min(hits),
                    passnum=int(sum(v >= 0.95 for v in hits)),
                    **dict(zip(FIELDS, nums.mean(0), strict=True)),
                )
            )
    return out


def evaluate(x, names, selected, seed_id, progress=None, *, noise=True, seed_base=1964000000):
    x = checked(x, training=True)
    blocks = selected["blocks"]
    y = np.asarray(selected["labels"])
    fold = folds(len(x))
    baseline = {}
    original = []
    trials = []
    individual = {}
    for index in range(9 if noise else 1):
        h, j = divmod(index - 1, 4)
        model = "HM"[h] if index else "O"
        seed = seed_base + 10000 * seed_id + 10 * h + j if index else 0
        raw = data_draw(x, names, MODELS[h], seed) if index else x
        p = shares(raw)
        states = {"CV": None, "FIX": y, "X": np.zeros(len(x), dtype=int)}
        if index:
            states["REFIT"] = tree(aggregate(raw, blocks)[0])[0]
        for state, labels in states.items():
            if progress:
                progress(f"Восстановление · {index + 1} из {9 if noise else 1} · {state}")
            pred, missing = predict(raw, blocks, labels)
            if state == "X":
                pred = {"X3": pred["G3"]}
            for tag, estimate in pred.items():
                key = ("FIX" if state == "REFIT" else state, tag)
                stats, e = errors(p, estimate, fold, baseline.get(key))
                row = dict(
                    state=state, tag=tag, model=model, rep=j + 1 if index else 0, seed=seed, missing=missing, **stats
                )
                if index:
                    trials.append(row)
                else:
                    baseline[key] = estimate
                    individual[f"{state}_{tag}"] = e.tolist()
                    original.append(row)
    return clean(
        dict(
            original=original,
            fold=fold.tolist(),
            individual=individual,
            trials=trials,
            summary=aggregate_trials(trials) if noise else [],
        )
    )
