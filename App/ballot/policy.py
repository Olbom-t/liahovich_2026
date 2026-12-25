"""Campaign identity never depends on which calculation was requested."""

from ballot.schema import BRANCHES
from ballot.widths import EXPERIMENTAL, NOTICE, supported

SCHEMA = "votes-v2"
POLICY = "campaign-policy/1"
KINDS = {**BRANCHES, "governor": "Выборы губернатора", "legislature": "Законодательное собрание · списки"}
SECTIONS = {"president": "candidate", "governor": "candidate", "duma": "list", "legislature": "list"}
PROCEDURES = {"president": "I · 12.0-D", "duma": "II · дерево Хеллингера и G3"}
TEST_NOTICE = "Только техническая проверка на синтетических данных. Применимость к реальным выборам не подтверждена."
TEST_ROUTES = {
    "governor": {3: ("president",), 4: ("president",)},
    "legislature": {14: ("duma",), 15: ("duma",)},
}
for routes in TEST_ROUTES.values():
    for width in (5, 6, 7, 8):
        routes[width] = ("president", "duma")


def election(campaign):
    # votes-v1 used the same field for both concepts.
    return campaign["kind"] if "kind" in campaign else campaign["branch"]


def routes_for(campaign, m, technical=False):
    kind = election(campaign)
    if "kind" in campaign and (
        "branch" in campaign
        or campaign.get("section") != SECTIONS.get(kind)
        or campaign.get("marks") != 1
        or not campaign.get("round")
        or not campaign.get("district")
    ):
        return ()
    if technical:
        return TEST_ROUTES.get(kind, {}).get(m, ())
    return (kind,) if supported(kind, m) else ()


def routes(data):
    return routes_for(data["campaign"], len(data["mapping"]["votes"]), data.get("technical", False))


def procedure(data, spec):
    return spec.get("procedure") if data["schema"] == SCHEMA else data["campaign"]["branch"]


def notice(data, branch):
    if data.get("technical"):
        return TEST_NOTICE
    return NOTICE if len(data["mapping"]["votes"]) in EXPERIMENTAL.get(branch, ()) else ""


def cm_allowed(data, branch):
    return (
        branch == "president"
        and election(data["campaign"]) == "president"
        and len(data["mapping"]["votes"]) == 4
        and not data.get("technical")
    )
