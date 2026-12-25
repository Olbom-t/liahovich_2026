"""Approved branch/width combinations. CM remains exclusive to president/4."""

ALGORITHM = "widths-B/1"
STANDARD = {"president": 4, "duma": 14}
EXPERIMENTAL = {
    "president": (5, 6, 7, 8, 9, 10, 11, 12, 13, 14),
    "duma": (13, 12, 11, 10, 9, 8, 7, 6, 5),
}
NOTICE = (
    "Экспериментальный режим. Вычислительные процедуры поддерживают данное количество позиций бюллетеня. "
    "Эмпирическая применимость методики к данной конфигурации не подтверждена."
)


def supported(branch, m):
    return branch in STANDARD and (m == STANDARD[branch] or m in EXPERIMENTAL[branch])


def permitted(branch, m, *, technical=False):
    return supported(branch, m) or (technical and (branch, m) in (("president", 3), ("duma", 15)))


def require(branch, m, *, technical=False):
    if not permitted(branch, m, technical=technical):
        raise ValueError("Ширина бюллетеня недоступна для этой ветви.")


def budgets(m):
    # Project_cluster/dimensional_selection/dimension_fit.py, a18d560b
    return [1, 2] if m == 4 else [r for r in (3, 6, 9, 12) if r < m - 1] or list(range(1, m - 1))


def admission_status(m):
    return "not_checked" if m == 4 else "not_applicable"
