from io import BytesIO
from uuid import uuid4

import numpy as np
import pytest
from django.urls import reverse
from openpyxl import load_workbook

from apps.analytics.local_worker import run_next
from apps.analytics.saved_models import checked_model, load_model, model_spec
from apps.analytics.vote_jobs import State
from apps.datasets.models import VoteVersion
from apps.datasets.versions import digest
from ballot.application import SCHEMA, apply_model, nearest

from .test_checks import primary
from .test_vote_export import report_url
from .test_wizard import form, upload


def test_order_ties_and_denominator():
    source = dict(branch="president", year=2024)
    model = dict(
        schema=SCHEMA,
        positions=list("abcd"),
        campaign=source,
        blocks=[1, 2],
        centers=[0, 1],
        medoids=[[4, 2, 2, 2], [4, 2, 2, 2]],
        labels=[0, 1],
        mask="1.2",
        k=2,
    )
    x = [[2, 2, 2, 4]] * 2
    assert apply_model(model, x, list("dcba"), source)["labels"] == [0, 0]
    assert apply_model(model, x, list("dcba"), source, training=True)["labels"] == [0, 1]
    assert nearest([[2, 1, 7, 0]], [[4, 2, 4, 0], [2, 1, 0, 7]], [1, 2]) == [1]
    for row in ([2, 2, 4], [2, 2, 2, 4, 9]):
        with pytest.raises(ValueError, match="столбцов"):
            apply_model(model, [row], list("abcd"), source)
    for names in ("abc", "abce", "abca"):
        with pytest.raises(ValueError):
            apply_model(model, x, list(names), source)
    with pytest.raises(ValueError):
        apply_model(model, x, list("abcd"), dict(source, year=2025))


@pytest.mark.parametrize("width", [4, 14])
def test_apply(page, project, analyst, viewer, width):
    c, url = page
    job = primary(page, analyst, width)
    model = load_model(job)
    before = digest(model)
    data = job.version.snapshot
    x = [r["counts"] for r in data["report"]["accepted"]]
    result = apply_model(model, x, model["positions"], model["campaign"], training=True)
    assert result["labels"] == model["labels"]
    if width == 14:
        assert result["coordinates"] == [[]] * 60
        with pytest.raises(ValueError):
            apply_model(dict(model, models=[]), x, model["positions"], model["campaign"])
    else:
        assert model["mask"] == "FULL"
    header = "УИК;" + ";".join(f"Голоса | Партия {i}" for i in reversed(range(width))) + "\n"
    body = "0001" + ";2" * width + "\n"
    fields = dict(form(upload(page, (header + body).encode())), branch=model["campaign"]["branch"])
    proof = c.post(url, fields).context["save_proof"]
    c.post(url, {**fields, "action": "save", "save_proof": proof})
    v = VoteVersion.objects.first()
    assert not v.snapshot["report"]["eligible"]
    detail = reverse("projects:vote_version", args=[project.uuid, v.uuid])
    assert "Обучение недоступно" in c.get(detail).content.decode()
    original_project = v.project_id
    v.project_id = -1
    with pytest.raises(ValueError, match="проекта"):
        model_spec(job, v)
    v.project_id = original_project
    link = reverse("projects:vote_apply", args=[project.uuid, job.uuid])
    assert c.get(link).status_code == 200
    params = dict(target=v.uuid, request_id=uuid4(), confirm="yes")
    assert c.post(link, dict(params, confirm="")).status_code == 409
    assert not v.jobs.exists()
    target = c.post(link, params).url
    assert run_next()
    child = v.jobs.get()
    assert child.state == State.DONE, child.error
    result = c.get(target).context["applied"]
    assert result["order"] == list(reversed(range(width)))
    assert not result["training"] and "reliable" not in result and len(result["labels"]) == 1
    assert before == digest(load_model(job)) == digest(checked_model(child))
    book = load_workbook(BytesIO(c.get(report_url(child)).content))
    assert book["УИК"]["B2"].value == "0001"
    book.close()
    child.request_data["model_schema"] = "unknown"
    with pytest.raises(ValueError):
        checked_model(child)
    job.parts.update(sha="0" * 64)
    assert c.get(target).status_code == 409
    c.force_login(viewer)
    assert c.get(link).status_code == 404


def test_g3_new_rows():
    from ballot.coordinates import dictionary
    from ballot.distance import aggregate
    from ballot.tree import tree
    from tests.ballot_core.test_ha import case

    _, x, names, parts = case(20)
    blocks = parts["tree"]["blocks"]
    y, nodes = tree(aggregate(x[:-5], blocks)[0])
    model = dict(
        schema=SCHEMA,
        positions=names,
        campaign=dict(branch="duma"),
        blocks=blocks,
        labels=y.tolist(),
        nodes=nodes,
        k=int(y.max() + 1),
        mask=parts["tree"]["mask"],
        sizes=np.bincount(y),
    )
    saved = dictionary(x[:-5], model)
    model["models"] = saved["models"]
    fitted = apply_model(model, x[:-5], names, model["campaign"], training=True)
    for a, b in zip(saved["coordinates"], fitted["coordinates"], strict=True):
        np.testing.assert_allclose(a, b)
    hold = apply_model(model, x[-5:], names, model["campaign"])
    np.testing.assert_allclose(np.sum(hold["reconstructed"], axis=1), 1)
    with pytest.raises(ValueError):
        apply_model(model, x[-5:], names[:-1] + ["unknown"], model["campaign"])
