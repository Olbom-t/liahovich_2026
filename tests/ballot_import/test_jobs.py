from uuid import uuid4

import pytest
from django.http import Http404

from apps.analytics.models import VotePart
from apps.analytics.vote_jobs import (
    Progress,
    State,
    StoppedError,
    abort,
    advance,
    cancel,
    claim,
    get_job,
    publish,
    submit,
)

PART = dict(labels=[0, 1] * 40, centers=[0, 1], chosen={"k": 2}, mask="FULL")


def test_states(version, analyst, monkeypatch):
    uid = uuid4()
    job = submit(version, analyst, uid)
    assert job == submit(version, analyst, uid)
    second = submit(version, analyst, uuid4())
    assert job.uuid != second.uuid
    cancel(second.pk)
    assert not claim(second.pk)
    assert claim(job.pk) and not claim(job.pk)
    advance(job.pk, Progress(1, "A"))
    advance(job.pk, Progress(1, "B"))
    job.refresh_from_db()
    assert job.stage == "A"
    with pytest.raises(ValueError):
        publish(job, "full", {})

    def fail(**kw):
        raise OSError()

    with monkeypatch.context() as m:
        m.setattr(VotePart.objects, "create", fail)
        with pytest.raises(OSError):
            publish(job, "full", PART)
    job.refresh_from_db()
    assert job.state == State.RUNNING and not job.parts.exists()
    publish(job, "full", PART)
    cancel(job.pk)
    with pytest.raises(StoppedError):
        publish(job, "full", PART)
    job.refresh_from_db()
    assert job.state == State.DONE and job.parts.count() == 1


def test_stopping(version, analyst):
    from apps.projects.models import Project

    job = submit(version, analyst, uuid4(), "president")
    assert claim(job.pk)
    with pytest.raises(ValueError):
        publish(job, "proposal", PART)
    publish(job, "full", PART)
    cancel(job.pk)
    with pytest.raises(StoppedError):
        publish(job, "proposal", PART)
    abort(job.pk, "")
    job.refresh_from_db()
    assert job.state == State.CANCELLED and job.parts.count() == 1
    other = Project.objects.create(name="Другой", created_by=analyst)
    from apps.projects.models import ProjectMembership

    ProjectMembership.objects.create(user=analyst, project=other, role=ProjectMembership.Role.ANALYST)
    with pytest.raises(Http404):
        get_job(analyst, other, job.uuid)


def test_worker(page, version, analyst, monkeypatch):
    from django.urls import reverse

    from apps.analytics import local_worker as worker
    from apps.analytics.vote_jobs import VoteJob

    c, _ = page
    project = version.project
    url = reverse("projects:vote_start", args=[project.uuid, version.uuid])
    token = {"request_id": str(uuid4())}
    link = c.post(url, token).url
    assert link == c.post(url, token).url and "В очереди" in c.get(link).content.decode()
    assert worker.run_next()
    job = VoteJob.objects.get()
    assert job.state == State.DONE, job.error
    result = c.get(link)
    assert len(result.context["assignments"]) == 80
    assert "Средний силуэт" in result.content.decode()
    interrupted = submit(version, analyst, uuid4())
    claim(interrupted.pk)
    worker.recover()
    interrupted.refresh_from_db()
    assert interrupted.state == State.FAILED
    new = submit(version, analyst, uuid4())

    def stop(*args, progress, **kwargs):
        cancel(new.pk)
        progress("проверка")
        pytest.fail()

    monkeypatch.setattr(worker, "full_control", stop)
    worker.run_next()
    new.refresh_from_db()
    assert new.state == State.CANCELLED and job.parts.count() == 1
    bad = submit(version, analyst, uuid4())
    monkeypatch.setattr(worker, "full_control", lambda *a, **kw: 1 / 0)
    worker.run_next()
    bad.refresh_from_db()
    assert bad.state == State.FAILED and not bad.parts.exists()


def test_lock(tmp_path):
    from django.core.management.base import CommandError

    from apps.analytics.management.commands.vote_worker import lock

    path = tmp_path / "test.lock"
    with lock(path), pytest.raises(CommandError), lock(path):
        pass


