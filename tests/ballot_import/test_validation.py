import pytest

from ballot.schema import Mapping
from ballot.tables import Table
from ballot.validation import MAX_TOTAL, validate

M = Mapping(0, ((1, "a"), (2, "b"), (3, "c"), (4, "d")), 5)


def check(*extra, n=60, m=M):
    rows = [(i + 2, (str(i), "0", "1", "2", "3", "6")) for i in range(n)]
    return validate(Table(tuple("abcdef"), tuple(rows + list(extra)), 1), m, "president")


@pytest.mark.parametrize("n,ok", [(59, False), (60, True), (5000, True), (5001, False)])
def test_size(n, ok):
    assert check(n=n).eligible is ok


@pytest.mark.parametrize(
    "s,msg",
    [
        ("", "Пропуск"),
        ("1.2", "Дробная"),
        ("-1", "Отрицательное"),
        ("a", "Не число"),
        ("=0", "Формула"),
        ("9" * 4000, "предел"),
    ],
)
def test_bad(s, msg):
    r = check((345, ("X", s, "1", "2", "3", "6")))
    assert r.errors == 1 and not r.valid and msg in r.issues[0].reason
    assert (r.issues[0].line, r.issues[0].column, r.issues[0].value) == (345, 2, s)


def test_bounds():
    v = str(MAX_TOTAL)
    r = check(
        (99, ("1", v, "0", "0", "0", v)),
        (100, ("X", v, "1", "0", "0", v)),
        (101, ("Y", "0", "0", "0", "0", "0")),
        (102, ("",) * 6),
        (103, ("Z", "1", "1", "1", "0", "")),
    )
    assert len(r.accepted) == 61 and r.excluded == 2 and r.errors == 2 and r.source == 65
    assert r.accepted[-1].line == 99 and r.issues[-1].level == "Внимание"
    assert any("Сумма голосов" in i.reason for i in r.issues)
    assert any("в итоге" in i.reason for i in r.issues)
    assert any(str(MAX_TOTAL + 1) == i.value for i in r.issues)


def test_keys_and_profiles():
    assert check().eligible
    assert check((99, ("1", "0", "1", "2", "3", "6"))).errors == 2
    assert check((2, ("other", "0", "1", "2", "3", "6"))).errors == 2
    rows = sorted(check().accepted, key=lambda x: x.label)
    assert rows[2].key("v1") == ("v1", 12) and rows[2].key("v2") != rows[2].key("v1")


def test_map():
    for m in (Mapping(1, M.votes), Mapping(0, ((1, "a"), (2, "A"))), Mapping(0, ((1, "a"),)), Mapping(0, M.votes, 6)):
        with pytest.raises(ValueError):
            check(m=m)
    r = check(m=Mapping(0, M.votes[:2]))
    assert r.valid and not r.eligible
