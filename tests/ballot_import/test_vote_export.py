from io import BytesIO
from uuid import uuid4

import pytest
from django.urls import reverse
from openpyxl import load_workbook

from apps.analytics.local_worker import run_next
from apps.analytics.vote_jobs import submit
from apps.datasets.models import VoteVersion
from apps.projects.models import ProjectMembership

from .test_wizard import form, upload


def report_url(job):
    return reverse("projects:vote_xlsx", args=[job.version.project.uuid, job.uuid])


def reopen(client, job):
    response = client.get(report_url(job))
    assert response.status_code == 200 and str(job.uuid) in response["Content-Disposition"]
    assert "no-store" in response["Cache-Control"]
    book = load_workbook(BytesIO(response.content), data_only=False)
    assert not any(c.data_type in ("f", "e") for sheet in book for row in sheet for c in row)
    info = dict(book["Паспорт"].values)
    assert info["Версия данных"] == str(job.version.uuid) and info["Запуск"] == str(job.uuid)
    assert info["SHA-256 снимка"] == job.version.input_sha
    assert book["УИК"].max_row == 1 + info["Принято"]
    return book


def test_literal_text_and_keys(page, project, analyst, viewer):
    c, url = page
    raw = c.get(reverse("projects:votes_sample", args=["csv"])).content
    raw = raw.replace(b"0002;", b"+19;").replace(b"0003;", b"@SUM(1);").replace(b"0004;", b"-01;")
    raw += b"0081;0;0;0;0;0\r\n"
    data = dict(form(upload(page, raw)), campaign="=1+2", name1="#N/A")
    proof = c.post(url, data).context["save_proof"]
    c.post(url, {**data, "action": "save", "save_proof": proof})
    version = VoteVersion.objects.get()
    job = submit(version, analyst, uuid4())
    assert c.get(report_url(job)).status_code == 409
    assert run_next()
    book = reopen(c, job)
    assert book["Итог"]["B2"].value == "=1+2" and book["Итог"]["B2"].data_type == "s"
    assert book["Состав"]["G2"].value == "#N/A"
    assert [r.value for r in book["УИК"]["C"][1:5]] == ["0001", "+19", "@SUM(1)", "-01"]
    assert book["Проверка"]["A2"].value == "Исключено" and book["Проверка"]["B2"].value == 82
    assert dict(book["Паспорт"].values)["Исключено"] == 1
    assert book["Группы"]["H2"].number_format.endswith("%")
    for group in list(book["Группы"].values)[1:]:
        assert sum(group[7:]) == pytest.approx(1.0)
    book.close()
    c.force_login(viewer)
    assert c.get(report_url(job)).status_code == 404
    ProjectMembership.objects.create(project=project, user=viewer, role=ProjectMembership.Role.VIEWER)
    assert c.get(report_url(job)).status_code == 403
    c.force_login(analyst)
    job.parts.update(sha="0" * 64)
    assert c.get(report_url(job)).status_code == 409


def test_full_export_uses_chart_snapshot(page, version, analyst):
    c, _ = page
    job = submit(version, analyst, uuid4(), "president")
    assert run_next()
    page_url = reverse("projects:vote_job", args=[version.project.uuid, job.uuid])
    result = c.get(page_url, {"q": "0001"})
    assert result.context["entries"].paginator.count == 1 and report_url(job) in result.content.decode()
    assert "vote-charts.js" in result.content.decode()
    chart = result.context["chart"]
    book = reopen(c, job)
    rows = list(book["УИК"].values)[1:]
    assert len(rows) == 80
    assert [r[3] - 1 for r in rows] == result.context["result"]["labels"]
    assert [r[7] - 1 for r in rows] == result.context["proposal"]["labels"]
    assert [r[2] for r in rows] == [r["label"] for r in version.snapshot["report"]["accepted"]]
    groups = list(book["Группы"].values)[1:]
    assert [g[1] for g in groups] == chart["sizes"]
    for row, means in zip(groups, chart["means"], strict=True):
        assert row[7:] == pytest.approx(means, abs=1e-12)
    assert book["Метрики"]["E2"].value == pytest.approx(result.context["result"]["chosen"]["q"])
    assert dict(book["Итог"].values)["Рабочий состав"] == "FULL"
    assert dict(book["Итог"].values)["Практическое предложение"] == "1.8"
    assert book["Ранжирование"].max_row == 9
    book.close()
