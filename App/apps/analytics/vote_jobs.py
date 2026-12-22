"""One local consumer. All state changes use conditional writes, including cancellation."""

from dataclasses import dataclass

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.common.access import require_project_role
from apps.datasets.versions import digest, verified
from apps.projects.models import ProjectMembership
from ballot.strict import validate_decision
from ballot.widths import ALGORITHM, EXPERIMENTAL, require

from .models import VoteJob, VotePart

State = VoteJob.State
PROTOCOL = "president-12.0-D/1"
CHECKS = {"ha": "Устойчивость назначений", "cv": "Проверка восстановления", "cf": "Восстановление при возмущениях"}
PHASES = {
    "apply": ("apply",),
    **{op: (op,) for op in CHECKS},
    "holdout": ("holdout",),
    "verify": ("holdout", "strict"),
    "duma": ("tree", "coordinates"),
    "control": ("full",),
    "president": ("full", "proposal"),
}


class StoppedError(Exception):
    """The job was cancelled or another transition already won."""


@dataclass(frozen=True)
class Progress:
    index: int
    stage: str


def get_job(user, project, job_uuid):
    require_project_role(user, project, ProjectMembership.Role.ANALYST)
    return get_object_or_404(VoteJob.objects.select_related("version"), uuid=job_uuid, version__project=project)


def check_scope(data, operation, spec=None):
    branch = data["campaign"]["branch"]
    m = len(data["mapping"]["votes"])
    require(branch, m)
    algorithm = ALGORITHM if m in EXPERIMENTAL[branch] else None
    if spec is not None and spec.get("algorithm") != algorithm:
        raise ValueError("Несовместимая версия алгоритма.")
    if operation == "verify" and (branch != "president" or m != 4):
        raise ValueError("CM1.2-D неприменим к этому бюллетеню.")
    if operation == "holdout" and (branch != "president" or m == 4):
        raise ValueError("Отдельная проверка 12+12 доступна только в экспериментальной президентской ветви.")

    if operation != "apply" and (
        operation not in PHASES
        or (operation != "ha" and branch != ("duma" if operation in ("duma", "cv", "cf") else "president"))
        or not data["report"]["eligible"]
    ):
        raise ValueError("Для этого массива расчёт недоступен.")
    return algorithm


def submit(version, user, request_id, operation="control", seed_id=401, parent=None):
    require_project_role(user, version.project, ProjectMembership.Role.ANALYST)
    data = verified(version)
    branch = data["campaign"]["branch"]
    algorithm = check_scope(data, operation)
    if operation != "apply" and any(sum(r["counts"]) >= 10**9 for r in data["report"]["accepted"]):
        raise ValueError("Превышено ограничение генератора NumPy.")
    spec = dict(protocol=PROTOCOL, operation=operation, seed_id=seed_id, input_sha=version.input_sha)
    if algorithm:
        spec["algorithm"] = algorithm
    if operation == "apply":
        from .saved_models import model_spec

        spec.update(model_spec(parent, version))
    if operation in CHECKS or operation in ("verify", "holdout"):
        if (
            not parent
            or parent.version_id != version.pk
            or parent.state != State.DONE
            or parent.request_data["operation"] != branch
            or parent.request_data["protocol"] != PROTOCOL
            or parent.request_data["input_sha"] != version.input_sha
        ):
            raise ValueError("Нужен завершённый основной запуск по той же версии.")
        spec.update(parent=str(parent.uuid), seed_id=parent.request_data["seed_id"])
    job, _ = VoteJob.objects.get_or_create(
        version=version, created_by=user, request_id=request_id, defaults={"request_data": spec}
    )
    if job.request_data != spec:
        raise ValueError("Этот запрос уже использован для другого запуска.")
    return job


def change(pk, states, **fields):
    return VoteJob.objects.filter(pk=pk, state__in=states).update(updated_at=timezone.now(), **fields)


def claim(pk):
    return change(pk, [State.QUEUED], state=State.RUNNING, started=timezone.now(), stage="Проверка версии")


def cancel(pk):
    if not change(pk, [State.QUEUED], state=State.CANCELLED, ended=timezone.now()):
        change(pk, [State.RUNNING], state=State.STOPPING)


def abort(pk, reason):
    if not change(pk, [State.RUNNING], state=State.FAILED, error=reason, ended=timezone.now()):
        change(pk, [State.STOPPING], state=State.CANCELLED, ended=timezone.now())


def advance(pk, event):
    if not VoteJob.objects.filter(pk=pk, state=State.RUNNING, progress__lt=event.index).update(
        progress=event.index, stage=event.stage, updated_at=timezone.now()
    ):
        if not VoteJob.objects.filter(pk=pk, state=State.RUNNING).exists():
            raise StoppedError


def read_part(part):
    if digest(part.payload) != part.sha:
        raise ValueError("Нарушена контрольная сумма результата.")
    return part.payload


