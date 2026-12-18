import csv
from io import BytesIO, StringIO

from django.urls import reverse
from openpyxl import load_workbook

from ballot.schema import Campaign, Mapping, Precinct


def test_examples_match(client, analyst):
    client.force_login(analyst)
    data = client.get(reverse("projects:votes_sample", args=["csv"])).content
    rows = list(csv.reader(StringIO(data.decode("utf-8-sig")), delimiter=";"))
    xlsx = client.get(reverse("projects:votes_sample", args=["xlsx"])).content
    assert rows == [list(map(str, row)) for row in load_workbook(BytesIO(xlsx)).active.values]
    assert len(rows) == 81 and rows[1][0] == "0001"
    assert all(sum(map(int, row[1:-1])) == int(row[-1]) for row in rows[1:])
    assert Campaign("president", "Выборы", 2030, "Район").year == 2030
    assert Mapping(0, ((1, "Новое имя"),)).votes[0][1] == "Новое имя"
    assert Precinct(2, "0001", (1, 2)).key("v1") == ("v1", 2)
