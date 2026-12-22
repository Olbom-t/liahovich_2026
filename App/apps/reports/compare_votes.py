"""Restrict quantitative comparisons to an identical, verified row mapping."""

import numpy as np

from apps.analytics.vote_jobs import CHECKS, State
from apps.datasets.versions import verified
from apps.reports.vote_results import VoteResults
from ballot.distance import rank
from ballot.stability import adjusted_rand
from ballot.tree_bank import blocks_for
from ballot.widths import EXPERIMENTAL, NOTICE

TITLES = {
    **CHECKS,
    "control": "Полный контроль",
    "president": "Первичный отбор",
    "holdout": "Описательная проверка 12+12",
    "verify": "Строгая проверка",
    "duma": "Думский анализ",
    "apply": "Применение модели",
}


def describe_job(job):
    data = verified(job.version)
    op = job.request_data["operation"]
    record = dict(
        job=job,
        notice=NOTICE if len(data["mapping"]["votes"]) in EXPERIMENTAL[data["campaign"]["branch"]] else "",
        operation=TITLES[op],
        campaign=data["campaign"],
        n=len(data["report"]["accepted"]),
        sha=data["normalized_sha"],
        positions=[name for _, name in data["mapping"]["votes"]],
    )
    if job.state != State.DONE:
        return record
    view = VoteResults(job)
    if view.active:
        r = view.active
        record.update(
            k=r["chosen"]["k"],
            mask=r["mask"],
            dim=view.dimension,
            scores=r["chosen"],
            labels=r["labels"],
            reason=r.get("outcome", r.get("reason")),
            proposal=(view.comparison()[1] or {}).get("mask"),
            axes=[len(model["eig"]) for model in view.parts.get("coordinates", {}).get("models", [])],
        )
    elif op == "apply":
        r = view.parts[op]
        record["positions"] = [view.positions[i] for i in r["order"]]
        m = len(view.positions)
        record.update(mask=r["mask"], k=r["k"], labels=r["labels"], dim=rank(blocks_for(r["mask"], m), m))
        if "coordinates" in r:
            record["axes_used"] = sorted({len(z) for z in r["coordinates"]})
    elif op == "ha":
        record.update(stability=view.parts[op]["summary"])
    else:
        record.update(restoration=view.parts[op]["original"])
    return record


def compare(left, right):
    if left["campaign"] != right["campaign"]:
        return dict(reason="Кампания или регион различаются.")
    if left["sha"] != right["sha"] or left["positions"] != right["positions"]:
        return dict(reason="Разные входы. Нет подтверждённого соответствия всех строк и позиций.")
    if left["job"].state != State.DONE or right["job"].state != State.DONE:
        return dict(reason="Один из запусков не завершён.")
    if "labels" not in left or "labels" not in right:
        return dict(reason="Описательное сравнение проверок. CV, FIX, REFIT и HA имеют разные условия.")
    a, b = (np.asarray(item["labels"], dtype=int) for item in (left, right))
    if len(a) < 2 or len(set(a)) < 2 or len(set(b)) < 2:
        return dict(reason="Недостаточно групп для содержательной оценки согласия.")
    # Applied models may leave gaps in the series of group numbers.
    result = dict(ari=adjusted_rand(np.unique(a, return_inverse=True)[1], np.unique(b, return_inverse=True)[1]))
    if "scores" in left and "scores" in right:
        result["delta"] = [(key, right["scores"][key] - left["scores"][key]) for key in ("q", "c10", "sil")]
    return result
