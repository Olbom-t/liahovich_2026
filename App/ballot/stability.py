"""Paired perturbations and chance correction. A one-leaf tree needs explicit interpretation."""

from dataclasses import dataclass

import numpy as np

from ballot.distance import canonical


def draw(x, model, seed):
    if model not in ("hyper", "multi"):
        raise ValueError("Неизвестный вид возмущения.")
    rng = np.random.default_rng(seed)
    n = x.sum(axis=1)
    sizes = np.maximum(1, np.rint(0.95 * n).astype(int))
    if model == "hyper":
        if np.any(n >= 10**9):
            raise ValueError("Объём превышает предел генератора NumPy.")
        return np.stack([rng.multivariate_hypergeometric(row, int(m)) for row, m in zip(x, sizes, strict=True)])
    return np.stack([rng.multinomial(int(m), row / t) for row, t, m in zip(x, n, sizes, strict=True)])


def data_draw(counts, names, model, seed, *, technical=False):
    x, order = canonical(counts, names, technical=technical)
    return draw(x, model, seed)[:, np.argsort(order)]


def replay_seed(seed_id, model, rep):
    if model not in ("hyper", "multi") or not 0 <= rep < 16:
        raise ValueError("Нет такого повтора a18.")
    return 8121000 + seed_id * 1000 + rep + 100000 * (model == "multi")


def table(a, b):
    # Multiplication must be wide even for compact saved labels (e.g. uint8).
    a, b = np.asarray(a), np.asarray(b)
    if a.ndim != 1 or a.shape != b.shape or len(a) < 2:
        raise ValueError("Нет сопоставимых разметок.")
    for v in (a, b):
        if not np.issubdtype(v.dtype, np.integer) or v.min() < 0 or int(v.max()) >= len(v):
            raise ValueError("Недопустимый номер группы.")
    a, b = a.astype(np.intp, copy=False), b.astype(np.intp, copy=False)
    k = int(b.max()) + 1
    return np.bincount(a * k + b, minlength=(int(a.max()) + 1) * k).reshape(-1, k)


def ari(counts):
    def pairs(v):
        return int(np.sum(v * (v - 1)))

    left, right = pairs(counts.sum(1)), pairs(counts.sum(0))
    n = int(counts.sum())
    expected = left * float(right) / (n * (n - 1))
    scale = 0.5 * (left + right) - expected
    return (pairs(counts) - expected) / scale if scale else 1.0


def adjusted_rand(a, b):
    return ari(table(a, b))


def overlap(a, b):
    cross = table(a, b)
    union = cross.sum(1)[:, None] + cross.sum(0) - cross
    den = union[a, b] - 1
    peer = np.divide(cross[a, b] - 1, den, out=np.zeros(len(a)), where=den > 0)
    return peer, (cross / union).max(axis=1)


@dataclass(frozen=True)
class Agreement:
    ari: float
    individual: np.ndarray
    groups: np.ndarray
    degenerate: bool
    original_single: bool

    @property
    def external_ari(self):
        return None if self.original_single else self.ari

    @property
    def tree_rank(self):
        return 0.0 if self.degenerate else self.ari


def chance(a, b, seed):
    a, b = np.asarray(a), np.asarray(b)
    if a.ndim != 1 or a.shape != b.shape or len(a) < 2:
        raise ValueError("Нет сопоставимых разметок.")
    for v in (a, b):
        if not np.issubdtype(v.dtype, np.integer) or v.min() != 0 or len(np.unique(v)) != v.max() + 1:
            raise ValueError("Нужны целые метки подряд от нуля.")
    a, b = a.astype(int), b.astype(int)
    observed = overlap(a, b)
    null = [np.zeros_like(v) for v in observed]
    rng = np.random.default_rng(seed)
    for _ in range(32):
        for total, values in zip(null, overlap(a, rng.permutation(b)), strict=True):
            total += values / 32
    corrected = [(v - mean) / np.maximum(1 - mean, 1e-12) for v, mean in zip(observed, null, strict=True)]
    return Agreement(adjusted_rand(a, b), *corrected, bool(a.max() == 0 or b.max() == 0), bool(a.max() == 0))
