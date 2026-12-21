"""One small server-side technical acceptance case per experimental permission."""

from copy import deepcopy
from io import BytesIO
from uuid import uuid4

import numpy as np
import pytest
from django.urls import reverse
from openpyxl import load_workbook

from apps.analytics.local_worker import run_next
from apps.analytics.saved_models import load_model
from apps.analytics.vote_jobs import State, read_results, submit
from apps.datasets.models import VoteVersion
from ballot.admission import confirm
from ballot.application import apply_model
from ballot.strict import decide
from ballot.widths import NOTICE, budgets

from .test_vote_export import report_url
from .test_wizard import form, upload

CASES = [
    ("president", 5),
    ("duma", 13),
    ("president", 6),
    ("duma", 12),
    ("president", 7),
    ("duma", 11),
    ("president", 8),
    ("duma", 10),
    ("president", 9),
    ("duma", 9),
    ("president", 10),
    ("duma", 8),
    ("president", 11),
    ("duma", 7),
    ("president", 12),
    ("duma", 6),
    ("president", 13),
    ("duma", 5),
    ("president", 14),
]


@pytest.mark.parametrize("branch,m", CASES)
def test_width_b(page, project, analyst, branch, m):
    c, url = page
    x = np.random.default_rng(600 + m).integers(1, 51, size=(60, m))
    x[:30, 0] += 500
    x[30:, 1] += 500
    x[:, -2:] = 0
    header = "УИК;" + ";".join(f"Голоса | Новая {i}" for i in range(m))
    body = "\n".join(";".join(map(str, [i, *row])) for i, row in enumerate(x))
    data = dict(form(upload(page, (header + "\n" + body).encode())), branch=branch, year="2027")
    preview = c.post(url, data)
    assert NOTICE in preview.content.decode()
    data.update(action="save", save_proof=preview.context["save_proof"])
    version_page = c.post(url, data).url
    assert NOTICE in c.get(version_page).content.decode()
    version = VoteVersion.objects.get()

    def run(op, parent=None):
        job = submit(version, analyst, uuid4(), op, parent=parent)
        assert run_next()
        job.refresh_from_db()
        assert job.state == State.DONE, job.error
        html = c.get(reverse("projects:vote_job", args=[project.uuid, job.uuid])).content.decode()
        assert NOTICE in html
        book = load_workbook(BytesIO(c.get(report_url(job)).content))
        assert dict(book["Паспорт"].values)["Область применения"] == NOTICE
        return job, html, book

    job, html, book = run(branch)
    model = load_model(job)
    assert job.request_data["algorithm"] == model["algorithm"]
    job.request_data["algorithm"] = "unknown"
    with pytest.raises(ValueError, match="верс"):
        read_results(job)
    job.refresh_from_db()
    parts = read_results(job)
    names = model["positions"]
    campaign = model["campaign"]

    def apply(mod):
        return apply_model(mod, x[:, ::-1], names[::-1], campaign)

    assert apply(model)["labels"] == model["labels"]
    for bad in [
        dict(model, algorithm="other"),
        dict(model, width=m + 1),
        dict(model, positions=["Другая", *names[1:]]),
        dict(model, campaign=dict(campaign, branch="other")),
        dict(model, blocks=[1, 1]),
        dict(model, campaign=dict(campaign, year=2020)),
    ]:
        with pytest.raises(ValueError):
            apply(bad)
    if branch == "president":
        assert model["mask"] == "FULL" and 'value="verify"' not in html and 'value="holdout"' in html
        assert parts["proposal"]["admission"] == "not_applicable"
        assert {r["dim"] for r in parts["proposal"]["candidates"]} == {*budgets(m), m - 1}
        assert len(parts["proposal"]["operations"]) == m + 12
        with pytest.raises(ValueError, match="CM1"):
            submit(version, analyst, uuid4(), "verify", parent=job)
        with pytest.raises(ValueError, match="CM1"):
            decide(x, names, None)
        with pytest.raises(ValueError, match="CM1"):
            confirm(x, None, {(1, 2): None}, 45)
        assert (
            c.post(
                reverse("projects:vote_start", args=[project.uuid, version.uuid]),
                dict(request_id=uuid4(), operation="verify", parent=job.uuid),
            ).status_code
            == 400
        )
        if m == 5:
            run("ha", job)
            held, _, wb = run("holdout", job)
            assert "Отложенные пары" in wb and "Допуск CM" not in wb
            assert list(read_results(held)) == ["holdout"]
            assert len(read_results(held)["holdout"]["settings"]) == 24
    else:
        bank = parts["tree"]["bank"]
        assert any(row["mask"] == "FULL" for row in bank)
        assert {row["dim"] for row in bank} == {*budgets(m), m - 2, m - 1}
        assert sum("pair_now" in row["sources"] for row in bank) == 6
        assert np.allclose(np.array(apply(model)["reconstructed"]).sum(1), 1)
        assert all(len(z) <= 3 for z in apply(model)["coordinates"])
        for key in ["W", "decoder"]:
            bad = deepcopy(model)
            bad["models"][0][key] = [] if key == "W" else {"5": []}
            with pytest.raises(ValueError):
                apply(bad)
        if any(local["eig"] for local in model["models"]):
            corrupt = deepcopy(model)
            local = next(local for local in corrupt["models"] if local["eig"])
            local["decoder"]["1"] = [[0.0] * m]
            with pytest.raises(ValueError, match="Декодер"):
                apply(corrupt)
        if m == 13:
            ha, _, _ = run("ha", job)
            assert all(row["mask"] == model["mask"] for row in read_results(ha)["ha"]["trials"] if row["v"] == 4)
            run("cf", job)
    applied, _, _ = run("apply", job)
    assert read_results(applied)["apply"]["labels"] == model["labels"]
    comparison = c.get(reverse("projects:vote_compare", args=[project.uuid, job.uuid]), dict(other=applied.uuid))
    assert NOTICE in comparison.content.decode()
