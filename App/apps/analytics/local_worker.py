"""One consumer. No HTTP, Redis, broker, pickled tasks or long-running SQL transactions."""

import platform
from importlib.metadata import version
from itertools import count
from time import monotonic

from threadpoolctl import threadpool_limits

from apps.datasets.versions import verified
from ballot import ha, restoration
from ballot.control import full_control
from ballot.coordinates import dictionary
from ballot.duma import fit_tree
from ballot.president import recommend
from ballot.strict import decide, verify_holdout

from .vote_jobs import (
    CHECKS,
    PROTOCOL,
    Progress,
    State,
    StoppedError,
    VoteJob,
    abort,
    advance,
    check_scope,
    claim,
    parent_results,
    publish,
    read_results,
)


def recover():
    for pk in VoteJob.objects.filter(state__in=[State.RUNNING, State.STOPPING]).values_list("pk", flat=True):
        abort(pk, "Исполнитель был прерван. Запустите расчёт повторно.")


def run_next(*, parallel_replays=False):
    pk = VoteJob.objects.filter(state=State.QUEUED).order_by("pk").values_list("pk", flat=True).first()
    if pk is None or not claim(pk):
        return False
    events = count(1)

    def progress(stage):
        advance(pk, Progress(next(events), stage))

    try:
        job = VoteJob.objects.select_related("version").get(pk=pk)
        data = verified(job.version)
        if job.request_data["protocol"] != PROTOCOL or job.request_data["input_sha"] != job.version.input_sha:
            raise ValueError("Версия несовместима.")
        start = monotonic()
        counts = [r["counts"] for r in data["report"]["accepted"]]
        names = [name for _, name in data["mapping"]["votes"]]
        op = job.request_data["operation"]
        check_scope(data, op, job.request_data, executing=True)
        technical = data.get("technical", False)
        if technical and parallel_replays:
            raise ValueError("Для технических испытаний нужен последовательный исполнитель.")
        if op == "apply":
            from ballot.application import apply_model

            from .saved_models import checked_model

            progress("Проверка модели и назначение УИК")
            model = checked_model(job)
            with threadpool_limits(limits=1):
                result = apply_model(
                    model, counts, names, data["campaign"], training=model["version"] == str(job.version.uuid)
                )
            publish(job, op, result)
            return True
        if op in CHECKS:
            parent = parent_results(job)
            seed_id = job.request_data["seed_id"]
            with threadpool_limits(limits=1):
                if op == "ha":
                    result = ha.evaluate(counts, names, parent, seed_id, progress, technical=technical)
                else:
                    result = restoration.evaluate(counts, names, parent["tree"], seed_id, progress, noise=op == "cf")
                result["seconds"] = monotonic() - start
                publish(job, op, result)
            return True
        if op == "duma":
            with threadpool_limits(limits=1):
                progress("Расчёт опорных составов")
                selected = fit_tree(
                    counts, names, 1632000000 + 10000 * job.request_data["seed_id"], progress, technical=technical
                )
                selected["seconds"] = monotonic() - start
                publish(job, "tree", selected)
                progress("Подготовка G3")
                model = dictionary(counts, selected, progress, technical=technical)
                publish(
                    job,
                    "coordinates",
                    dict(model, mask=selected["mask"], labels=selected["labels"], chosen=selected["chosen"]),
                )
            return True
        progress("Полный профиль · начало")
        with threadpool_limits(limits=1):
            control = full_control(counts, names, progress=progress, technical=technical)
            if op in ("verify", "holdout"):
                parent = VoteJob.objects.get(
                    version_id=job.version_id, uuid=job.request_data["parent"], state=State.DONE
                )
                if (
                    parent.request_data["operation"] != "president"
                    or parent.request_data["seed_id"] != job.request_data["seed_id"]
                ):
                    raise ValueError("Несовместимый первичный запуск.")
                previous = read_results(parent)
                original = previous["full"]
                if (
                    original["labels"] != control.labels.tolist()
                    or original["centers"] != control.centers.tolist()
                    or original["position_order"] != list(control.position_order)
                    or original["chosen"] != control.chosen
                    or original["reason"] != control.reason
                ):
                    raise ValueError("Полный контроль не воспроизведён.")
                seed = job.request_data["seed_id"]
                proposal = previous["proposal"]
                held = verify_holdout(counts, names, control, proposal, seed, progress)
                held.update(
                    mask=proposal["mask"],
                    chosen=proposal["chosen"],
                    labels=proposal["labels"],
                    centers=proposal["centers"],
                    seconds=monotonic() - start,
                )
                publish(job, "holdout", held)
                if op == "holdout":
                    return True
                start = monotonic()
                progress("Строгая проверка CM1.2-D")
                decision = decide(counts, names, control, seed, progress)
                decision["seconds"] = monotonic() - start
                publish(job, "strict", decision)
                return True
            content = dict(
                mask="FULL",
                labels=control.labels.tolist(),
                centers=control.centers.tolist(),
                chosen=control.chosen,
                reason=control.reason,
                grid=control.grid,
                position_order=control.position_order,
                **control.geometry.details(),
                seconds=monotonic() - start,
                threads=1,
                python=platform.python_version(),
                packages={name: version(name) for name in ("numpy", "scipy", "Django")},
                seeds={
                    "panel": 104971,
                    "fold": 97831,
                    "H": [6120300, 6120301, 6120302],
                    "M": [6220300, 6220301, 6220302],
                },
            )
            publish(job, "full", content)
            if job.request_data["operation"] == "president":
                progress("Отбор a18d560b · подготовка")
                start = monotonic()
                result = recommend(
                    counts,
                    names,
                    control,
                    seed_id=job.request_data["seed_id"],
                    progress=progress,
                    parallel=parallel_replays,
                )
                winner = next(row for row in result.decision if row["winner"])
                progress("Сохранение предложения")
                publish(
                    job,
                    "proposal",
                    dict(
                        mask=result.mask,
                        labels=result.labels.tolist(),
                        centers=result.centers.tolist(),
                        chosen=winner,
                        decision=result.decision,
                        candidates=result.candidates,
                        operations=result.operations,
                        **result.details,
                        trials=result.trials,
                        applied=result.applied,
                        admission=result.admission,
                        seconds=monotonic() - start,
                    ),
                )
    except StoppedError:
        abort(pk, "Остановлено.")
    except Exception as exc:
        abort(pk, f"Сбой этапа ({type(exc).__name__}). Проверьте вход и журнал исполнителя.")
        import logging

        logging.getLogger(__name__).error("Задание %s, ошибка %s", pk, type(exc).__name__)
    return True
