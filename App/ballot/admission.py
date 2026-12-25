"""Internal CM1.2-D for four positions. No external certification or change of production."""

from itertools import product

import numpy as np
from scipy.stats import t

from ballot.control import evaluate
from ballot.distance import canonical, rank, remap, tv
from ballot.protection import epsilon, margins
from ballot.selection import encode, fixed_fit, mask_key
from ballot.stability import adjusted_rand, draw, overlap


def family():
    # Dimension 1 or 2 permits at most three blocks. Code 0 is an omitted position.
    options = set()
    for codes in product(range(4), repeat=4):
        blocks = tuple(sorted(sum(1 << j for j, c in enumerate(codes) if c == value) for value in set(codes) - {0}))
        if blocks and rank(blocks, 4) in (1, 2):
            options.add(blocks)
    return options


def witness(d, w, y, core):
    for i in np.flatnonzero(core):
        bad = core[:i] & (y[:i] != y[i]) & (d[i, :i] > 0.1 + 1e-12) & (w[i, :i] <= 0.02 + 1e-12)
        if bad.any():
            return int(i), int(bad.argmax())
    return None


def screened(c, order, d, y, core, extra):
    if c.shape[1] != 4:
        raise ValueError("Нужны четыре позиции.")
    ix = np.random.default_rng(481020).permutation(len(c))[:128]
    panel = d[np.ix_(ix, ix)]
    candidates = set(extra)
    bank = family()
    for blocks in bank:
        if witness(panel, tv(c[ix], blocks), y[ix], core[ix]) is None:
            candidates.add(encode(remap(blocks, order)))
    return sorted(candidates), max(4, len(bank))


def individual(d, w, base, labels, baseline):
    a, b = margins(d, labels), margins(w, labels)
    strong = 0.02 + 1e-12
    lost = (
        ((baseline > strong) & ((a <= 1e-12) | (b <= 1e-12)))
        | ((a > strong) & (b <= 1e-12))
        | ((b > strong) & (a <= 1e-12))
    )
    restored = []
    groups = [np.flatnonzero(labels == g) for g in range(labels.max() + 1)]
    for i in np.flatnonzero(lost & (a > -0.02 + 1e-12) & (b > -0.02 + 1e-12)):
        others = np.arange(len(labels)) != i
        peers = others & (labels == labels[i])
        former = others & (base == base[i])
        if peers.sum() < 2 or not former.any():
            continue
        if np.quantile(d[i, peers], 0.9) > np.quantile(d[i, former], 0.9) - 0.01 + 1e-12:
            continue
        gaps = []
        for matrix in (d, w):
            nearest = min(np.median(matrix[i, g]) for h, g in enumerate(groups) if h != labels[i])
            gaps.append(nearest - np.median(matrix[i, peers]))
        if min(gaps) > strong:
            restored.append(int(i))
    return int(lost.sum()), restored


def jackknife(d, y):
    fold = np.random.default_rng(97831).permutation(len(y)) % 8
    groups = [np.flatnonzero(y == g) for g in range(y.max() + 1)]
    out = []
    for j in range(8):
        pairs = []
        for ix in groups:
            keep = ix[fold[ix] != j]
            a, b = np.triu_indices(len(keep), 1)
            pairs.append(d[keep[a], keep[b]])
        vals = np.concatenate(pairs)
        out.append(np.quantile(vals, 0.95) if len(vals) else np.nan)
    return np.array(out)


def shape_checks(metrics, base, upper):
    return {
        "cover_NI": metrics["c10"] >= base["c10"] - 0.02 - 1e-12,
        "silhouette": metrics["sil"] >= base["sil"] - 0.02 - 1e-12,
        "Q_bound": upper <= epsilon(base["q"]) + 1e-12,
        "largest": metrics["bigq"] <= base["bigq"] + epsilon(base["bigq"]) + 1e-12,
        "worst": metrics["worst"] <= base["worst"] + epsilon(base["worst"]) + 1e-12,
    }


def sequential(delta, multiplicity):
    reps = delta.shape[1]
    if delta.shape != (2, reps, 2) or reps not in (12, 32, 96) or multiplicity < 4:
        raise ValueError("Неполный этап CM.")
    alpha = 0.025 / (3 * multiplicity)
    mean = delta.mean(axis=1)
    se = delta.std(axis=1, ddof=1) / np.sqrt(reps)
    lower = mean - t.ppf(1 - alpha, reps - 1) * se
    upper = mean + t.ppf(1 - alpha / 4, reps - 1) * se
    if lower.min() > -0.02 + 1e-12:
        return "NI", lower
    if upper.min() < -0.02 - 1e-12:
        return "harm", lower
    return "uncertain", lower


