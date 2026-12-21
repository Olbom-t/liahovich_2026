"""Exports for separate diagnostics, never a new deployment decision."""

from io import BytesIO

from openpyxl import Workbook

from apps.analytics.vote_jobs import CHECKS
from apps.reports.vote_xlsx import NA, SCORE, scope_rows, values


def export_check(view):
    book = Workbook()
    book.remove(book.active)
    spec = view.job.request_data
    op = spec["operation"]
    data = view.parts[op]

    def records(title, keys, items):
        names = keys.split()
        values(
            book,
            title,
            [(name, 38 if name in ("mask", "verdict") else 17) for name in names],
            ([row.get(k) if row.get(k) is not None else NA for k in names] for row in items),
        )

    common = [
        *scope_rows(view),
        ("Проверка", CHECKS[op]),
        ("Версия данных", str(view.job.version.uuid)),
        ("Запуск", str(view.job.uuid)),
        ("Первичный запуск", spec["parent"]),
        ("SHA-256 входа", spec["input_sha"]),
        ("Идентификатор семян", spec["seed_id"]),
        ("Статус", "Завершено. Рабочая модель не изменена."),
        ("Время, с", data["seconds"]),
        ("Шкала", "TV и доли от 0 до 1. н/д — показатель неприменим или отсутствует."),
    ]
    keys = [("Строка", 14), ("УИК", 24)]
    if op == "ha":
        common.extend(
            [
                (
                    "Режимы",
                    "HA1 и HA2 — контроль и предложение при фиксированной настройке. HA3 — полное дерево, HA4 — закреплённые блоки, HA5 — диагностический переотбор.",
                ),
                (
                    "Состав",
                    "same — совпадение маски. Только в HA5 характеризует повторный выбор. same_k — совпадение числа групп.",
                ),
                (
                    "Разметка",
                    "ari — ARI, J — средний скорректированный Жаккар. Для одного исходного листа сводная устойчивость неприменима.",
                ),
                (
                    "Надёжность",
                    "reliable — доля меток с защитой C10, запасом выше нуля и средним J* не ниже 0,50 отдельно в H и M.",
                ),
                (
                    "Геометрия",
                    "q — парный Q95, c10 — защищённый охват. P1 — локальная защита. harm и hard — число пострадавших и тяжёлых случаев.",
                ),
            ]
        )
        records(
            "Сводка",
            "v mask r k q c10 sil ariH ariM JH JM reliable sameH sameM same_kH same_kM P1 harm hard isolates concentration verdict shape shape_hm NI threshold short8 valid success",
            data["summary"],
        )
        records(
            "Повторы",
            "v model rep seed inner mask dim k same same_k ari J q worst bigq c10 sil unjustified",
            data["trials"],
        )
        for r in data["summary"]:
            values(
                book,
                f"УИК HA{r['v']}",
                keys + [("Группа", 14), ("J* H", 16, SCORE), ("J* M", 16, SCORE), ("Надёжная метка", 20)],
                (
                    [
                        row["line"],
                        row["label"],
                        r["labels"][i] + 1,
                        *([r["peerH"][i], r["peerM"][i], r["flags"][i]] if r["k"] > 1 else [NA] * 3),
                    ]
                    for i, row in enumerate(view.rows)
                ),
            )
    else:
        common.extend(
            [
                (
                    "Состав",
                    "Блоки закреплены на исходном массиве. Для CV дерево обучено без проверяемой части. FIX и REFIT условны на метках.",
                ),
                (
                    "Профиль",
                    "mae и q95 — средняя и Q95 ошибки в TV. c2, c5, c10, c15 — доли в пределах ошибок 0,02–0,15 (A). hit — число попаданий A10.",
                ),
                (
                    "Пары",
                    "pairMAE и bias — абсолютная и знаковая средние ошибки расстояний в одной отложенной части. drift — изменение прогноза в TV.",
                ),
                (
                    "Режим",
                    "G3 — локальный код, M0 — среднее группы, X3 — глобальный контроль. В H и M усреднены четыре результата, worst — минимум A10.",
                ),
            ]
        )
        fields = "state tag model mae median q95 c2 c5 c10 c15 hit pairs pairMAE bias drift"
        records("Исходный вход", fields + " missing", data["original"])
        if data["trials"]:
            records("Повторы", fields + " rep seed missing", data["trials"])
            records("Средние", fields + " worst passnum", data["summary"])
        values(
            book,
            "Позиции",
            [
                ("Режим", 14),
                ("Код", 12),
                ("Модель", 12),
                ("Повтор", 12),
                ("Позиция", 46),
                ("Средний модуль", 18, SCORE),
                ("Смещение", 16, SCORE),
                ("Q95 модуля", 16, SCORE),
            ],
            (
                [r["state"], r["tag"], r["model"], r["rep"], name, a["mae"], a["bias"], a["q95"]]
                for r in data["original"] + data["trials"]
                for name, a in zip(view.positions, r["party"], strict=True)
            ),
        )
        errors = data["individual"]
        values(
            book,
            "Ошибки УИК",
            keys + [("Часть", 12)] + [(s, 16, SCORE) for s in errors],
            (
                [row["line"], row["label"], data["fold"][i] + 1, *[e[i] for e in errors.values()]]
                for i, row in enumerate(view.rows)
            ),
        )
    values(book, "Паспорт", [("Поле", 30), ("Значение", 85)], common, filters=False)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def export_applied(view):
    book = Workbook()
    book.remove(book.active)
    spec = view.job.request_data
    result = view.parts["apply"]
    fields = [("Строка", 14), ("УИК", 24), ("Группа", 14)]
    if "coordinates" in result:
        fields.append(("Осей G3", 12))
        fields.extend([(f"G3 · {j}", 16, SCORE) for j in range(1, 4)])
        fields.extend([(view.positions[i], 20, "0.0000%") for i in result["order"]])

    def rows():
        for i, row in enumerate(view.rows):
            data = [row["line"], row["label"], result["labels"][i] + 1]
            if "coordinates" in result:
                z = result["coordinates"][i]
                data.extend([len(z), *z, *([NA] * (3 - len(z))), *result["reconstructed"][i]])
            yield data

    values(book, "УИК", fields, rows())
    values(
        book,
        "Паспорт",
        [("Поле", 30), ("Значение", 85)],
        [
            *scope_rows(view),
            ("Режим", "Применение без переобучения"),
            ("Версия данных", str(view.job.version.uuid)),
            ("Запуск", str(view.job.uuid)),
            ("Запуск модели", spec["parent"]),
            ("Схема", spec["model_schema"]),
            ("SHA-256 модели", spec["model_sha"]),
            ("Маска", result["mask"]),
            ("Позиций в бюллетене", len(view.positions)),
            ("Независимая размерность", view.dimension),
            ("Обучающая версия", result["training"]),
            ("Доли", "Восстановление в порядке модели. Надёжность не оценивалась."),
        ],
        filters=False,
    )
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()
