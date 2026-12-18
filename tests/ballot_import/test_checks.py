from io import BytesIO
from uuid import uuid4

import pytest
from django.urls import reverse
from openpyxl import load_workbook

from apps.analytics.local_worker import run_next
from apps.analytics.vote_jobs import State, submit
from apps.datasets.models import VoteVersion

from .test_vote_export import report_url
from .test_wizard import form, upload


def primary(page, analyst, width):
    c, url = page
    header = "УИК;" + ";".join(f"Голоса | Партия {i}" for i in range(width)) + "\n"
    body = "".join(
        f"{i:04d}" + (";1" * width if width == 14 else ";100;0;0;0" if i % 2 else ";0;100;0;0") + "\n"
        for i in range(60)
    )
    branch = "duma" if width == 14 else "president"
    data = dict(form(upload(page, (header + body).encode())), branch=branch)
    proof = c.post(url, data).context["save_proof"]
    c.post(url, {**data, "action": "save", "save_proof": proof})
    v = VoteVersion.objects.get()
    job = submit(v, analyst, uuid4(), branch)
    assert run_next()
    job.refresh_from_db()
    assert job.state == State.DONE
    return job


@pytest.mark.parametrize("width", [4, 14])
def test_checks(page, project, analyst, width):
    c, _ = page
    job = primary(page, analyst, width)
    old = list(job.parts.values_list("sha", flat=True))
    start = reverse("projects:vote_start", args=[project.uuid, job.version.uuid])
    home = reverse("projects:vote_job", args=[project.uuid, job.uuid])
    assert len(c.get(home).context["actions"]) == (1 if width == 4 else 3)
    if width == 14:
        body = c.get(home).content.decode()
        assert "Нет осей" in body and "Сокращения нет" in body and "Эффект исключения" not in body
    if width == 4:
        with pytest.raises(ValueError):
            submit(job.version, analyst, uuid4(), "cf", parent=job)
    for op in ["ha"] if width == 4 else ["ha", "cv", "cf"]:
        params = dict(operation=op, request_id=str(uuid4()), parent=str(job.uuid))
        link = c.post(start, params).url
        assert "Итог не получен" in c.get(link).content.decode()
        assert run_next()
        child = job.version.jobs.first()
        assert child.state == State.DONE, child.error
        assert link in c.get(home).content.decode()
        response = c.get(link)
        diag = response.context["diagnostic"]
        book = load_workbook(BytesIO(c.get(report_url(child)).content))
        if op == "ha":
            assert len(diag["trials"]) == (16 if width == 4 else 24)
            assert book["УИК HA1" if width == 4 else "УИК HA4"].max_row == 61
            if width == 14:
                assert diag["summary"][1]["reliable"] is None
            else:
                assert "не даёт строгого допуска" in response.content.decode()
        else:
            assert book["Ошибки УИК"].max_row == 61 and len(diag["summary"]) == (14 if op == "cf" else 0)
        book.close()
        assert list(job.parts.values_list("sha", flat=True)) == old
