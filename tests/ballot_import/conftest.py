import pytest
from django.urls import reverse


@pytest.fixture
def page(client, project, analyst):
    client.force_login(analyst)
    return client, reverse("projects:votes", args=[project.uuid])


@pytest.fixture
def saved(page):
    from .test_wizard import form, upload

    c, url = page
    data = form(upload(page))
    r = c.post(url, data)
    return {**data, "action": "save", "save_proof": r.context["save_proof"]}


@pytest.fixture
def version(page, saved):
    from apps.datasets.models import VoteVersion

    c, url = page
    c.post(url, saved)
    return VoteVersion.objects.get()
