"""12.0-D, FULL and projected settings. All fits use vote counts supplied by the caller."""

from dataclasses import dataclass, replace

import numpy as np
from scipy.cluster.hierarchy import linkage
from scipy.spatial.distance import squareform

from ballot.distance import canonical, tv
from ballot.metrics import Geometry, describe
from ballot.stability import adjusted_rand, draw
from ballot.widths import require

GRID = (2, 3, 4, 5, 6, 8, 12, 20, 32, 50, 80)


@dataclass(frozen=True)
class Control:
    chosen: dict
    reason: str
    grid: tuple[dict, ...]
    labels: np.ndarray
    centers: np.ndarray
    position_order: tuple[int, ...]
    geometry: Geometry
    technical: bool = False


def choose(rows):
    if not rows:
        raise ValueError("Нет рассчитанных настроек.")

    def simplest(options):
        return min(options, key=lambda r: (r["k"], -r["H"], -r["M"], -r["sil"], r["alg"]))

    supported = [r for r in rows if r["H"] >= 0.5 and r["M"] > 0 and r["sil"] > 0]
    separated = [
        r for r in supported if r["sil"] >= 0.5 and min(r["H"], r["M"]) >= 0.8 and r["c20"] >= 0.9 and r["bigq"] <= 0.2
    ]
    if separated:
        floor = max(r["sil"] for r in separated) - 0.02
        return simplest(r for r in separated if r["sil"] >= floor), "separated"
    pool = supported or rows
    prefix = "" if supported else "unsupported_"
    for level in ("c10", "c15", "c20"):
        passed = [r for r in pool if r[level] >= 0.9 - 1e-12]
        if passed:
            return simplest(passed), prefix + level.upper()
    floor = max(r["c20"] for r in pool) - 0.02 - 1e-12
    near = [r for r in pool if r["c20"] >= floor]
    q = min(r["q"] for r in near)
    ceiling = q + min(0.01, 0.1 * max(q, 0.05))
    return simplest(r for r in near if r["q"] <= ceiling), prefix + "compromise"


def panel(n):
    return np.sort(np.random.default_rng(104971).permutation(n)[:384])


def resample(x, model, rep):
    return draw(x, ("hyper", "multi")[model], 6120300 + 100000 * model + rep)


def assign(d, medoids):
    y = d[:, medoids].argmin(axis=1)
    y[medoids] = np.arange(len(medoids))
    return y


def costs(d, members):
    # Sequential accumulation preserves the source's tie resolution.
    sums = np.empty(len(members))
    for start in range(0, len(members), 128):
        chunk = members[start : start + 128]
        sums[start : start + len(chunk)] = np.cumsum(d[np.ix_(chunk, members)], axis=1)[:, -1]
    return sums


def refine(d, initial):
    centers = np.array(initial)
    while True:
        y = assign(d, centers)
        changed = False
        for g, old in enumerate(centers):
            ix = np.flatnonzero(y == g)
            totals = costs(d, ix)
            j = totals.argmin()
            if totals[j] + 1e-12 < totals[ix.searchsorted(old)]:
                centers[g] = ix[j]
                changed = True
        if not changed:
            return y, centers


def fits(d, only=None):
    n = len(d)
    ks = [k for k in GRID if k < n and (only is None or k == only[1])]
    if not ks or (only and only[0] not in ("medoids", "hierarchy")):
        raise ValueError("Недопустимая настройка.")
    if not only or only[0] == "medoids":
        start = [costs(d, np.arange(n)).argmin()]
        distance = d[start[0]].copy()
        for k in ks:
            while len(start) < k:
                distance[start[-1]] = -1
                start.append(distance.argmax())
                np.minimum(distance, d[start[-1]], out=distance)
            yield ("medoids", k), refine(d, start)
        if only:
            return
    # Merge in linkage order, including equal heights. The first source row orders the branches.
    tree = linkage(squareform(d, checks=False), method="average")
    active = {i: [i] for i in range(n)}
    hierarchy = {}
    for step, (a, b, _, _) in enumerate(tree):
        active[n + step] = active.pop(int(a)) + active.pop(int(b))
        if len(active) in ks:
            centers = []
            for group in sorted(active.values(), key=min):
                ix = np.sort(group)
                centers.append(ix[costs(d, ix).argmin()])
            centers = np.asarray(centers)
            hierarchy[len(active)] = (assign(d, centers), centers)
    for k in ks:
        yield ("hierarchy", k), hierarchy[k]


def full_control(counts, names, *, progress=None, technical=False):
    x, order = canonical(counts, names)
    require("president", x.shape[1], technical=technical)
    result = evaluate(counts, x, order, None, progress)
    return replace(result, technical=True) if technical else result


def evaluate(counts, x, order, blocks, progress=None):
    """Fit on canonical blocks, score on the complete original ballot."""
    sample = x[panel(len(x))]
    d = tv(sample, blocks)
    base = dict(fits(d))
    scores = {key: {} for key in base}
    for model, field in enumerate(("H", "M")):
        values = {key: [] for key in base}
        for rep in range(3):
            if progress:
                progress(f"Панель · {field} · {rep + 1} из 3")
            for key, (labels, _) in fits(tv(resample(sample, model, rep), blocks)):
                values[key].append(adjusted_rand(base[key][0], labels))
        for key in base:
            scores[key][field] = float(np.mean(values[key]))
    if len(x) > len(sample):
        if progress:
            progress("Все УИК · построение разбиений")
        d = tv(x, blocks)
        base = dict(fits(d))
    if blocks is not None:
        d = tv(x)
    rows = []
    for key, (labels, _) in base.items():
        if progress:
            progress(f"Все УИК · настройка {len(rows) + 1} из {len(base)}")
        stats = describe(counts, labels, d)
        rows.append(dict(alg=key[0], k=key[1], **stats.scores, **scores[key]))
    best, reason = choose(rows)
    labels, centers = base[best["alg"], best["k"]]
    return Control(best, reason, tuple(rows), labels, centers, order, describe(counts, labels, d))
