"""Offline tabular report for a single saved VoteJob. No training on download."""

from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from ballot.distance import rank
from ballot.policy import KINDS, PROCEDURES, election
from ballot.tree_bank import blocks_for

NA = "н/д"
BLUE = "174679"
TEAL = "087571"
PERCENT = "0.0000%"
SCORE = "0.000000"
OUTCOMES = {
    "no_nomination": "Внутренней номинации нет. Сохранён FULL.",
    "full": "Внешняя проверка не подтвердила сокращение. Сохранён FULL.",
    "sufficient": "Сокращение допустимо. Улучшение не установлено.",
    "improving": "Подтверждено улучшающее сокращение.",
}


def values(book, title, columns, rows, *, freeze="A2", color=BLUE, filters=True):
    """The third column descriptor is the Excel number format, never a conversion."""
    sheet = book.create_sheet(title)
    sheet.freeze_panes = freeze
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.tabColor = color
    header_fill = PatternFill("solid", fgColor=color)
    band = PatternFill("solid", fgColor="EFF6FC")
    heading = Font(color="FFFFFF", bold=True, size=11)
    wrapped = Alignment(wrap_text=True, vertical="center")
    for number, (_name, width, *_) in enumerate(columns, 1):
        sheet.column_dimensions[get_column_letter(number)].width = width
    sheet.row_dimensions[1].height = 36

    def write(index, row):
        for j, (value, (_, width, *fmt)) in enumerate(zip(row, columns, strict=True), 1):
            cell = sheet.cell(index, j)
            if isinstance(value, str):
                if ILLEGAL_CHARACTERS_RE.search(value) or len(value) > 32767:
                    raise ValueError("Текст невозможно сохранить в XLSX без потери данных.")
                cell.value = value
                # Force literal string storage even for =, +, -, @ and Excel error tokens.
                cell.data_type = "s"
                cell.number_format = "@"
                if index == 1 or len(value) > width - 2 or "\n" in value:
                    cell.alignment = wrapped
            else:
                cell.value = value
                if fmt:
                    cell.number_format = fmt[0]
            if index == 1:
                cell.font, cell.fill = heading, header_fill
            elif index % 2:
                cell.fill = band

    write(1, [c[0] for c in columns])
    for number, row in enumerate(rows, 2):
        write(number, row)
    if filters and sheet.max_row > 1:
        sheet.auto_filter.ref = sheet.dimensions
    return sheet


def status(view):
    parts = view.parts
    if "holdout" in parts and "strict" not in parts:
        return "Описательная проверка 12+12 завершена. Рабочий состав FULL."
    if "strict" in parts:
        return OUTCOMES[parts["strict"]["outcome"]]
    if "tree" in parts:
        if parts["tree"]["reason"] == "empty":
            return "Нет дерева с 2–80 листьями. Оставлен полный профиль."
        return "Закреплены блоки победителя по рангам внутри размерностей и между ними."
    if "proposal" in parts:
        return "Рабочий состав FULL. Первичная рекомендация по рангам не даёт допуска."
    return "Рассчитан только полный профиль 12.0-D."


def scope_rows(view):
    campaign = view.data["campaign"]
    rows = [("Вид выборов", KINDS[election(campaign)]), ("Процедура", PROCEDURES[view.procedure])]
    if "section" in campaign:
        rows.extend([("Секция", campaign["section"]), ("Тур", campaign["round"]), ("Округ", campaign["district"])])
    if view.experimental:
        rows.extend([("Область применения", view.notice), ("Версия алгоритма", view.job.request_data["algorithm"])])
        if view.procedure == "president":
            rows.append(("CM1.2-D", "Неприменим"))
    return rows