def test_president_job(version, page, analyst, monkeypatch):
    from django.urls import reverse

    from apps.analytics import local_worker as worker
    from apps.analytics.vote_jobs import VoteJob, read_part

    c, _ = page
    start = reverse("projects:vote_start", args=[version.project.uuid, version.uuid])
    link = c.post(start, {"request_id": str(uuid4()), "operation": "president"}).url
    assert worker.run_next()
    job = VoteJob.objects.get()
    assert job.state == State.DONE, job.error
    result = c.get(link)
    assert "рабочий состав FULL" in result.content.decode()
    proposal = result.context["proposal"]
    assert proposal["mask"] == "1.8" and proposal["applied"] == "FULL"
    details = result.context["research"]
    assert details["selected"]["mask"] == "1.8" and details["original"]["dim"] == 3
    assert len(details["singles"]) == 4 and "Эффект исключения" in result.content.decode()
    assert proposal["admission"] == "not_checked" and len(proposal["trials"]) == 64
    assert len(result.context["assignments"]) == len(result.context["proposed_rows"]) == 80
    full = read_part(job.parts.get(phase="full"))["content"]
    assert [y - 1 for _, y in result.context["assignments"]] == full["labels"]
    for part in (full, proposal):
        assert len(part["margins"]) == 80 and len(part["widths"]) == len(part["means"]) == part["chosen"]["k"]
    other = submit(version, analyst, uuid4(), "president")

    def interrupt(*args, progress, **kwargs):
        cancel(other.pk)
        progress("Остановка")

    monkeypatch.setattr(worker, "recommend", interrupt)
    worker.run_next()
    other.refresh_from_db()
    assert other.state == State.CANCELLED
    assert other.parts.get().phase == "full" and job.parts.count() == 2


def test_duma_job(page, project):
    from django.urls import reverse

    from apps.analytics.local_worker import run_next
    from apps.datasets.models import VoteVersion

    from .test_wizard import form, upload

    c, url = page
    header = "УИК;" + ";".join(f"Голоса | Партия {i}" for i in range(14)) + "\n"
    body = "".join(str(i) + ";1" * 14 + "\n" for i in range(60))
    data = {**form(upload(page, (header + body).encode())), "branch": "duma"}
    checked = c.post(url, data)
    saved = c.post(url, {**data, "action": "save", "save_proof": checked.context["save_proof"]})
    version = VoteVersion.objects.get()
    assert "дерево и координаты" in c.get(saved.url).content.decode()
    start = reverse("projects:vote_start", args=[project.uuid, version.uuid])
    assert c.post(start, {"request_id": str(uuid4()), "operation": "control"}).status_code == 400
    link = c.post(start, {"request_id": str(uuid4()), "operation": "duma"}).url
    assert run_next()
    job = version.jobs.get()
    assert job.state == State.DONE, job.error
    result = c.get(link)
    assert "Один лист" in result.content.decode()
    assert len(result.context["entries"]) == 50 and len(c.get(link, {"page": 2}).context["entries"]) == 10
    assert c.get(link, {"q": "59"}).context["entries"].paginator.count == 2
    assert sum(result.context["tree"]["sizes"]) == 60
    assert result.context["profiles"][0][2] == 0
    tree = result.context["tree"]
    from .test_vote_export import reopen

    book = reopen(c, job)
    assert book["Метрики"]["I2"].value == "н/д"
    assert book["УИК"]["H2"].value == 0 and book["УИК"]["I2"].value == "н/д"
    assert book["Группы"]["D2"].value == 0 and book["УИК"]["F2"].value == "н/д"
    book.close()
    assert tree["margins"] == [None] * 60 and tree["full"]["scores"]["sil"] is None
    assert tree["widths"][0]["q"] == 0 and tree["widths"][0]["upper"] == 0


