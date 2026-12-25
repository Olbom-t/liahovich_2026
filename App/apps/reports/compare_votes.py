"""Restrict quantitative comparisons to an identical, verified row mapping."""

import numpy as np

from apps.analytics.vote_jobs import CHECKS, State
from apps.datasets.versions import verified
from apps.reports.vote_results import VoteResults
from ballot.distance import rank
from ballot.pairing import paired_ha
from ballot.policy import PROCEDURES, notice, procedure
from ballot.stability import adjusted_rand
from ballot.tree_bank import blocks_for

TITLES = {
    **CHECKS,
    "control": "Полный контроль",
    "president": "Первичный отбор",
    "holdout": "Описательная проверка 12+12",
    "verify": "Строгая проверка",
    "duma": "Дерево и G3",
    "apply": "Применение модели",
}


def describe_job(job):
    data = verified(job.version)
    op = job.request_data["operation"]
    record = dict(
        job=job,
        notice=notice(data, procedure(data, job.request_data)),
        procedure=PROCEDURES[procedure(data, job.request_data)],
        operation=TITLES[op],
        campaign=data["campaign"],
        n=len(data["report"]["accepted"]),
        sha=data["normalized_sha"],
        positions=[name for _, name in data["mapping"]["votes"]],
    )
    if job.state != State.DONE:
        return record
    view = VoteResults(job)
    record.update(constant=view.constant, limitations=view.limitations)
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
        if data.get("technical"):
            record["technical_ha"] = view.parts[op]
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
    if "technical_ha" in left and "technical_ha" in right and left["procedure"] != right["procedure"]:
        if left["job"].version_id != right["job"].version_id:
            return dict(reason="Для парного протокола нужна одна версия.")
        items = {r["job"].request_data["procedure"]: r["technical_ha"] for r in (left, right)}
        paired = paired_ha(items["president"], items["duma"])
        return dict(
            reason="Техническое сравнение на 4 H и 4 M. Совпадение возмущённых входов проверено.", paired=paired
        )
    if "labels" not in left or "labels" not in right:
        return dict(reason="Описательное сравнение проверок. CV, FIX, REFIT и HA имеют разные условия.")
    if left.get("constant") or right.get("constant"):
        return dict(reason="Доли совпадают во всех УИК. Согласие формальных групп не характеризует структуру данных.")
    a, b = (np.asarray(item["labels"], dtype=int) for item in (left, right))
    if len(a) < 2 or len(set(a)) < 2 or len(set(b)) < 2:
        return dict(reason="Недостаточно групп для содержательной оценки согласия.")
    # Applied models may leave gaps in the series of group numbers.
    result = dict(ari=adjusted_rand(np.unique(a, return_inverse=True)[1], np.unique(b, return_inverse=True)[1]))
    if "scores" in left and "scores" in right:
        result["delta"] = [(key, right["scores"][key] - left["scores"][key]) for key in ("q", "c10", "sil")]
    return result
