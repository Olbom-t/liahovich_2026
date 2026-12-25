"""Separate CM1.2-D assessment. Incomplete evidence must not produce a verdict."""

import numpy as np
from scipy.stats import t

from ballot.admission import internal
from ballot.control import full_control
from ballot.distance import checked, tv
from ballot.holdout import MODELS, REPS, paired
from ballot.metrics import describe
from ballot.president import measurements, notify, replays
from ballot.protection import epsilon
from ballot.selection import effects, fixed_fit, mask_key, nominate, practical
from ballot.stability import chance, data_draw, replay_seed
from ballot.widths import admission_status

SLACK = ("q", "c10", "sil", "bigq", "worst")


def lower(v):
    return float(np.mean(v) - t.ppf(1 - 0.05 / 48, 15) * np.std(v, ddof=1) / 4)


def verdict(candidate, records):
    if len(records) != 32 or {(r["model"], r["rep"]) for r in records} != {(h, j) for h in MODELS for j in range(16)}:
        raise ValueError("Для решения CM нужны все 16+16 полных перевыборов.")
    passed = True
    improves_q, improves_c = candidate["qpath"], candidate["cpath"]
    stats = {}
    for model in MODELS:
        part = sorted([r for r in records if r["model"] == model], key=lambda r: r["rep"])
        fields = ["ARI", "delta_ARI", "delta_J", "gain_Q", "gain_C", *["slack_" + k for k in SLACK]]
        values = {key: np.asarray([r[key] for r in part], float) for key in fields}
        if not all(np.isfinite(v).all() for v in values.values()):
            raise ValueError("Неполные измерения CM.")
        bounds = {k: lower(v) for k, v in values.items()}
        count = sum(bool(r["reduced"]) for r in part)
        support = np.mean(values["ARI"]) >= 0.5
        ok = (
            count >= 15
            and min(bounds["delta_ARI"], bounds["delta_J"]) > -0.02
            and all(bounds["slack_" + k] >= -1e-12 for k in SLACK)
        )
        passed = passed and ok
        q, c = np.mean(values["gain_Q"]), np.mean(values["gain_C"])
        improves_q = improves_q and support and q >= 0.01 and bounds["gain_Q"] > 0 and c >= -0.02
        improves_c = improves_c and support and c >= 0.05 and bounds["gain_C"] > 0 and q >= -0.01
        stats[model] = dict(reduced=count, bounds=bounds, passed=bool(ok), ari=float(values["ARI"].mean()))
    return ("full" if not passed else "improving" if improves_q or improves_c else "sufficient"), stats


def verify_holdout(counts, names, control, proposal, seed_id, progress=None):
    """Reuse the frozen bank, never use held-out rows to nominate alternatives."""
    x = checked(counts, training=True)
    if control.technical:
        raise ValueError("Проверка 12+12 вне технического протокола.")
    bank = nominate(x, proposal["operations"])
    native, baseline = measurements(x, control, bank, progress=progress)
    by_mask = {row["mask"]: row for row in native}
    configs = {}
    for trial in proposal["trials"]:
        model, rep = trial["model"], trial["rep"]
        ref = by_mask.get(trial["mask"])
        cfg = (trial["alg"], trial["k"])
        if (
            rep not in range(4)
            or trial["seed"] != replay_seed(seed_id, model, rep)
            or configs.setdefault((model, rep), cfg) != cfg
            or not ref
            or trial["methods"] != ref["methods"]
            or trial["dim"] != ref["dim"]
        ):
            raise ValueError("Изменились условия первых 4+4 повторов.")
    candidates, decision = practical(native, proposal["trials"])
    winner = next(r for r in decision if r["winner"])
    labels, centers = baseline[winner["mask"]]
    if (
        proposal["applied"] != "FULL"
        or proposal["admission"] != admission_status(x.shape[1])
        or proposal["mask"] != winner["mask"]
        or proposal.get("chosen", winner) != winner
        or candidates != proposal["candidates"]
        or decision != proposal["decision"]
        or not np.array_equal(labels, proposal["labels"])
        or not np.array_equal(centers, proposal["centers"])
    ):
        raise ValueError("Не воспроизведены исходный банк, ранги или назначения.")
    trials = replays(x, names, bank, baseline, seed_id, REPS, progress)
    return dict(trials=trials, **paired(candidates, decision, trials))