def observed(y, z):
    # CM uses uncorrected peer agreement, separately from the outer J* series.
    return adjusted_rand(y, z), float(overlap(y, z)[0].mean())


def confirm(c, base, configs, multiplicity, progress=None):
    if c is None and not configs:
        return {}
    if np.shape(c)[1:] != (4,):
        raise ValueError("CM1.2-D применим только к четырём кандидатам.")
    active = dict(configs)
    history = {mask: [[], []] for mask in configs}
    results = {}
    previous = 0
    for limit in (12, 32, 96):
        if not active:
            break
        for h, model in enumerate(("hyper", "multi")):
            for j in range(previous, limit):
                if progress:
                    progress(f"CM · {model} · {j + 1} из {limit}")
                x = draw(c, model, 6321800 + h * 100000 + j)
                reference = observed(base[1], fixed_fit(tv(x), base[0])[0])
                for mask, (config, labels) in active.items():
                    current = observed(labels, fixed_fit(tv(x, mask), config)[0])
                    history[mask][h].append((*current, *reference))
        for mask in list(active):
            a = np.asarray(history[mask])
            status, lower = sequential(a[:, :, :2] - a[:, :, 2:], multiplicity)
            h, m = a[:, :, 0].mean(1)
            results[mask] = dict(
                test=status,
                R=limit,
                H=float(h),
                M_ARI=float(m),
                lower=float(lower.min()),
                accepted=bool(status == "NI" and h >= 0.5 and m > 0),
            )
            if status != "uncertain":
                del active[mask]
        previous = limit
    return results


def pick(rows, order):
    accepted = [m for m, r in rows.items() if r["accepted"]]
    if not accepted:
        return "FULL"
    return min(accepted, key=lambda m: (rows[m]["dim"], rows[m]["q"], remap(mask_key(m), order, inverse=True)))


def internal(counts, names, control, bank, progress=None):
    c, order = canonical(counts, names)
    if c.shape[1] != 4 or control.technical or order != control.position_order or len(c) != len(control.labels):
        raise ValueError("Нет совместимого полного контроля.")
    d = tv(c)
    y = control.labels
    baseline = margins(d, y)
    core = baseline > 0.02 + 1e-12
    masks, mult = screened(c, order, d, y, core, bank)
    base = control.chosen
    cuts = jackknife(d, y)
    pending = {}
    rows = {}
    for mask in masks:
        if progress:
            progress(f"Внутренний допуск · {mask}")
        blocks = remap(mask_key(mask), order, inverse=True)
        w = tv(c, blocks)
        pair = witness(d, w, y, core)
        row = dict(dim=rank(blocks, 4), accepted=False, test="shape")
        rows[mask] = row
        if pair:
            row.update(failures="protected_pair", witness=pair)
            continue
        reduced = evaluate(counts, c, order, blocks, progress)
        rr = reduced.chosen
        upper = (
            rr["q"] - base["q"] + t.ppf(1 - 0.05 / mult, 7) * np.sqrt(7) * np.std(jackknife(d, reduced.labels) - cuts)
        )
        checks = shape_checks(rr, base, upper)
        bad, repaired = individual(d, w, y, reduced.labels, baseline)
        checks["individual"] = bad == len(repaired)
        row.update(
            panel_H=rr["H"],
            panel_M=rr["M"],
            alg=rr["alg"],
            k=rr["k"],
            q=rr["q"],
            c10=rr["c10"],
            sil=rr["sil"],
            worst=rr["worst"],
            bigq=rr["bigq"],
            qpath=bool(base["q"] - rr["q"] >= 0.01 - 1e-12 and upper < 0),
            cpath=bool(rr["c10"] - base["c10"] >= 0.05 - 1e-12 and rr["q"] - base["q"] <= 0.01 + 1e-12),
            upper=float(upper) if np.isfinite(upper) else None,
            old_bad=bad,
            rescued=len(repaired),
            failures=",".join(k for k, v in checks.items() if not v),
        )
        if all(checks.values()):
            pending[blocks] = ((rr["alg"], rr["k"]), reduced.labels)
    for blocks, verdict in confirm(c, ((base["alg"], base["k"]), y), pending, mult, progress).items():
        rows[encode(remap(blocks, order))].update(verdict)
    chosen = pick(rows, order)
    return dict(nomination=chosen, rows=rows, requires_external=chosen != "FULL", applied="FULL")
