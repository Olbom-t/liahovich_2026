"""Use the immutable VoteVersion and VotePart records as the model store."""

from apps.analytics.models import VoteJob
from apps.datasets.versions import digest, verified
from apps.reports.vote_results import VoteResults
from ballot.application import compatible, metadata, model_procedure
from ballot.policy import procedure


def load_model(job):
    if job.state != job.State.DONE or job.request_data["operation"] not in ("control", "president", "verify", "duma"):
        raise ValueError("Нет завершённой применяемой модели.")
    view = VoteResults(job)
    if "strict" in view.parts:
        view.comparison()
    source = view.active
    model = dict(
        **metadata(
            view.procedure,
            len(view.positions),
            campaign=view.data["campaign"],
            technical=view.data.get("technical", False),
        ),
        job=str(job.uuid),
        version=str(job.version.uuid),
        input_sha=job.version.input_sha,
        campaign=view.data["campaign"],
        positions=view.positions,
        blocks=list(view.blocks),
        mask=source["mask"],
        k=source["chosen"]["k"],
        labels=source["labels"],
    )
    if "tree" in view.parts:
        model.update(nodes=source["nodes"], models=view.parts["coordinates"]["models"])
    else:
        if "strict" not in view.parts and source["mask"] != "FULL":
            raise ValueError("Для сокращения требуется завершённый допуск.")
        model.update(centers=source["centers"], medoids=[view.rows[i]["counts"] for i in source["centers"]])
    compatible(model, model["campaign"], view.positions)
    return model


def verify_target(parent, target, model):
    data = verified(target)
    if bool(data.get("technical")) != bool(model.get("technical")):
        raise ValueError("Нельзя переносить технический результат.")
    if parent.version_id != target.pk and (
        parent.version.snapshot["mapping"].get("conditional") or data["mapping"].get("conditional")
    ):
        raise ValueError("Условные названия не подтверждают совпадение позиций в другом файле.")
    compatible(model, data["campaign"], [name for _, name in data["mapping"]["votes"]])


def model_spec(parent, target):
    if not parent or parent.version.project_id != target.project_id:
        raise ValueError("Нужна модель этого проекта.")
    model = load_model(parent)
    verify_target(parent, target, model)
    return dict(model_schema=model["schema"], model_sha=digest(model), parent=str(parent.uuid))


def checked_model(job):
    parent = (
        VoteJob.objects.select_related("version")
        .filter(uuid=job.request_data["parent"], version__project_id=job.version.project_id)
        .first()
    )
    if not parent:
        raise ValueError("Не найдена модель проекта.")
    model = load_model(parent)
    verify_target(parent, job.version, model)
    if procedure(job.version.snapshot, job.request_data) != model_procedure(model):
        raise ValueError("Различаются процедуры применения модели.")
    if job.request_data.get("model_schema") != model["schema"] or digest(model) != job.request_data["model_sha"]:
        raise ValueError("Сохранённая модель изменилась.")
    return model
