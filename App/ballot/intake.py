"""Declared ballot width and units are independent of the selected column count."""

import re
from collections import Counter

from ballot.schema import Mapping
from ballot.validation import check_map, number

PERCENT = re.compile(r"%|процент|percent|доля", re.I)
SERVICE = re.compile(
    r"\bявк(?:а|и|у|е|ой)\b|выдан|недействительн|зарегистрирован|бюллетеней в|включ[её]нн|участи[ея] в голосовании|turnout|invalid|явивш|участвова|принявш|число избирателей|выборщик|зарегистр|registered voters|ballots cast",
    re.I,
)


def ballot_map(cols, post):
    """The source is an attestation, not a claim of independent verification by the program."""

    def value(key):
        if len(post.getlist(key)) > 1:
            raise ValueError("Повтор параметра формы. Откройте таблицу заново.")
        return post.get(key, "").strip()

    expected = value("expected")
    if not re.fullmatch(r"[2-9]|1[0-5]", expected):
        raise ValueError("Укажите фактическое число позиций по источнику (2–15).")
    width = int(expected)
    source = value("evidence")
    if value("complete") != "yes" or not 1 <= len(source) <= 300:
        raise ValueError("Подтвердите полный список позиций и укажите источник проверки.")
    ids, totals, votes = [], [], {}
    for c in cols:
        i = c["index"]
        role = value(f"role{i}")
        if role not in ("id", "total", "vote", "skip"):
            raise ValueError(f"Столбец {i + 1}. Выберите роль.")
        if role in ("vote", "total") and (PERCENT.search(c["header"]) or SERVICE.search(c["header"])):
            raise ValueError(f"Столбец {i + 1}. Проценты, явка и служебные поля не являются счётчиками позиций.")
        if role == "id":
            ids.append(i)
        elif role == "total":
            totals.append(i)
        elif role == "vote":
            pos = value(f"order{i}")
            if not re.fullmatch(r"[1-9]|1[0-5]", pos) or int(pos) > width or int(pos) in votes:
                raise ValueError(f"Столбец {i + 1}. Проверьте порядок и повторы позиций.")
            votes[int(pos)] = (i, value(f"name{i}"))
    if len(ids) > 1 or len(totals) > 1:
        raise ValueError("Допустимы один идентификатор УИК и один контрольный итог.")
    if not ids and value("anonymous") != "yes":
        raise ValueError("Подтвердите уникальность строк для внутренних обозначений УИК.")
    if totals and value("trusted") != "yes":
        raise ValueError("Подтвердите, что итог равен сумме голосов именно за все позиции этого бюллетеня.")
    missing = value("missing")
    if missing and (not totals or not re.fullmatch(r"[1-9]|1[0-5]", missing) or int(missing) > width):
        raise ValueError("Для восстановления укажите одну позицию и достоверный итог.")
    recover = int(missing) if missing else None
    absent = set(range(1, width + 1)) - votes.keys()
    if absent:
        if absent != {recover}:
            raise ValueError(
                "Неполный состав. Сверьте число и порядок позиций. Без точного итога восстановление невозможно."
            )
        votes[recover] = (None, value("missing_name"))
    conditional = tuple(
        j for j, (_, name) in sorted(votes.items()) if not name or re.fullmatch(r"позиция\s+\d+", name, re.I)
    )
    raw_lines = value("summaries")
    if raw_lines and not re.fullmatch(r"[0-9]{1,5}(?:[,\s]+[0-9]{1,5})*", raw_lines):
        raise ValueError("Укажите номера итоговых строк через запятую.")
    summaries = tuple(sorted({int(v) for v in re.findall("[0-9]+", raw_lines)}))
    mapping = Mapping(
        ids[0] if ids else None,
        tuple((i, name or f"Позиция {j}") for j, (i, name) in sorted(votes.items())),
        totals[0] if totals else None,
        width,
        source,
        recover,
        conditional,
        summaries,
    )
    check_map(mapping, len(cols))
    return mapping


def percent_status(texts, total):
    """Round half up to each printed decimal place. Bounds are exact integers."""
    if total < 1:
        raise ValueError("Нужен положительный итог.")
    limits = []
    for text in texts:
        match = re.fullmatch(r"([0-9]{1,3})(?:[.,]([0-9]{1,10}))?\s*%?", text.strip())
        if not match:
            raise ValueError("Проверьте проценты и их точность.")
        decimals = match[2] or ""
        scale = 10 ** len(decimals)
        p = int(match[1] + decimals)
        if p > 100 * scale:
            raise ValueError("Процент превышает 100.")
        divisor = 200 * scale
        lo = max(0, ((2 * p - 1) * total + divisor - 1) // divisor)
        hi = min(total, ((2 * p + 1) * total - 1) // divisor)
        limits.append((lo, hi))
    lower = sum(a for a, _ in limits)
    upper = sum(b for _, b in limits)
    if any(a > b for a, b in limits) or not lower <= total <= upper:
        return "Несовместимо"
    if all(max(a, total - upper + b) == min(b, total - lower + a) for a, b in limits):
        return "Однозначно"
    return "Несколько решений"


def audit_percent(table, cols, post):
    pct = [c["index"] for c in cols if c["role"] == "percent"]
    totals = [c["index"] for c in cols if c["role"] == "total"]
    if not 2 <= len(pct) <= 15 or str(len(pct)) != post.get("expected"):
        raise ValueError("Для аудита задайте роль «Проценты» для каждой позиции и укажите их число.")
    if len(totals) != 1 or post.get("trusted") != "yes" or post.get("rounding") != "yes":
        raise ValueError("Для оценки однозначности нужны проверенный итог и подтверждённое правило округления.")
    header = table.headers[totals[0]]
    if PERCENT.search(header) or SERVICE.search(header):
        raise ValueError("Для аудита нужен итог голосов за позиции.")
    counts = Counter()
    for _line, row in table.rows:
        try:
            status = percent_status([row[j] for j in pct], number(row[totals[0]]))
        except ValueError:
            status = "Не определено"
        counts[status] += 1
    return dict(counts)
