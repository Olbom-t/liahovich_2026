"""Conservative suggestions. Never infer the actual ballot width or a missing vote."""

import re
from collections import Counter

from ballot.intake import PERCENT, SERVICE

IDENTIFIERS = {
    "уик",
    "участок",
    "uik",
    "precinct",
    "polling station",
    "код уик",
    "уик номер",
    "номер уик",
    "номер участка",
    "id уик",
    "номер избирательного участка",
    "избирательный участок",
    "uik id",
    "precinct id",
}
TOTALS = {
    "итого",
    "итого голосов",
    "сумма голосов",
    "всего голосов",
    "действительные голоса",
    "действительных голосов",
    "число действительных голосов",
    "valid votes",
    "total votes",
    "всего действительных голосов",
}
META = {
    "тик",
    "tik",
    "регион",
    "region",
    "территория",
    "адрес",
    "округ",
    "source line",
    "комментарий",
    "наименование тик",
    "год",
}
VOTES = {
    "голоса",
    "голосов",
    "число голосов",
    "количество голосов",
    "голосов за",
    "votes",
    "кандидаты",
    "партии",
    "голоса за кандидатов",
    "голоса за партии",
}
NUMBERED = re.compile(r"^(?:\[([1-9]|1[0-5])\]|([1-9]|1[0-5])[.)])\s*(.+)$")


def key(label):
    return " ".join(re.sub(r"[._№:/#-]+", " ", label.casefold()).split())


def position_type(title):
    if PERCENT.search(title) or SERVICE.search(title):
        return None
    if re.match(r"^(?:\d+[.)]\s*)?(?:(?:всероссийская )?политическая )?партия\b", title, re.I):
        return "duma"
    if re.fullmatch(r"[А-ЯЁ][а-яё-]+ [А-ЯЁ][а-яё-]+ [А-ЯЁ][а-яё-]+(?:ич|на)", title):
        return "president"
    return None


def suggest(header, levels):
    label = header.strip()
    leaf = levels[-1] if levels else label
    if PERCENT.search(label):
        return "skip", label, "Процент или доля"
    if SERVICE.search(label) or key(leaf) in META:
        return "skip", label, "Служебное поле"
    if key(leaf) in IDENTIFIERS:
        return "id", label, "Номер участка"
    if key(leaf) in TOTALS:
        return "total", label, "Сверьте смысл итога"
    prefix, sep, suffix = label.partition("|")
    if sep and key(prefix) in VOTES:
        return "vote", suffix.strip(), "Подпись голосов"
    if len(levels) > 1 and any(key(v) in VOTES for v in levels):
        names = [v for v in levels if key(v) not in VOTES]
        if names:
            return "vote", names[-1], "По заголовку группы"
    marked = re.match(r"^(?:голоса(?: за)?|кандидат|партия|votes?)\s*[:–—-]\s*(.+)$", leaf, re.I)
    if marked:
        return "vote", marked[1], "По подписи"
    if position_type(leaf) or re.match(r"^(кандидат|партия|список)\s+№?\s*\d+$", leaf, re.I):
        return "vote", leaf, "Возможная позиция"
    return "skip", label, "Не распознано" if label else "Нет подписи"


def columns(table, post):
    choices = []
    for i, header in enumerate(table.headers):
        levels = list(dict.fromkeys(level[i].strip() for level in table.levels if level[i].strip()))
        role, name, hint = suggest(header, levels)
        percent = bool(PERCENT.search(header) or any("%" in row[i] for _, row in table.rows))
        if percent and role in ("vote", "total"):
            role, hint = "skip", "Обнаружены проценты"
        index = None
        if role == "vote" and (match := NUMBERED.fullmatch(name)):
            index = int(match[1] or match[2])
            if match[1]:
                name = match[3]
        choices.append((role, name, hint, percent, index))
    numbers = [index for role, _, _, _, index in choices if role == "vote"]
    use_numbers = bool(numbers) and None not in numbers and len(set(numbers)) == len(numbers)
    counts = Counter(r for r, *_ in choices)
    titles = Counter(key(h) for h in table.headers)
    order = 0
    for i, (role, name, hint, percent, index) in enumerate(choices):
        header = table.headers[i]
        warning = ""
        if role in ("id", "total") and counts[role] > 1:
            role, warning = "skip", "Несколько вариантов. Выберите один."
        if role == "vote":
            order += 1
            if not use_numbers and any(numbers):
                warning = "Нумерация неполна или повторяется. Сверьте порядок."
        if hint in ("Не распознано", "Нет подписи") and any(row[i].strip() for _, row in table.rows):
            warning = "Проверьте назначение."
        if header and titles[key(header)] > 1:
            warning = "Повтор подписи. Проверьте столбец."
        yield dict(
            index=i,
            header=header,
            percent=percent,
            examples=[row[i] for _, row in table.rows[:3]],
            proposed=role,
            hint=hint,
            warning=warning,
            role=post.get(f"role{i}", role),
            name=post.get(f"name{i}", name),
            order=post.get(f"order{i}", str(index if use_numbers else order) if role == "vote" else ""),
        )
