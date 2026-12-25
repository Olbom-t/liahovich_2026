"""Validate the confirmed columns before any conversion to fixed-width integers."""

import re
from collections import Counter
from dataclasses import dataclass

from ballot import widths
from ballot.schema import Mapping, Precinct
from ballot.tables import Table

MAX_TOTAL = 2147483647
SUMMARY = re.compile(r"^(?:всего|итог(?:о|и)?|общий итог|свод(?:ная|ный)?|сумма|total|subtotal|grand total)\b", re.I)


def summary_lines(table):
    return {line for line, row in table.rows if any(SUMMARY.match(v.strip()) for v in row)}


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
    recovered: tuple[dict, ...] = ()
    normalized: tuple[dict, ...] = ()

    @property
    def valid(self):
        return not any(i.level == "Ошибка" for i in self.issues)


def check_map(mapping, width):
    if mapping.expected is not None and (len(mapping.votes) != mapping.expected or not mapping.evidence.strip()):
        raise ValueError("Не подтверждён состав бюллетеня.")
    if mapping.recover is not None and (mapping.total is None or not 1 <= mapping.recover <= len(mapping.votes)):
        raise ValueError("Для восстановления нужен проверенный итог.")
    if any(i is None and j != mapping.recover for j, (i, _) in enumerate(mapping.votes, 1)):
        raise ValueError("Не определена позиция.")
    indices = [i for i, _ in mapping.votes if i is not None]
    if mapping.precinct is not None:
        indices.append(mapping.precinct)
    if mapping.total is not None:
        indices.append(mapping.total)
    if len(set(indices)) != len(indices) or any(not 0 <= i < width for i in indices):
        raise ValueError("Для каждой роли выберите отдельный столбец из таблицы.")
    names = {name.strip().casefold() for _, name in mapping.votes}
    if "" in names or len(names) != len(mapping.votes):
        raise ValueError("Задайте уникальное непустое название каждой позиции.")
    if not 2 <= len(names) <= 15:
        raise ValueError("Выберите от 2 до 15 столбцов голосов.")


def number(text):
    text = text.strip()
    if not text:
        raise ValueError("Пропуск")
    if text.startswith("="):
        raise ValueError("Формула")
    if text.startswith("-"):
        raise ValueError("Отрицательное значение")
    if re.fullmatch(r"[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+(?:[.,]00?)?", text):
        text = "".join(text.split())
    # Three digits after a separator can mean thousands. Never guess.
    if re.fullmatch(r"[0-9]+[.,]00?", text):
        text = re.split("[.,]", text)[0]
    if "%" in text:
        raise ValueError("Проценты вместо голосов")
    if re.fullmatch(r"[0-9]*[.,][0-9]+", text):
        raise ValueError("Дробная запись")
    if not re.fullmatch(r"[0-9]+", text):
        raise ValueError("Не число")
    digits = text.lstrip("0") or "0"
    if len(digits) > 10 or int(digits) > MAX_TOTAL:
        raise ValueError("Превышен предел числа голосов")
    return int(digits)


def validate(table: Table, mapping: Mapping, branch: str, *, admitted=None) -> Report:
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

    def identifier(line, row):
        return row[mapping.precinct].strip() if mapping.precinct is not None else f"Строка {line}"

    recovered = []
    normalized = []

    def parse(line, column, raw):
        value = number(raw)
        if str(value) != raw:
            normalized.append(dict(line=line, column=column + 1, source=raw, value=value))
        return value

    ids = Counter(identifier(line, row) for line, row in table.rows)
    keys = Counter(n for n, _ in table.rows)
    summaries = set(mapping.summaries)
    if not summaries.issubset(keys):
        raise ValueError("Укажите исходные номера итоговых строк внутри данных таблицы.")
    flagged = summary_lines(table)
    copies = Counter()
    good = []
    excluded = 0
    for line, row in table.rows:
        label = identifier(line, row)
        if keys[line] > 1:
            add(line, None, str(line), "Повтор ключа строки", "Проверьте исходные адреса.")
            continue
        if line in summaries:
            excluded += 1
            add(line, None, label, "Сводная строка по указанию пользователя", "Исключена из анализа.", "Исключено")
            continue
        if line in flagged:
            add(
                line,
                None,
                label,
                "Возможная сводная строка",
                "Проверьте источник. Укажите номер в поле итоговых строк либо уточните подпись.",
            )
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
        gap = None
        for position, (i, _) in enumerate(mapping.votes, 1):
            if position == mapping.recover and (i is None or not row[i].strip()):
                gap = position
                continue
            try:
                counts.append(parse(line, i, row[i]))
            except ValueError as exc:
                add(line, i, row[i], str(exc), "Укажите целое число голосов от 0 до 2 147 483 647.")
        total = sum(counts)
        complete = len(counts) + int(gap is not None) == len(mapping.votes)
        if complete and total > MAX_TOTAL:
            add(line, None, str(total), "Сумма превышает 2 147 483 647", "Проверьте единицы и выбранные столбцы.")
        i = mapping.total
        if i is not None:
            try:
                expected = parse(line, i, row[i])
            except ValueError as exc:
                add(line, i, row[i], str(exc) + " в итоге", "Заполните контрольный итог по источнику.")
            else:
                if complete and gap is not None and expected >= total:
                    counts.insert(gap - 1, expected - total)
                    recovered.append(
                        dict(
                            line=line,
                            position=gap,
                            column=mapping.votes[gap - 1][0],
                            total=expected,
                            observed=total,
                            value=expected - total,
                        )
                    )
                    total = expected
                elif complete and expected != total:
                    add(line, i, row[i], f"Сумма голосов равна {total}", "Сверьте состав и контрольный итог.")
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
    if recovered:
        add(
            table.header_line,
            mapping.total,
            str(len(recovered)),
            "Восстановлены голоса по остатку",
            "Проверьте журнал восстановления до запуска.",
            "Внимание",
        )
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
    supported = widths.supported(branch, len(mapping.votes)) if admitted is None else admitted
    if not supported:
        add(
            table.header_line,
            None,
            str(len(mapping.votes)),
            "Ширина вне проверенной области",
            "Обучение для этой ширины недоступно. Разбор таблицы сохранён.",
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
        tuple(recovered),
        tuple(normalized),
    )