def summary(book, view, control, proposal):
    result, parts = view.active, view.parts
    campaign = view.data["campaign"]
    rows = [
        ("Кампания", campaign["name"]),
        *scope_rows(view),
        ("Регион", campaign["region"]),
        ("Год", campaign["year"]),
        ("Запуск", str(view.job.uuid)),
        ("Вывод", status(view)),
        ("Рабочий состав", result["mask"]),
        ("Позиций в бюллетене", len(view.positions)),
        ("Блоков", len(view.blocks)),
        ("Независимая размерность", view.dimension),
        ("Принято УИК", len(view.rows)),
        ("Групп", len(view.profiles)),
    ]
    if proposal:
        rows.append(("Практическое предложение", proposal["mask"]))
    if "strict" in parts:
        strict = parts["strict"]
        rows.extend(
            [("Внутренняя номинация CM", strict["nomination"]), ("Отложенная проверка", "12 H и 12 M, банк фиксирован")]
        )
        for model, tag in (("hyper", "H"), ("multi", "M")):
            stat = strict["statistics"].get(model)
            rows.append((f"Возвраты сокращения · {tag}", f"{stat['reduced']} из 16" if stat else "Не требовалось"))
    elif "tree" in parts:
        rows.extend(
            [
                ("Состав дерева", "Блоки закреплены на этом массиве"),
                ("G3", "До трёх координат внутри группы. При нуле осей используется среднее."),
            ]
        )
    elif not view.experimental:
        rows.append(("CM1.2-D", "В этом запуске не проводилась"))
    rows.extend(
        [
            ("Правило полного контроля", control.get("reason", "Дерево на всех позициях")),
            ("Индивидуальная надёжность HA", "Не оценивалась"),
            ("Восстановление на отложенных УИК", "Не оценивалось"),
            (
                "Чтение метрик",
                "Q95 и C10 описывают однородность. Высокая однородность сама по себе не подтверждает устойчивость или содержательность групп.",
            ),
            (
                "Обозначения",
                "н/д — показатель неприменим или отсутствует в сохранённой версии. Номер группы имеет смысл внутри своей разметки.",
            ),
        ]
    )
    rows.extend(("Ограничение", note) for note in view.limitations)
    values(book, "Итог", [("Показатель", 38), ("Значение", 82)], rows, filters=False)


def assignments(book, view, control, proposal):
    tree = "tree" in view.parts
    columns = [
        ("Версия данных", 40),
        ("Строка источника", 17),
        ("УИК", 24),
        ("Группа рабочая", 16),
        ("Группа FULL", 16),
        ("Запас в полном TV", 19, SCORE),
        ("Голосов N", 15),
    ]
    if proposal:
        columns.append(("Группа предложения", 19))
    if tree:
        columns += [("Осей G3", 12), *((f"G3 · {j}", 17, "0.00000000") for j in range(1, 4))]
    columns += [(f"Голоса · {j}", 15) for j in range(1, len(view.positions) + 1)]

    def records():
        for i, row in enumerate(view.rows):
            margin = view.margins[i]
            cells = [
                str(view.job.version.uuid),
                row["line"],
                row["label"],
                view.active["labels"][i] + 1,
                control["labels"][i] + 1,
                margin if margin is not None else NA,
                sum(row["counts"]),
            ]
            if proposal:
                cells.append(proposal["labels"][i] + 1)
            if tree:
                z = view.coords[i]
                cells.extend([len(z), *z, *([NA] * (3 - len(z)))])
            yield [*cells, *row["counts"]]

    values(book, "УИК", columns, records(), freeze="D2", color=TEAL)


def group_rows(view):
    for i, (size, means, dim) in enumerate(view.profiles):
        width = view.widths[i]
        upper, q = width.get("upper"), width.get("q")
        yield [
            i + 1,
            size,
            size / len(view.rows),
            q if q is not None else NA,
            upper if upper is not None else NA,
            width.get("reason", "Нет записи") if upper is None else ("Да" if upper <= 0.1 + 1e-12 else "Нет"),
            dim if dim is not None else NA,
            *means,
        ]


def compositions(view, proposal):
    masks = [("Рабочий", view.active["mask"]), ("Контроль", "FULL")]
    if proposal:
        masks.append(("Предложение", proposal["mask"]))
    votes = view.data["mapping"]["votes"]
    for role, mask in masks:
        blocks = blocks_for(mask, len(votes))
        dim = rank(blocks, len(votes))
        for i, (column, name) in enumerate(votes):
            group = next((j + 1 for j, b in enumerate(blocks) if b & (1 << i)), None)
            yield [
                role,
                mask,
                len(votes),
                len(blocks),
                dim,
                i + 1,
                name,
                column + 1 if column is not None else NA,
                view.data["headers"][column] if column is not None else "Восстановлено по итогу",
                group or "Пропуск",
                blocks[group - 1] if group else NA,
            ]


