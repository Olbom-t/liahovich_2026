from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import Workbook


def upload(page, content=None, name="a.csv"):
    c, url = page
    if content is None:
        content = c.get(reverse("projects:votes_sample", args=["csv"])).content
    return c.post(url, {"action": "upload", "file": SimpleUploadedFile(name, content)})


def form(r):
    data = dict(
        action="check",
        branch="president",
        campaign="Тест",
        year="2026",
        region="Район",
        token=r.context["token"],
        header=r.context["header"],
    )
    t = r.context["table"]
    data.update(encoding=t.encoding, separator=t.separator, sheet=t.sheet)
    for col in r.context["cols"]:
        for field in ("role", "name", "order"):
            data[field + str(col["index"])] = col[field]
    return data


def test_csv(page, viewer):
    c, url = page
    assert c.get(url).status_code == 200
    data = form(upload(page))
    assert data["role1"] == "vote" and data["name1"] == "А"
    assert c.post(url, {**data, "role2": ["vote", "skip"]}).context["problem"]
    r = c.post(url, {**data, "order2": "1"})
    assert r.context["problem"] and form(r)["order2"] == "1"
    assert c.post(url, data).context["mapping"].precinct == 0
    upload(page)
    assert "заменён" in c.post(url, data).context["problem"]
    c.force_login(viewer)
    assert c.post(url, data).status_code in (403, 404)


def test_custom(page):
    c, url = page
    book = Workbook()
    ws = book.create_sheet("Лист 2")
    ws.append(["Дополнительно"])
    ws.append(["Код", "Б", "А", "Голоса | %", "В", "Г"])
    for i in range(60):
        ws.append([str(i), 2, 1, 25, 3, 4])
    b = BytesIO()
    book.save(b)
    r = upload(page, b.getvalue(), "f.xlsx")
    assert "Лист 2" in r.context["sheets"]
    r = c.post(url, dict(action="read", token=r.context["token"], sheet="Лист 2", header=2))
    data = form(r)
    assert data["role3"] == "skip"
    data["role0"] = "id"
    for order, i in enumerate((2, 1, 4, 5), 1):
        data[f"role{i}"] = "vote"
        data[f"order{i}"] = order
    r = c.post(url, data)
    assert r.context["mapping"].votes == ((2, "А"), (1, "Б"), (4, "В"), (5, "Г"))
    assert r.context["report"].accepted[0].counts == (1, 2, 3, 4)
    assert r.context["report"].eligible


def test_replace(page):
    c, url = page
    raw = c.get(reverse("projects:votes_sample", args=["csv"])).content
    bad = raw.replace(b"0001;", b"0001;0.").replace(b"0002;", b"0002;0.")
    r = c.post(url, form(upload(page, bad)))
    report = r.context["report"]
    assert report.errors == 2 and report.source == 80 and not report.eligible
    assert (report.issues[0].line, report.issues[0].column) == (2, 2)
    assert "Дробная запись" in r.content.decode()
    assert 'value="control"' not in r.content.decode()
    r = c.post(url, form(upload(page)))
    assert r.context["report"].eligible and len(r.context["report"].accepted) == 80
    assert "Данные прошли проверку" in r.content.decode()
    assert not c.get(url).context.get("report")


def test_paging(page):
    c, url = page
    raw = ("УИК;Голоса | А;Голоса | Б\n" + "а;0;\n" * 70).encode()
    data = form(upload(page, raw))
    r = c.post(url, {**data, "page": 2})
    assert r.context["events"][0].line == 52 and r.context["report"].errors == 70


def test_control_gate(page):
    c, url = page
    data = form(upload(page))
    r = c.post(url, data)
    proof = r.context["proof"]
    assert "Рассчитать полный контроль" in r.content.decode()
    stale = c.post(url, {**data, "action": "control", "proof": proof, "region": "Другой"})
    assert stale.context["problem"] and not stale.context.get("result")
    r = c.post(url, {**data, "branch": "duma", "action": "control", "proof": proof})
    assert not r.context.get("result") and not r.context.get("proof")
    r = c.post(url, {**data, "action": "control", "proof": proof})
    assert len(r.context["assignments"]) == 80
    assert "Полный профиль" in r.content.decode()
    assert len(r.context["result"].grid) == 20


@pytest.mark.parametrize("size,total,expected", [(385, 12, "384"), (60, 10**9, "генератора")])
def test_control_size(page, size, total, expected):
    c, url = page
    header = "УИК;Голоса | А;Голоса | Б;Голоса | В;Голоса | Г\n"
    body = "".join(f"{i};{total - 3};1;1;1\n" for i in range(size))
    r = c.post(url, form(upload(page, (header + body).encode())))
    assert r.context["report"].eligible and len(r.context["report"].accepted) == size
    assert expected in r.context["unavailable"] and not r.context.get("proof")


def test_duma_import(page):
    c, url = page
    header = "УИК;" + ";".join(f"Голоса | Партия {i}" for i in range(14)) + "\n"
    body = "".join(str(i) + ";1" * 14 + "\n" for i in range(60))
    r = c.post(url, {**form(upload(page, (header + body).encode())), "branch": "duma"})
    assert r.context["report"].eligible and not r.context.get("proof")
    assert "думской ветви" in r.context["unavailable"]
