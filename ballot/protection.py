"""Local degradation (P1), assignment reliability and descriptive HA comparisons."""

import numpy as np


def margins(d, y):
    sizes = np.bincount(y)
    result = np.full(len(y), -np.inf)
    for i, g in enumerate(y):
        if sizes[g] < 2:
            continue
        sums = np.bincount(y, weights=d[i], minlength=len(sizes))
        means = np.divide(sums, sizes, out=np.full(len(sizes), np.inf), where=sizes > 0)
        means[g] = np.inf
        if np.isfinite(means.min()):
            result[i] = means.min() - sums[g] / (sizes[g] - 1)
    return result


def local(d, y):
    if len(np.unique(y)) < 2:
        raise ValueError("Нет межгруппового сравнения.")
    gaps = margins(d, y)
    out = np.zeros((len(y), 3))
    for i, g in enumerate(y):
        other = np.arange(len(y)) != i
        nearest = d[i, other].min()
        own = d[i, other & (y == g)]
        if len(own):
            out[i, :2] = np.quantile(own, 0.9) - nearest, max(0.0, -gaps[i])
        else:
            out[i, 2] = max(0.0, 0.1 - nearest)
    return out


def damage(delta, y, z, isolated):
    if not np.isfinite(delta).all():
        raise ValueError("Недостаточно данных для P1.")
    harmed = (delta > np.array([0.01, 0.02, 0.02]) + 1e-12).any(axis=1)
    severe = (delta > 0.05 + 1e-12).any(axis=1)
    concentration = max(float((np.bincount(v[harmed], minlength=v.max() + 1) / np.bincount(v)).max()) for v in (y, z))
    isolates = int(np.sum(harmed & isolated))
    return dict(
        harm=int(harmed.sum()),
        hard=int(severe.sum()),
        peak=float(delta.max()),
        concentration=concentration,
        isolates=isolates,
        P1=bool(not severe.any() and harmed.mean() <= 0.05 and concentration <= 0.10 and not isolates),
    )


def changes(d, y, z):
    return damage(local(d, z) - local(d, y), y, z, (d <= 0.10 + 1e-12).sum(axis=1) == 1)


def reliable(covered, margin, jh, jm):
    return covered & (margin > 0) & (jh >= 0.5) & (jm >= 0.5)


def epsilon(q):
    return min(0.01, 0.1 * max(q, 0.05))


def shape(a, b):
    if a["k"] < 2 or b["k"] < 2:
        return False
    return (
        all(a[k] - b[k] <= epsilon(b[k]) + 1e-12 for k in ("q", "worst", "bigq"))
        and all(b[k] - a[k] <= 0.02 + 1e-12 for k in ("sil", "c10"))
        and a["unjustified"] - b["unjustified"] <= 0.02 + 1e-12
    )


def gains(a, b):
    result = {k for k in ("q", "worst") if b[k] - a[k] >= 0.01 - 1e-12}
    if a["c10"] - b["c10"] >= 0.05 - 1e-12:
        result.add("c10")
    return result


def ha(a, b, trials):
    """Match evaluate_all.compare. The validity flag is reported separately from success."""
    if a["id"] != b["id"] or (a["v"], b["v"]) not in ((2, 1), (4, 3), (5, 3)):
        raise ValueError("Разные базы сравнения.")
    pair = [r for r in trials if r["id"] == a["id"] and r["v"] in (a["v"], b["v"])]
    keys = {(r["v"], r["model"], r["rep"]) for r in pair}
    if len(pair) != 16 or keys != {(v, m, j) for v in (a["v"], b["v"]) for m in "HM" for j in range(4)}:
        raise ValueError("Для HA нужны парные повторы 4+4.")

    for m in "HM":
        for j in range(4):
            if len({r.get("seed") for r in pair if r["model"] == m and r["rep"] == j}) != 1:
                raise ValueError("Нарушена парность возмущений HA.")

    def available(values):
        # The reference groupby.mean skips undefined silhouettes of one-leaf repeats.
        values = np.asarray(values, dtype=float)
        return np.nanmean(values) if not np.isnan(values).all() else np.nan

    def mean(v, m):
        return {
            k: available([r[k] for r in pair if r["v"] == v and r["model"] == m])
            for k in ("q", "worst", "bigq", "c10", "sil", "unjustified", "k")
        }

    valid = all(2 <= r["k"] <= 80 for r in pair)
    short = all(r["dim"] < a["r0"] for r in pair if r["v"] == a["v"])
    if a["k"] < 2 or b["k"] < 2:
        return dict(
            verdict="Нет разделения" if a["k"] < 2 else "Нет двух групп у базы",
            valid=valid,
            success=False,
            threshold=bool(a["k"] >= 2 and a["ariH"] >= 0.8 and a["ariM"] >= 0.65),
            NI=None,
            shape=None,
            shape_hm=None,
            short8=short,
        )
    repeat = gains(a, b)
    more = True
    for m in "HM":
        x, y = mean(a["v"], m), mean(b["v"], m)
        more = more and shape(x, y)
        repeat &= gains(x, y)
    stable = all(a[k] >= b[k] - 0.02 - 1e-12 for k in ("ariH", "ariM", "JH", "JM"))
    absolute = a["ariH"] >= 0.8 and a["ariM"] >= 0.65
    partial = shape(a, b) and stable and a["P1"] == 1 and more and short
    success = bool(partial and a["r"] < a["r0"] and repeat and absolute)
    if a["r"] >= a["r0"]:
        verdict = "Полный состав"
    elif success:
        verdict = "Комплексное улучшение"
    elif partial:
        verdict = "Частичное преимущество"
    elif (
        any(a[k] < b[k] - 1e-12 for k in ("q", "worst", "unjustified"))
        or any(a[k] > b[k] + 1e-12 for k in ("c10", "sil"))
        or all(a[k] > b[k] + 1e-12 for k in ("ariH", "ariM"))
    ):
        verdict = "Компромисс"
    else:
        verdict = "Ухудшение"
    return dict(
        verdict=verdict,
        valid=valid,
        success=success,
        threshold=absolute,
        NI=stable,
        shape=shape(a, b),
        shape_hm=more,
        short8=short,
    )