def require_cm(x):
    if x.shape[1] != 4:
        raise ValueError("CM1.2-D применим только к четырём кандидатам.")


def assess(x, names, control, progress=None):
    require_cm(x)
    if control.technical:
        raise ValueError("CM1.2-D неприменим к техническому контролю.")
    cfg = (control.chosen["alg"], control.chosen["k"])
    bank = nominate(x, effects(x, cfg, progress))
    return internal(x, names, control, bank, progress)


def assignment(x, control, assessment, mask):
    if mask == "FULL":
        return control.labels, control.centers, control.chosen
    row = assessment["rows"][mask]
    z, medoids = fixed_fit(tv(x, mask_key(mask)), (row["alg"], row["k"]))
    return z, medoids, row


def external(x, names, base, original, seed_id, progress):
    require_cm(x)
    if base.technical:
        raise ValueError("CM1.2-D неприменим к техническому контролю.")
    records = []
    for model in MODELS:
        for j in range(16):
            prefix = f"Перевыбор {model} · {j + 1} из 16"

            def step(message, prefix=prefix):
                notify(progress, f"{prefix} · {message}")

            seed = replay_seed(seed_id, model, j)
            raw = data_draw(x, names, model, seed)
            ref = full_control(raw, names, progress=step)
            result = assess(raw, names, ref, step)
            mask = result["nomination"]
            labels, _, obs = assignment(raw, ref, result, mask)
            paired_result = chance(original, labels, 91000 + j)
            full_result = chance(base.labels, ref.labels, 91000 + j)
            g = ref.chosen
            metrics = dict(
                model=model,
                rep=j,
                seed=seed,
                mask=mask,
                reduced=mask != "FULL",
                ARI=paired_result.ari,
                delta_ARI=paired_result.ari - full_result.ari,
                delta_J=float(paired_result.individual.mean() - full_result.individual.mean()),
                gain_Q=g["q"] - obs["q"],
                gain_C=obs["c10"] - g["c10"],
                assessed=list(result["rows"]),
            )
            for field in SLACK:
                delta = obs[field] - g[field]
                metrics["slack_" + field] = delta + 0.02 if field in ("sil", "c10") else epsilon(g[field]) - delta
            records.append(metrics)
    return records


def decide(counts, names, control, seed_id=401, progress=None):
    x = checked(counts, training=True)
    require_cm(x)
    assessment = assess(x, names, control, progress)
    nominee = assessment["nomination"]
    status = "no_nomination"
    records = []
    stats = {}
    if nominee != "FULL":
        z, _, candidate = assignment(x, control, assessment, nominee)
        records = external(x, names, control, z, seed_id, progress)
        status, stats = verdict(candidate, records)
    final = nominee if status in ("sufficient", "improving") else "FULL"
    labels, centers, chosen = assignment(x, control, assessment, final)
    geom = describe(x, labels)
    return dict(
        mask=final,
        nomination=nominee,
        outcome=status,
        internal=assessment["rows"],
        external=records,
        statistics=stats,
        labels=labels.tolist(),
        centers=centers.tolist(),
        chosen=chosen,
        **geom.details(),
    )


def validate_decision(result, seed_id):
    """Check that the saved outcome follows from the actual paired CM evidence."""
    records = result.get("external", [])
    nominee = result.get("nomination")
    rows = result.get("internal", {})
    accepted = {mask for mask, item in rows.items() if item.get("accepted")}
    if not rows or (nominee == "FULL" and (accepted or records)):
        raise ValueError("Нарушена внутренняя номинация CM.")
    status, stats = "no_nomination", {}
    if nominee != "FULL":
        if nominee not in accepted:
            raise ValueError("Нет принятой номинации CM.")
        for row in records:
            mask = row.get("mask")
            if (
                not mask
                or row.get("reduced") != (mask != "FULL")
                or row.get("seed") != replay_seed(seed_id, row["model"], row["rep"])
            ):
                raise ValueError("Нарушены условия внешнего перевыбора.")
        status, stats = verdict(rows[nominee], records)
    final = nominee if status in ("sufficient", "improving") else "FULL"
    if result.get("outcome") != status or result.get("mask") != final or result.get("statistics") != stats:
        raise ValueError("Итог CM не подтверждается записями проверки.")
