from types import SimpleNamespace
from uuid import uuid4

from django.urls import reverse

from apps.analytics.local_worker import run_next
from apps.analytics.vote_jobs import State, cancel, submit
from apps.reports.compare_votes import compare


def test_incompatible():
    a = dict(labels=[0, 0, 1, 1], campaign="a", positions=["A", "B"], sha="1", job=SimpleNamespace(state=State.DONE))
    assert compare(a, dict(a, labels=[7, 7, 3, 3]))["ari"] == 1
    assert "нет" in compare(a, dict(a, sha="2", labels=[1, 1]))["reason"].lower()
    assert "Кампания" in compare(a, dict(a, campaign="b"))["reason"]
    assert "CV" in compare(a, {k: v for k, v in a.items() if k != "labels"})["reason"]


def test_pair(page, version, analyst):
    c, _ = page
    first = submit(version, analyst, uuid4())
    assert run_next()
    second = submit(version, analyst, uuid4())
    url = reverse("projects:vote_compare", args=[version.project.uuid, first.uuid])
    assert c.get(url).status_code == 200
    assert run_next()
    result = c.get(url, {"other": second.uuid})
    assert result.context["ari"] == 1 and all(v == 0 for k, v in result.context["delta"])
    stopped = submit(version, analyst, uuid4())
    cancel(stopped.pk)
    assert "не завершён" in c.get(url, {"other": stopped.uuid}).context["reason"]