def metrics(book, view, control, proposal):
    tree = "tree" in view.parts
    data = [("Рабочий", view.active["mask"], view.active["chosen"])]
    if tree:
        reference = next(row for row in view.active["bank"] if row["mask"] == "FULL")
        data.append(("Контроль", "FULL", {**reference, **control.get("scores", {})}))
    elif proposal:
        if "strict" in view.parts:
            data.append(("Контроль", "FULL", control["chosen"]))
        data.append(("Предложение", proposal["mask"], proposal["chosen"]))

    constant = view.constant

    def rows():
        for role, mask, row in data:
            if tree:
                series = "Отбор дерева · 4+4" if "trainH" in row else "Не оценено"
                h, m = row.get("trainH"), row.get("trainM")
            elif role == "Предложение":
                series, h, m = "Отбор a18 · 4+4", row["H"], row["M"]
            else:
                series = "Панель 12.0-D · 3+3"
                h, m = row.get("panel_H", row.get("H")), row.get("panel_M", row.get("M"))
            fields = [row.get(k) for k in ("q", "worst", "bigq", "c10", "sil")]
            if constant:
                fields[-1] = None
            yield [
                role,
                mask,
                row.get("alg", "Хеллингер"),
                row["k"],
                *(v if v is not None else NA for v in fields),
                series,
                h if h is not None else NA,
                m if m is not None else NA,
            ]

    values(
        book,
        "Метрики",
        [
            ("Разметка", 21),
            ("Маска", 32),
            ("Алгоритм", 18),
            ("Групп", 12),
            ("Q95 · TV", 15, SCORE),
            ("Худшая Q95 · TV", 17, SCORE),
            ("Q95 крупнейшей · TV", 19, SCORE),
            ("Охват C10", 16, PERCENT),
            ("Силуэт", 15, SCORE),
            ("Внутренняя серия", 28),
            ("ARI H", 15, SCORE),
            ("ARI M", 15, SCORE),
        ],
        rows(),
    )
    if proposal or tree:
        source = proposal or view.active
        ranked = {r["mask"]: r for r in source["decision"]}
        candidates = source["bank"] if tree else source["candidates"]
        curves = {r["mask"]: r for r in source["curves"]} if tree else {r["mask"]: r for r in candidates}
        values(
            book,
            "Ранжирование",
            [
                ("Маска", 38),
                ("Ранг состава r", 16),
                ("Групп", 12),
                ("Ранги внутри r", 24),
                ("Ранги между r", 24),
                ("Победитель отбора", 19),
                ("Потеря L · TV", 17, SCORE),
                ("Q95 · TV", 15, SCORE),
                ("Охват C10", 16, PERCENT),
                ("Силуэт", 15, SCORE),
                ("Доля U", 15, PERCENT),
                ("ARI H · отбор", 17, SCORE),
                ("ARI M · отбор", 17, SCORE),
                ("Источники", 44),
            ],
            (
                [
                    r["mask"],
                    r["dim"],
                    r["k"],
                    curves.get(r["mask"], {}).get("rank_vector", NA),
                    ranked.get(r["mask"], {}).get("rank_vector", NA),
                    ("Да" if ranked[r["mask"]]["winner"] else "Нет") if r["mask"] in ranked else NA,
                    r.get("loss", NA),
                    *(
                        r.get(field) if r.get(field) is not None else NA
                        for field in (
                            "q",
                            "c10",
                            "sil",
                            "unjustified",
                            "trainH" if tree else "H",
                            "trainM" if tree else "M",
                        )
                    ),
                    r.get("methods") or ", ".join(r.get("sources", [])),
                ]
                for r in candidates
            ),
        )


