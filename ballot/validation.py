"""Validate the confirmed columns before any conversion to fixed-width integers."""

import re
from collections import Counter
from dataclasses import dataclass

from ballot.schema import Mapping, Precinct
from ballot.tables import Table

MAX_TOTAL = 2147483647
WIDTH = {"president": 4, "duma": 14}


@dataclass(frozen=True)
class Issue:
    level: str
    line: int
    column: int | None
    value: str
    reason: str
    action: str


@dataclass(frozen=True)
class Report:
    sheet: str
    source: int
    accepted: tuple[Precinct, ...]
    excluded: int
    errors: int
    issues: tuple[Issue, ...]
    eligible: bool

    @property
    def valid(self):
        return not any(i.level == "Ошибка" for i in self.issues)


def check_map(mapping, width):
    indices = [mapping.precinct, *(i for i, _ in mapping.votes)]
    if mapping.total is not None:
        indices.append(mapping.total)
    if len(set(indices)) != len(indices) or any(not 0 <= i < width for i in indices):
        raise ValueError("Для каждой роли выберите отдельный столбец из таблицы.")
    names = {name.strip().casefold() for _, name in mapping.votes}
    if "" in names or len(names) != len(mapping.votes):
        raise ValueError("Задайте уникальное непустое название каждой позиции.")
    if not 2 <= len(names) <= 14:
        raise ValueError("Выберите от 2 до 14 столбцов голосов.")


def number(text):
    text = text.strip()
    if not text:
        raise ValueError("Пропуск")
    if text.startswith("="):
        raise ValueError("Формула")
    if text.startswith("-"):
        raise ValueError("Отрицательное значение")
    if re.fullmatch(r"[0-9]*[.,][0-9]+", text):
        raise ValueError("Дробная запись")
    if not re.fullmatch(r"[0-9]+", text):
        raise ValueError("Не число")
    digits = text.lstrip("0") or "0"
    if len(digits) > 10 or int(digits) > MAX_TOTAL:
        raise ValueError("Превышен предел числа голосов")
    return int(digits)


def validate(table: Table, mapping: Mapping, branch: str) -> Report:
    check_map(mapping, len(table.headers))
    issues = []

    def add(line, col, val, reason, action, level="Ошибка"):
        issues.append(Issue(level, line, None if col is None else col + 1, val, reason, action))

    headers = Counter(h.strip().casefold() for h in table.headers)
    for i, name in enumerate(table.headers):
        if not name.strip() or headers[name.strip().casefold()] > 1:
            add(
                table.header_line,
                i,
                name,
                "Пустой или повторный заголовок",
                "Сверьте номер столбца и роль.",
                "Внимание",
            )
    ids = Counter(row[mapping.precinct].strip() for _, row in table.rows)
    keys = Counter(n for n, _ in table.rows)
    copies = Counter()
    good = []
    excluded = 0
    for line, row in table.rows:
        label = row[mapping.precinct].strip()
        if keys[line] > 1:
            add(line, None, str(line), "Повтор ключа строки", "Проверьте исходные адреса.")
            continue
        if not any(x.strip() for x in row):
            add(line, None, "", "Пустая строка", "Проверьте границы таблицы.", "Исключено")
            excluded += 1
            continue
        start = len(issues)
        if not label or label.startswith("="):
            add(
                line,
                mapping.precinct,
                row[mapping.precinct],
                "Нет обозначения УИК или задана формула",
                "Укажите УИК текстом.",
            )
        counts = []
        for i, _ in mapping.votes:
            try:
                counts.append(number(row[i]))
            except ValueError as exc:
                add(line, i, row[i], str(exc), "Укажите целое число голосов от 0 до 2 147 483 647.")
        total = sum(counts)
        complete = len(counts) == len(mapping.votes)
        if complete and total > MAX_TOTAL:
            add(line, None, str(total), "Сумма превышает 2 147 483 647", "Проверьте единицы и выбранные столбцы.")
        i = mapping.total
        if i is not None:
            try:
                if number(row[i]) != total and complete:
                    add(line, i, row[i], f"Сумма голосов равна {total}", "Сверьте состав и контрольный итог.")
            except ValueError as exc:
                add(line, i, row[i], str(exc) + " в итоге", "Заполните итог или снимите роль.")
        if len(issues) > start:
            continue
        if total == 0:
            excluded += 1
            add(line, None, "0", "Нулевой итог", "Проверьте отсутствие голосов.", "Исключено")
            continue
        p = Precinct(line, label, tuple(counts))
        copies[label, p.counts] += 1
        good.append(p)
    accepted = []
    for p in good:
        if copies[p.label, p.counts] > 1:
            add(
                p.line,
                mapping.precinct,
                p.label,
                "Повтор УИК с теми же голосами",
                "Уточните обозначение или устраните дубль.",
            )
            continue
        if ids[p.label] > 1:
            add(
                p.line,
                mapping.precinct,
                p.label,
                "Номер УИК повторяется",
                "Сверьте территории. Строки учтены отдельно.",
                "Внимание",
            )
        accepted.append(p)
    errors = len(table.rows) - len(accepted) - excluded
    if not 60 <= len(accepted) <= 5000:
        add(
            table.header_line,
            None,
            str(len(accepted)),
            "Количество принятых строк вне диапазона",
            "Для обучения нужно от 60 до 5 000 УИК. От 1 до 59 строк можно сохранить для применения модели.",
            "Внимание" if 0 < len(accepted) < 60 else "Ошибка",
        )
    supported = len(mapping.votes) == WIDTH[branch]
    if not supported:
        add(
            table.header_line,
            None,
            str(len(mapping.votes)),
            "Ширина вне проверенной области",
            f"Для этой ветви подтверждено позиций — {WIDTH[branch]}. Обучение недоступно.",
            "Внимание",
        )
    return Report(
        table.sheet or "CSV",
        len(table.rows),
        tuple(accepted),
        excluded,
        errors,
        tuple(issues),
        supported and 60 <= len(accepted) <= 5000 and not any(i.level == "Ошибка" for i in issues),
    )
