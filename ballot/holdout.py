"""Descriptive paired validation for a fixed nomination bank. No change to production."""

from math import sqrt

import numpy as np
from scipy.stats import t

from ballot.selection import CRITERIA, select

METRICS = ("q", "c10", "sil", "unjustified", "loss", "ari", "J", "weak")
MODELS = ("hyper", "multi")
REPS = range(4, 16)


def paired(candidates, decision, replays):
    original = {r["mask"]: r for r in candidates}
    selected = [r for r in decision if r["winner"]]
    if len(selected) != 1:
        raise ValueError("Нет однозначной первичной рекомендации.")
    primary = selected[0]["mask"]
    data = {}
    configs = {}
    for row in replays:
        if row["rep"] < 4:
            continue
        model, rep, mask = row["model"], row["rep"], row["mask"]
        key = (model, rep, mask)
        if key in data or mask not in original or not all(np.isfinite(row[m]) for m in METRICS):
            raise ValueError("Повтор, неизвестная маска или пропуск в проверочной части.")
        cfg = (row["alg"], row["k"], row.get("seed"))
        if (
            configs.setdefault((model, rep), cfg) != cfg
            or row["dim"] != original[mask]["dim"]
            or row["methods"] != original[mask]["methods"]
        ):
            raise ValueError("Нарушена общая настройка или изменён банк.")
        data[key] = row
    missing = {(h, j, m) for h in MODELS for j in REPS for m in original} - data.keys()
    if missing:
        raise ValueError(f"Нет парного измерения {min(missing)}.")
    if len(data) != 24 * len(original):
        raise ValueError("Лишний повтор в проверочной части.")

    def values(mask, h, field, indices=REPS):
        return np.array([data[h, j, mask][field] for j in indices])

    def replay_choice(indices):
        points = []
        for mask, native in original.items():
            pooled = {
                field: float(np.mean([values(mask, h, field, indices) for h in MODELS]))
                for field in CRITERIA
                if field != "stability"
            }
            stable = min(float(np.mean(values(mask, h, "ari", indices))) for h in MODELS)
            points.append(dict(mask=mask, dim=native["dim"], stability=stable, **pooled))
        curves, choices = select(points)
        return {r["mask"] for r in curves if r["winner"]}, next(r["mask"] for r in choices if r["winner"])

    budgets, overall = replay_choice(REPS)
    trials = [replay_choice([j]) for j in REPS]
    summary = []
    comparisons = []
    for r in decision:
        mask = r["mask"]
        item = dict(
            mask=mask,
            holdout_count=sum(mask in b for b, _ in trials),
            holdout_winner=mask in budgets,
            practical_default=primary == mask,
            default_count=sum(best == mask for _, best in trials) if mask == primary else None,
            holdout_default=overall == mask,
        )
        for h in MODELS:
            for field in METRICS:
                item[f"validation_{h}_{field}"] = float(values(mask, h, field).mean())
        summary.append(item)
        if mask == "FULL":
            continue
        targets = {"full": "FULL"}
        for method in ("mass", "variance"):
            refs = [p["mask"] for p in candidates if p["dim"] == r["dim"] and method in p["methods"].split("|")]
            if len(refs) != 1:
                raise ValueError("Не хватает однозначной базы сравнения.")
            targets[method] = refs[0]
        for tag, other in targets.items():
            for model in MODELS:
                for metric in METRICS:
                    diff = values(mask, model, metric) - values(other, model, metric)
                    delta = float(diff.mean())
                    half = float(t.ppf(0.975, 11) * np.std(diff, ddof=1) / sqrt(12))
                    comparisons.append(
                        dict(
                            dim=r["dim"],
                            mask=mask,
                            against=tag,
                            other=other,
                            model=model,
                            metric=metric,
                            delta=delta,
                            lower=delta - half,
                            upper=delta + half,
                        )
                    )
    return dict(
        by_dimension=summary,
        comparisons=comparisons,
        settings=[dict(model=h, rep=j, alg=cfg[0], k=cfg[1], seed=cfg[2]) for (h, j), cfg in sorted(configs.items())],
    )