def strict_tables(book, parts):
    values(
        book,
        "Отложенные пары",
        [
            ("Маска", 20),
            ("База", 15),
            ("Маска базы", 18),
            ("Модель", 12),
            ("Показатель", 18),
            ("Разность", 16, SCORE),
            ("Нижняя 95 %", 17, SCORE),
            ("Верхняя 95 %", 17, SCORE),
        ],
        (
            [
                row["mask"],
                row["against"],
                row["other"],
                row["model"],
                row["metric"],
                row["delta"],
                row["lower"],
                row["upper"],
            ]
            for row in parts["holdout"]["comparisons"]
        ),
    )
    if "strict" not in parts:
        return
    strict = parts["strict"]
    values(
        book,
        "Допуск CM",
        [
            ("Маска", 18),
            ("Размерность r", 16),
            ("Внутренний допуск", 20),
            ("Этап или итог", 18),
            ("Повторов на модель", 20),
            ("Условия с отказом", 48),
            ("Потерь до защиты", 18),
            ("Восстановлено", 18),
            ("Нижняя граница", 20, SCORE),
        ],
        (
            [
                mask,
                row["dim"],
                "Да" if row["accepted"] else "Нет",
                row["test"],
                row.get("R", NA),
                row.get("failures") or "—",
                row.get("old_bad", NA),
                row.get("rescued", NA),
                row.get("lower", NA),
            ]
            for mask, row in strict["internal"].items()
        ),
    )
    if strict["external"]:
        values(
            book,
            "Границы CM",
            [
                ("Модель", 15),
                ("Возвратов из 16", 19),
                ("Показатель", 24),
                ("Нижняя граница", 22, SCORE),
                ("Условия модели", 22),
            ],
            (
                [model, stats["reduced"], field, bound, "Выполнены" if stats["passed"] else "Не выполнены"]
                for model, stats in strict["statistics"].items()
                for field, bound in stats["bounds"].items()
            ),
        )