def test_separate_check(page, project):
    from django.urls import reverse

    from apps.analytics.local_worker import run_next
    from apps.datasets.models import VoteVersion

    from .test_wizard import form, upload

    c, url = page
    columns = "УИК;Голоса | А;Голоса | Б;Голоса | В;Голоса | Г\n"
    body = "".join(str(i) + ";" + ";".join(str(100 * int(i // 15 == j)) for j in range(4)) + "\n" for i in range(60))
    data = form(upload(page, (columns + body).encode()))
    proof = c.post(url, data).context["save_proof"]
    c.post(url, {**data, "action": "save", "save_proof": proof})
    v = VoteVersion.objects.get()
    start = reverse("projects:vote_start", args=[project.uuid, v.uuid])
    c.post(start, {"operation": "president", "request_id": str(uuid4())})
    run_next()
    parent = v.jobs.get()
    before = list(parent.parts.values_list("sha", flat=True))
    assert len(before) == 2
    params = {"operation": "verify", "request_id": str(uuid4())}
    assert c.post(start, params).status_code == 400
    link = c.post(start, {**params, "parent": str(parent.uuid)}).url
    r = c.get(link)
    assert "Итогового решения нет" in r.content.decode()
    assert run_next()
    child = v.jobs.first()
    assert child.state == State.DONE, child.error
    result = c.get(link)
    assert result.context["strict"]["outcome"] == "no_nomination"
    assert result.context["strict"]["mask"] == "FULL" and not result.context["strict"]["external"]
    assert len(result.context["holdout"]["settings"]) == 24
    assert result.context["entries"].paginator.count == 60
    assert result.context["strict"]["margins"] == [1.0] * 60
    assert list(parent.parts.values_list("sha", flat=True)) == before
    original = reverse("projects:vote_job", args=[project.uuid, parent.uuid])
    assert link in c.get(original).content.decode()
    assert "не проводилась" not in c.get(original).content.decode()
    from .test_vote_export import reopen, report_url

    book = reopen(c, child)
    assert dict(book["Паспорт"].values)["Родительский запуск"] == str(parent.uuid)
    assert dict(book["Итог"].values)["Вывод"] == "Внутренней номинации нет. Сохранён FULL."
    assert book["Допуск CM"].max_row == len(result.context["strict"]["internal"]) + 1
    assert book["Отложенные пары"].max_row == len(result.context["holdout"]["comparisons"]) + 1
    assert "Границы CM" not in book.sheetnames
    assert book["Метрики"].max_row == 4 and book["УИК"].max_row == 61
    book.close()
    child.parts.filter(phase="strict").update(phase="proposal")
    assert c.get(link).status_code == 409
    assert c.get(report_url(child)).status_code == 409


def test_legacy_research_details():
    from apps.reports.vote_results import research_details

    saved = dict(mask="FULL", k=2, q=0.25, c10=0.8, sil=0.6, dim=13)
    current = dict(mask="3.4", dim=1)
    parts = dict(tree=dict(bank=[current, saved], full={}, chosen=current))
    assert research_details(parts, []) == dict(original=saved, selected=current)
    parts["tree"]["full"]["scores"] = dict(q=0.125)
    assert research_details(parts, [])["original"]["q"] == 0.125
    assert saved["q"] == 0.25


def test_position_effects():
    from apps.reports.vote_results import research_details

    names = ["А" * 140, "Б", "В", "Г"]
    original = dict(q=0.07, mask="FULL")
    single = dict(operation="omit_one", weak=False)
    operations = [
        dict(single, indices=[0], weak=True, harm=[0.007, 0.02, 0.02]),
        dict(single, indices=[1], harm=[0.0071, -0.02, 0.03]),
        dict(single, indices=[2], harm=[-0.01, 0, 0]),
        dict(single, indices=[3], harm=[0.001, 0.03, -0.05]),
        dict(operation="omit_pair"),
    ]
    proposal = dict(candidates=[original], chosen=original, operations=operations)
    rows = research_details(dict(proposal=proposal), names)["singles"]
    assert [row["name"] for row in rows] == names
    assert [row["role"] for row in rows] == [
        "Кандидат на избыточность по форме",
        "Информативна по Q95, силуэту",
        "Исключение улучшает отдельные метрики",
        "Информативна по C10",
    ]


def test_parallel_worker_matches_serial(version, analyst):
    from scripts.t32.evidence import fingerprint

    from apps.analytics.local_worker import run_next
    from apps.analytics.vote_jobs import read_part

    def execute(parallel):
        job = submit(version, analyst, uuid4(), "president")
        assert run_next(parallel_replays=parallel)
        job.refresh_from_db()
        assert job.state == State.DONE, job.error
        parts = {p.phase: read_part(p)["content"] for p in job.parts.all()}
        assert parts["proposal"]["applied"] == "FULL"
        return fingerprint(parts)

    assert execute(True) == execute(False)


@pytest.mark.parametrize("args,expected", [([], False), (["--parallel-replays"], True)])
def test_worker_parallel_switch(args, expected, tmp_path, monkeypatch):
    from unittest.mock import Mock

    from django.core.management import call_command

    from apps.analytics.management.commands import vote_worker

    run = Mock(return_value=False)
    monkeypatch.setattr(vote_worker, "run_next", run)
    monkeypatch.setattr(vote_worker, "recover", lambda: None)
    monkeypatch.setattr(vote_worker, "close_old_connections", lambda: None)
    monkeypatch.setattr(
        vote_worker.settings,
        "DATABASES",
        {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": str(tmp_path / "test.sqlite3")}},
    )
    call_command("vote_worker", "--once", *args)
    run.assert_called_once_with(parallel_replays=expected)
