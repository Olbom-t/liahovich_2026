"""Geometry at fixed assignments. No resampling of assignments or profile decoding."""

from dataclasses import dataclass

import numpy as np
from scipy.stats import t

from ballot.distance import shares, tv


@dataclass(frozen=True)
class Group:
    size: int
    mean: np.ndarray
    q: float
    upper: float
    reason: str


@dataclass(frozen=True)
class Geometry:
    groups: tuple[Group, ...]
    scores: dict[str, float]
    margins: np.ndarray
    silhouettes: np.ndarray
    reason: str

    def details(self):
        def number(x):
            return float(x) if np.isfinite(x) else None

        return dict(
            sizes=[g.size for g in self.groups],
            means=[g.mean.tolist() for g in self.groups],
            margins=[number(v) for v in self.margins],
            widths=[dict(q=number(g.q), upper=number(g.upper), reason=g.reason) for g in self.groups],
        )


def q95(values):
    return float(np.quantile(values, 0.95)) if len(values) else np.nan


def describe(counts, labels, distances=None):
    p = shares(counts)
    n = len(p)
    d = tv(counts) if distances is None else distances
    y = np.asarray(labels)
    if (
        y.shape != (n,)
        or not np.issubdtype(y.dtype, np.integer)
        or y.min() != 0
        or len(np.unique(y)) != y.max() + 1
        or d.shape != (n, n)
    ):
        raise ValueError("Нужна одна метка на строку, номера групп подряд от нуля.")
    y = y.astype(int)
    sizes = np.bincount(y)
    k = len(sizes)
    critical = t.ppf(1 - 0.05 / k, 7)
    folds = np.random.default_rng(97831).permutation(n) % 8
    groups = []
    pooled = []
    coverage = {f"c{level}": 0.0 for level in (10, 15, 20)}
    for g, size in enumerate(sizes):
        ix = np.flatnonzero(y == g)
        a, b = np.triu_indices(size, 1)
        vals = d[ix[a], ix[b]]
        pooled.append(vals)
        q = q95(vals)
        reason = "В группе одна УИК"
        upper = np.nan
        if len(vals):
            fa, fb = folds[ix[a]], folds[ix[b]]
            cuts = [q95(vals[(fa != j) & (fb != j)]) for j in range(8)]
            reason = "После удаления части нет пар"
            if np.isfinite(cuts).all():
                reason = ""
                upper = min(1.0, q + critical * np.sqrt(7) * np.std(cuts))
                for level in (10, 15, 20):
                    if upper <= level / 100 + 1e-12:
                        coverage[f"c{level}"] += size / n
        groups.append(Group(int(size), p[ix].mean(axis=0), q, upper, reason))
    margins = np.full(n, np.nan)
    silhouettes = np.zeros(n)
    if k > 1:
        for i, g in enumerate(y):
            if sizes[g] == 1:
                continue
            sums = np.bincount(y, weights=d[i], minlength=k)
            within = sums[g] / (sizes[g] - 1)
            means = sums / sizes
            means[g] = np.inf
            other = means.min()
            margins[i] = other - within
            if max(within, other) > 0:
                silhouettes[i] = margins[i] / max(within, other)
    else:
        silhouettes[:] = np.nan
    defined = margins[np.isfinite(margins)]
    overall = q95(np.concatenate(pooled))
    scores = dict(
        q=overall,
        worst=max((g.q for g in groups if g.size > 1), default=np.nan),
        bigq=groups[np.argmax(sizes)].q,
        **coverage,
        sil=silhouettes.mean(),
        unjustified=1 - np.count_nonzero(margins > 0) / n if k > 1 else np.nan,
        margin=np.median(defined) if len(defined) else np.nan,
    )
    reason = "Нет другой группы для сравнения" if k == 1 else ("Нет пар внутри групп" if not len(defined) else "")
    return Geometry(tuple(groups), scores, margins, silhouettes, reason)
