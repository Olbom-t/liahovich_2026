import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from apps.datasets.ballot_views import drafts
from apps.datasets.models import Dataset, VoteVersion
from apps.datasets.versions import verified

from .test_wizard import form, upload


def test_reopen(page, saved, viewer, project):
    c, url = page
    assert c.post(url, {**saved, "region": "Другой"}).context["problem"]
    assert VoteVersion.objects.count() == 0
    link = c.post(url, saved).url
    v = VoteVersion.objects.get()
    assert c.post(url, saved).url != link
    draft = form(upload(page))
    draft["name1"] = "Изменено"
    proof = c.post(url, draft).context["save_proof"]
    c.post(url, {**draft, "save_proof": proof, "action": "save"})
    assert VoteVersion.objects.first().input_sha != v.input_sha
    drafts.clear()
    r = c.get(link)
    assert r.context["data"] == verified(v)
    assert r.context["report"]["accepted"][0] == dict(
        label="0001", counts=v.snapshot["report"]["accepted"][0]["counts"], line=2
    )
    assert r.context["mapping"]["votes"][0] == [1, "А"]
    assert v.source_sha in r.content.decode()
    assert link in c.get(reverse("projects:vote_versions", args=[project.uuid])).content.decode()
    assert not Dataset.objects.exists()
    with pytest.raises(ValidationError):
        v.save()
    VoteVersion.objects.filter(pk=v.pk).update(input_sha="0" * 64)
    assert c.get(link).status_code == 409
    c.force_login(viewer)
    assert c.get(link).status_code == 404


def test_rollback(page, saved, monkeypatch):
    def fail(_):
        raise ValueError("сбой")

    monkeypatch.setattr("apps.datasets.versions.verified", fail)
    c, url = page
    assert c.post(url, saved).context["problem"]
    assert not VoteVersion.objects.exists()
