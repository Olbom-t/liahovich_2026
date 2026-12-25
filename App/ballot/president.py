"""Practical presidential selection. No strict admission or archive lookup."""

from dataclasses import dataclass

import numpy as np

from ballot.control import Control, full_control
from ballot.distance import checked, rank, tv
from ballot.metrics import describe
from ballot.selection import effects, fixed_fit, mask_key, nominate, practical
from ballot.stability import chance, data_draw, replay_seed
from ballot.widths import admission_status, require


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


def _replay(x, names, bank, baseline, seed_id, model, j, progress, *, technical=False):
    seed = replay_seed(seed_id, model, j)
    prefix = f"Повтор {'H' if model == 'hyper' else 'M'} {j + 1}"
    notify(progress, prefix)
    perturbed = data_draw(x, names, model, seed)

    def step(message):
        notify(progress, f"{prefix} · {message}")

    # Evaluate the complete grid. This also covers every setting required by evaluate_outer.
    ref = full_control(perturbed, names, progress=step, technical=technical)
    rows, _ = measurements(perturbed, ref, bank, baseline, j, step)
    return [dict(row, model=model, rep=j, seed=seed) for row in rows]


def replays(x, names, bank, baseline, seed_id, indices, progress=None, *, technical=False):
    records = []
    for model in ("hyper", "multi"):
        for j in indices:
            records.extend(_replay(x, names, bank, baseline, seed_id, model, j, progress, technical=technical))
    return records


def _init_worker(events, stopped):
    global _events, _stopped
    _events, _stopped = events, stopped


def _run_replay(args):
    from threadpoolctl import threadpool_limits

    def report(message):
        if _stopped.is_set():
            raise InterruptedError("Повторы остановлены.")
        _events.put(message)

    with threadpool_limits(limits=1):
        return _replay(*args, report)


def parallel_replays(x, names, bank, baseline, seed_id, indices, progress=None):
    """Two spawned CPU workers. Only the parent reports progress and touches the database."""
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context
    from queue import Empty

    context = get_context("spawn")
    events = context.Queue()
    stopped = context.Event()
    jobs = [(x, names, bank, baseline, seed_id, model, j) for model in ("hyper", "multi") for j in indices]
    try:
        with ProcessPoolExecutor(2, mp_context=context, initializer=_init_worker, initargs=(events, stopped)) as pool:
            futures = []
            try:
                for job in jobs:
                    futures.append(pool.submit(_run_replay, job))
                while True:
                    try:
                        message = events.get(timeout=0.05)
                    except Empty:
                        if all(f.done() for f in futures):
                            break
                    else:
                        notify(progress, message)
                    for f in futures:
                        if f.done() and f.exception() is not None:
                            f.result()
                # Completion order must never become the input order for ranking.
                return [row for future in futures for row in future.result()]
            finally:
                stopped.set()
                for future in futures:
                    future.cancel()
                # Drain pending progress even when the caller aborted. A worker
                # must not block on flushing its queue during pool shutdown.
                while not all(f.done() for f in futures):
                    try:
                        events.get(timeout=0.05)
                    except Empty:
                        pass
    finally:
        events.close()
        events.join_thread()


def recommend(x, names, control: Control, *, seed_id=401, progress=None, parallel=False):
    """Use a control calculated on the same immutable input and original position order."""
    x = checked(x, training=True)
    technical = control.technical
    if technical and parallel:
        raise ValueError("Технические проверки выполняются последовательно.")
    require("president", x.shape[1], technical=technical)
    if len(names) != x.shape[1] or len(control.labels) != len(x):
        raise ValueError("Для отбора нужен полный контроль этого бюллетеня.")
    config = (control.chosen["alg"], control.chosen["k"])
    operations = effects(x, config, progress)
    bank = nominate(x, operations, technical=technical)
    details = {}
    native, baseline = measurements(x, control, bank, progress=progress, details=details)
    run = parallel_replays if parallel else replays
    trials = run(x, names, bank, baseline, seed_id, range(4), progress, **({"technical": True} if technical else {}))
    candidates, decision = practical(native, trials)
    mask = next(row["mask"] for row in decision if row["winner"])
    labels, centers = baseline[mask]
    return Recommendation(
        mask,
        labels,
        centers,
        candidates,
        decision,
        operations,
        trials,
        details[mask],
        admission="not_applicable" if technical else admission_status(x.shape[1]),
    )
