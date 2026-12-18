"""Practical presidential selection. No strict admission or archive lookup."""

from dataclasses import dataclass

import numpy as np

from ballot.control import Control, full_control
from ballot.distance import checked, rank, tv
from ballot.metrics import describe
from ballot.selection import effects, fixed_fit, mask_key, nominate, practical
from ballot.stability import chance, data_draw, replay_seed


def notify(progress, message):
    if progress is not None:
        progress(message)


@dataclass(frozen=True)
class Recommendation:
    mask: str
    labels: np.ndarray
    centers: np.ndarray
    candidates: list
    decision: list
    operations: list
    trials: list
    details: dict
    applied: str = "FULL"
    admission: str = "not_checked"


def measurements(x, control, bank, original=None, rep=0, progress=None, *, details=None):
    """Fit on each projection. Evaluate every assignment in full TV."""
    full = tv(x)
    config = (control.chosen["alg"], control.chosen["k"])
    records = []
    fits = {}
    for mask, methods in {"FULL": ["full"], **bank}.items():
        notify(progress, f"Состав {len(records) + 1} из {len(bank) + 1} · {mask}")
        if mask == "FULL":
            labels, centers = control.labels, control.centers
            geom = control.geometry
            dim = x.shape[1] - 1
            loss = 0.0
        else:
            blocks = mask_key(mask)
            dim = rank(blocks, x.shape[1])
            reduced = tv(x, blocks)
            labels, centers = fixed_fit(reduced, config)
            loss = max(0.0, max(float(np.max(full[i : i + 128] - reduced[i : i + 128])) for i in range(0, len(x), 128)))
            del reduced
            geom = describe(x, labels, full)
        record = dict(
            mask=mask, methods="|".join(methods), dim=dim, alg=config[0], k=config[1], loss=loss, **geom.scores
        )
        if original is not None:
            result = chance(original[mask][0], labels, 91000 + rep)
            record.update(
                ari=result.ari, J=float(result.individual.mean()), weak=float((result.individual < 0.5).mean())
            )
        if details is not None:
            details[mask] = geom.details()
        records.append(record)
        fits[mask] = (labels, centers)
    return records, fits


def replays(x, names, bank, baseline, seed_id, indices, progress=None):
    records = []
    for model in ("hyper", "multi"):
        for j in indices:
            seed = replay_seed(seed_id, model, j)
            prefix = f"Повтор {'H' if model == 'hyper' else 'M'} {j + 1}"
            notify(progress, prefix)
            perturbed = data_draw(x, names, model, seed)

            def step(message, prefix=prefix):
                notify(progress, f"{prefix} · {message}")

            # Evaluate the complete grid. This also covers every setting required by evaluate_outer.
            ref = full_control(perturbed, names, progress=step)
            rows, _ = measurements(perturbed, ref, bank, baseline, j, step)
            records.extend(dict(row, model=model, rep=j, seed=seed) for row in rows)
    return records


def recommend(x, names, control: Control, *, seed_id=401, progress=None):
    """Use a control calculated on the same immutable input and original position order."""
    x = checked(x, training=True)
    if x.shape[1] != 4 or len(names) != 4 or len(control.labels) != len(x):
        raise ValueError("Для отбора нужен полный контроль этого бюллетеня.")
    config = (control.chosen["alg"], control.chosen["k"])
    operations = effects(x, config, progress)
    bank = nominate(x, operations)
    details = {}
    native, baseline = measurements(x, control, bank, progress=progress, details=details)
    trials = replays(x, names, bank, baseline, seed_id, range(4), progress)
    candidates, decision = practical(native, trials)
    mask = next(row["mask"] for row in decision if row["winner"])
    labels, centers = baseline[mask]
    return Recommendation(mask, labels, centers, candidates, decision, operations, trials, details[mask])