def workbook_bytes(view):
    control, proposal = view.comparison()
    book = Workbook()
    book.remove(book.active)
    summary(book, view, control, proposal)
    metrics(book, view, control, proposal)
    values(
        book,
        "Группы",
        [
            ("Группа", 12),
            ("УИК", 12),
            ("Доля УИК", 15, PERCENT),
            ("Q95 · TV", 16, SCORE),
            ("Верхняя граница Q95", 20, SCORE),
            ("Защита C10", 36),
            ("Осей G3", 14),
            *((f"Доля · {j}", 16, PERCENT) for j in range(1, len(view.positions) + 1)),
        ],
        group_rows(view),
        freeze="C2",
        color=TEAL,
    )
    assignments(book, view, control, proposal)
    values(
        book,
        "Состав",
        [
            ("Назначение", 19),
            ("Маска", 36),
            ("Позиций", 12),
            ("Блоков", 12),
            ("Размерность r", 16),
            ("Позиция", 12),
            ("Название позиции", 54),
            ("Столбец входа", 16),
            ("Исходный заголовок", 48),
            ("Блок", 15),
            ("Код блока", 14),
        ],
        compositions(view, proposal),
        freeze="B2",
    )
    if "holdout" in view.parts:
        strict_tables(book, view.parts)
    data = view.data
    report = data["report"]
    if report.get("normalized"):
        values(
            book,
            "Приведение чисел",
            [("Строка", 14), ("Столбец", 14), ("В файле", 28), ("Голоса", 16)],
            [[r[k] for k in ("line", "column", "source", "value")] for r in report["normalized"]],
        )
    if report.get("recovered"):
        values(
            book,
            "Восстановленные голоса",
            [("Строка", 14), ("Позиция", 14), ("Итого", 16), ("Известно", 16), ("Остаток", 16)],
            [[r[key] for key in ("line", "position", "total", "observed", "value")] for r in report["recovered"]],
        )
    issues = [
        [
            r["level"],
            r["line"],
            r["column"] if r["column"] is not None else NA,
            r["value"],
            r["reason"],
            r["action"],
        ]
        for r in report["issues"]
    ]
    values(
        book,
        "Проверка",
        [("Статус", 18), ("Строка", 14), ("Столбец", 14), ("Значение", 26), ("Причина", 44), ("Действие", 52)],
        issues or [["Замечаний нет", None, None, None, None, None]],
    )
    spec = view.job.request_data
    passport = [
        *scope_rows(view),
        ("Версия данных", str(view.job.version.uuid)),
        ("Запуск", str(view.job.uuid)),
        ("Родительский запуск", spec.get("parent", NA)),
        ("Операция", spec["operation"]),
        ("Статус", view.job.get_state_display()),
        ("Файл", view.job.version.filename),
        ("Лист", data["sheet"] or NA),
        ("Строка шапки", data["header"]),
        ("Кодировка CSV", data["encoding"] or NA),
        ("Разделитель CSV", data["separator"] or NA),
        ("Подтверждение состава", data["mapping"].get("evidence", NA)),
        ("Источник итога", "Сумма позиций" if data["mapping"]["total"] is None else "Контрольный столбец"),
        ("Обозначения УИК", "Внутренние" if data["mapping"]["precinct"] is None else "Из файла"),
        ("Условные позиции", ", ".join(map(str, data["mapping"].get("conditional", ()))) or NA),
        ("Восстановлено значений", len(report.get("recovered", ()))),
        ("Исходных строк", report["source"]),
        ("Принято", len(view.rows)),
        ("Исключено", report["excluded"]),
        ("Ошибок", report["errors"]),
        ("SHA-256 файла", data["source_sha"]),
        ("SHA-256 снимка", spec["input_sha"]),
        ("SHA-256 нормализации", data["normalized_sha"]),
        ("Схема", data["schema"]),
        ("Код формата очереди", spec["protocol"]),
        (
            "Метод",
            "Дерево Хеллингера, закрепление и G3"
            if "tree" in view.parts
            else "12.0-D"
            if not proposal
            else "12.0-D и a18d560b",
        ),
        ("Идентификатор семян", spec["seed_id"]),
        ("Знаменатель N", "Все голоса по исходным позициям каждой УИК, включая пропущенные в составе."),
        ("Q95", "95-й процентиль полного TV по всем парам внутри групп. Диапазон от 0 до 1."),
        ("C10", "Доля УИК в группах с верхней границей Q95 до 0,10. Проценты отражают долю от 0 до 1."),
        ("Силуэт и ARI", "Безразмерные показатели разделимости и согласия разметок соответственно."),
        ("H и M", "H — без возвращения. M — мультиномиальная выборка. Внутренние серии служат настройке или выбору."),
        ("Запас", "Среднее расстояние до ближайшей другой группы минус среднее до своей без самой УИК."),
        ("Средние доли", "Простое среднее полных долей УИК по каждой группе. Номера позиций см. на листе «Состав»."),
    ]
    if proposal or "tree" in view.parts:
        passport.append(
            (
                "Ранжирование",
                "L — наибольшая потеря TV. U — доля неположительных запасов и одиночек. H и M по 4 повтора. Победитель отбора является практическим предложением.",
            )
        )
    if "strict" in view.parts:
        passport.extend(
            [
                (
                    "Отложенные пары",
                    "Средняя разность с базой по 12 повторам каждой модели. Интервал двусторонний. Доли и TV заданы от 0 до 1.",
                ),
                (
                    "Допуск CM",
                    "NI — неухудшение, harm — ущерб, uncertain — недостаточно данных, shape — проверка формы и защиты. Внутренний допуск даёт только номинацию.",
                ),
            ]
        )
    if "tree" in view.parts:
        passport.extend(
            [
                ("Семя дерева", view.active["seed"]),
                ("Банк", view.active["source"]["version"]),
                (
                    "G3",
                    "Локальные координаты внутри макрогруппы, без единиц. При отсутствии осей используется среднее.",
                ),
            ]
        )
    for part in view.job.parts.order_by("pk"):
        passport.append((f"SHA-256 этапа {part.phase}", part.sha))
    values(book, "Паспорт", [("Поле", 34), ("Значение", 84)], passport, filters=False)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()
