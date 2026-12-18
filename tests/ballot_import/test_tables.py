from io import BytesIO

import pytest
from openpyxl import Workbook

from ballot.tables import TableError, read_table


@pytest.mark.parametrize("enc", ["cp1251", "utf-8-sig"])
def test_csv(enc):
    raw = 'Тема\nУИК;А;А;\n001;"текст\nещё";1;4\n\n002;1;2;3'.encode(enc)
    t = read_table("голоса.CSV", raw, header=2)
    assert t.headers == ("УИК", "А", "А", "")
    assert [r[0] for r in t.rows] == [3, 5, 6]
    assert t.rows[0][1][0] == "001"
    assert t.encoding == enc and t.separator == ";"


def test_excel():
    b = Workbook()
    w = b.create_sheet("Участки")
    w.append(["Инструкция"])
    w.append(["УИК", None, "А", "А"])
    w.append([1, "=1+1", 2, 3])
    w["A3"].number_format = "0000"
    out = BytesIO()
    b.save(out)
    t = read_table("x.xlsx", out.getvalue(), header=2, sheet="Участки")
    assert t.rows == ((3, ("0001", "=1+1", "2", "3")),)
    assert t.headers == ("УИК", "", "А", "А")
    assert len(t.sheets) == 2


@pytest.mark.parametrize(
    ("name", "raw"), [("a.csv", b""), ("a.csv", b'"bad'), ("b.xlsx", b"PKbad"), ("c.xls", b"x"), ("x.csv", b";" * 160)]
)
def test_bad_files(name, raw):
    with pytest.raises(TableError):
        read_table(name, raw)
