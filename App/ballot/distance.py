"""Counts by ballot position, disjoint bit masks and exact integer TV numerators."""

import numpy as np

from ballot.validation import MAX_TOTAL


def checked(counts, *, training=False, technical=False):
    # Geometry is also used to read existing results. Training is independently gated.
    limit = 15 if technical or not training else 14
    a = np.asarray(counts)
    if a.ndim != 2 or not (60 if training else 1) <= len(a) <= 5000 or not 2 <= a.shape[1] <= limit:
        raise ValueError("Недопустимый размер матрицы голосов.")
    if not np.issubdtype(a.dtype, np.integer) or a.min() < 0 or a.max() > MAX_TOTAL:
        raise ValueError("Нужны целые неотрицательные счётчики в допустимых пределах.")
    a = a.astype(np.int64, copy=False)
    totals = a.sum(axis=1)
    if totals.min() < 1 or totals.max() > MAX_TOTAL:
        raise ValueError("Недопустимая сумма по УИК.")
    return a


def canonical(counts, names, *, technical=False):
    x = checked(counts, training=True, technical=technical)
    if len(names) != x.shape[1] or len(set(names)) != len(names):
        raise ValueError("Нужны уникальные имена позиций.")
    order = tuple(sorted(range(len(names)), key=lambda i: (x[:, i].astype(">i8").tobytes(), str(names[i]))))
    return np.ascontiguousarray(x[:, order]), order


def rank(blocks, width):
    used = 0
    if not blocks or not 2 <= width <= 15:
        raise ValueError("Не задан состав бюллетеня.")
    for b in blocks:
        if isinstance(b, bool) or not isinstance(b, (int, np.integer)) or not 0 < int(b) < 1 << width or int(b) & used:
            raise ValueError("Проверьте границы и пересечение блоков.")
        used |= int(b)
    return len(blocks) - int(used == (1 << width) - 1)


def remap(blocks, order, inverse=False):
    rank(blocks, len(order))
    if sorted(order) != list(range(len(order))):
        raise ValueError("Нужна перестановка позиций.")
    dest = np.argsort(order) if inverse else order
    return tuple(sorted(sum(1 << int(dest[i]) for i in range(len(order)) if int(b) & (1 << i)) for b in blocks))


def aggregate(counts, blocks=None):
    x = checked(counts)
    totals = x.sum(axis=1)
    if blocks is None:
        return x, totals
    width = x.shape[1]
    rank(blocks, width)
    pooled = np.column_stack([x[:, [i for i in range(width) if int(b) & (1 << i)]].sum(axis=1) for b in blocks])
    return pooled, totals


def shares(counts, blocks=None):
    pooled, n = aggregate(counts, blocks)
    return pooled / n[:, None]


def tv(counts, blocks=None):
    x, n = aggregate(counts, blocks)
    out = np.empty((len(x), len(x)))
    # Bound temporary storage even for 5000 rows. The safe total bounds 2*N_i*N_j.
    for start in range(0, len(x), 128):
        s = slice(start, start + 128)
        num = np.zeros_like(out[s], dtype=np.int64)
        for col in x.T:
            num += np.abs(col[s, None] * n - n[s, None] * col)
        out[s] = num / (2 * n[s, None] * n)
    return out