def read_results(job):
    """Read only a valid prefix of this job, never bind a result by phase alone."""
    spec = job.request_data
    check_scope(job.version.snapshot, spec.get("operation"), spec)
    phases = PHASES.get(spec.get("operation"))
    if not phases or spec.get("protocol") != PROTOCOL or spec.get("input_sha") != job.version.input_sha:
        raise ValueError("Другая версия задания.")
    contents = {}
    for part in job.parts.order_by("pk"):
        payload = read_part(part)
        if (
            payload.get("version") != str(job.version.uuid)
            or payload.get("request") != spec
            or payload.get("phase") != part.phase
            or part.phase in contents
        ):
            raise ValueError("Нарушена связь результата с заданием.")
        contents[part.phase] = payload["content"]
    if tuple(contents) != phases[: len(contents)] or (job.state == State.DONE and len(contents) != len(phases)):
        raise ValueError("Неполная последовательность этапов.")
    if job.state != State.DONE and len(contents) == len(phases):
        # A concurrent commit can finish the job after the caller reads its state.
        contents.pop(phases[-1])
    if "coordinates" in contents:
        if any(contents["tree"][k] != contents["coordinates"][k] for k in ("labels", "mask", "chosen")):
            raise ValueError("Словарь не соответствует дереву.")
    if "strict" in contents:
        validate_decision(contents["strict"], spec["seed_id"])
    if spec["operation"] in CHECKS and contents:
        validate_check(job, spec["operation"], contents[spec["operation"]])
    if "apply" in contents:
        from .saved_models import checked_model

        checked_model(job)
    return contents


def parent_results(job):
    spec = job.request_data
    branch = job.version.snapshot["campaign"]["branch"]
    parent = job.version.jobs.filter(uuid=spec["parent"], state=State.DONE).first()
    if (
        not parent
        or parent.request_data["operation"] != branch
        or parent.request_data["seed_id"] != spec["seed_id"]
        or spec["operation"] in ("cv", "cf")
        and branch != "duma"
    ):
        raise ValueError("Нет соответствующего первичного результата.")
    return read_results(parent)


def validate_check(job, phase, content):
    from ballot.restoration import aggregate_trials

    n = len(job.version.snapshot["report"]["accepted"])
    spec = job.request_data
    entries = content["trials"]
    if phase == "ha":
        ids = [3, 4, 5] if job.version.snapshot["campaign"]["branch"] == "duma" else [1, 2]
        if (
            [s["v"] for s in content["summary"]] != ids
            or len(entries) != 8 * len(ids)
            or {(r["v"], r["model"], r["rep"]) for r in entries}
            != {(v, m, j) for v in ids for m in "HM" for j in range(4)}
            or any(
                len(r["labels"]) != n
                or r["seed"] != 1786000000 + 10000 * spec["seed_id"] + 10 * ("HM".index(r["model"])) + r["rep"]
                for r in entries
            )
            or any(len(r[field]) != n for r in content["summary"] for field in ("peerH", "peerM", "flags", "labels"))
        ):
            raise ValueError("Неполная проверка HA.")
    elif (
        len(content["fold"]) != n
        or set(content["fold"]) != set(range(8))
        or set(content["individual"]) != {"CV_G3", "CV_M0", "FIX_G3", "FIX_M0", "X_X3"}
        or any(len(v) != n for v in content["individual"].values())
        or len(content["original"]) != 5
        or (phase == "cv" and (entries or content["summary"]))
        or (
            phase == "cf"
            and (
                aggregate_trials(entries) != content["summary"]
                or any(
                    r["seed"] != 1964000000 + 10000 * spec["seed_id"] + 10 * "HM".index(r["model"]) + r["rep"] - 1
                    for r in entries
                )
            )
        )
    ):
        raise ValueError("Неполная проверка восстановления.")


def publish(job, phase, content):
    check_scope(job.version.snapshot, job.request_data["operation"], job.request_data)
    phases = PHASES[job.request_data["operation"]]
    if phase not in phases:
        raise ValueError("Неизвестный этап.")
    rows = job.version.snapshot["report"]["accepted"]
    labels = content.get("labels", [])
    k = content.get("chosen", {}).get("k", 0)
    if phase in CHECKS:
        validate_check(job, phase, content)
    elif phase == "apply":
        if len(labels) != len(rows) or not all(0 <= v < content["k"] for v in labels):
            raise ValueError("Неверные назначения новых строк.")
    elif (
        len(labels) != len(rows)
        or not (1 if phase in ("tree", "coordinates") else 2) <= k < len(rows)
        or set(labels) != set(range(k))
        or (phase not in ("tree", "coordinates") and len(content.get("centers", [])) != k)
        or content.get("mask") is None
    ):
        raise ValueError("Неполный результат.")
    if phase == "tree" and (len(content.get("sizes", [])) != k or not content.get("nodes")):
        raise ValueError("Нет дерева.")
    if phase == "coordinates" and (
        len(content.get("models", [])) != k or len(content.get("coordinates", [])) != len(rows)
    ):
        raise ValueError("Нет словаря G3.")
    if phase == "holdout" and len(content.get("settings", [])) != 24:
        raise ValueError("Неполная парная проверка.")
    if phase == "strict":
        validate_decision(content, job.request_data["seed_id"])
    payload = dict(version=str(job.version.uuid), request=job.request_data, phase=phase, content=content)
    checksum = digest(payload)
    final = phase == phases[-1]
    with transaction.atomic():
        if not change(
            job.pk,
            [State.RUNNING],
            **(
                dict(state=State.DONE, ended=timezone.now(), stage="Готово")
                if final
                else dict(stage="Контроль сохранён")
            ),
        ):
            raise StoppedError
        if set(job.parts.values_list("phase", flat=True)) != set(phases[: phases.index(phase)]):
            raise ValueError("Нарушен порядок этапов.")
        return VotePart.objects.create(job=job, phase=phase, payload=payload, sha=checksum)
