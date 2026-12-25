"""G3 local dictionary, fitted only within fixed macro groups."""

import numpy as np

from ballot.distance import aggregate, checked, rank
from ballot.tree import route
from ballot.widths import require


def matrix(blocks, m=14):
    require("duma", m, technical=True)  # pure incidence matrix, including saved models
    rank(blocks, m)
    if sum(blocks) != (1 << m) - 1:
        raise ValueError("Блоки не покрывают бюллетень.")
    return ((np.asarray(blocks)[:, None] >> np.arange(m)) & 1).astype(float)


def simplex(values):
    sorted_ = np.sort(values, axis=1)[:, ::-1]
    levels = (sorted_.cumsum(1) - 1) / np.arange(1, values.shape[1] + 1)
    last = (sorted_ > levels).sum(1) - 1
    return np.maximum(0.0, values - levels[np.arange(len(values)), last, None])


def signal(p, n):
    if len(p) < 2:
        return np.zeros((p.shape[1], p.shape[1]))
    proxy = p.copy()
    single = n == 1
    proxy[single] = (p.sum(0) - p[single]) / (len(p) - 1)
    weights = proxy / np.maximum(n[:, None] - 1, 1)
    noise = (np.diag(weights.sum(0)) - weights.T @ proxy) / len(p)
    cov = np.cov(p.T) - noise
    return 0.5 * (cov + cov.T)


def fit_local(x, blocks, *, technical=False):
    x = checked(x)
    m = x.shape[1]
    require("duma", m, technical=technical)
    n = x.sum(1)
    p = x / n[:, None]
    incidence = matrix(blocks, m)
    normalized = incidence / np.sqrt(incidence.sum(1, keepdims=True))
    projector = normalized.T @ normalized - 1 / m
    eigen, basis = np.linalg.eigh(projector @ signal(p, n) @ projector)
    top = np.flatnonzero(eigen > 1e-14)[::-1][:3]
    axes = projector @ basis[:, top]
    axes /= np.linalg.norm(axes, axis=0)
    axes *= np.sign(axes[np.abs(axes).argmax(0), np.arange(len(top))])
    mean = p.mean(0)
    centered = p - mean
    scores = centered @ axes
    decoder = {str(k): np.linalg.lstsq(scores[:, :k], centered, rcond=None)[0].tolist() for k in range(1, len(top) + 1)}
    weights = (incidence @ axes) / incidence.sum(1, keepdims=True)
    return dict(
        blocks=list(blocks),
        mu=mean.tolist(),
        V=axes.tolist(),
        W=weights.tolist(),
        eig=eigen[top].tolist(),
        decoder=decoder,
    )


def encode(totals, model):
    b = matrix(model["blocks"], len(model["mu"]))
    z = np.asarray(totals, float)
    if z.ndim != 2 or z.shape[1] != len(b) or not np.isfinite(z).all() or (z < 0).any() or (z.sum(1) <= 0).any():
        raise ValueError("Проверьте суммы голосов по блокам.")
    return (z / z.sum(1, keepdims=True) - b @ model["mu"]) @ model["W"]


def decode(coords, model, d=3):
    size = min(d, len(model["eig"]))
    if not size:
        return np.tile(model["mu"], (len(coords), 1))
    return simplex(np.asarray(model["mu"]) + coords[:, :size] @ model["decoder"][str(size)])


def dictionary(counts, selected, progress=None, *, technical=False):
    x = checked(counts, training=True, technical=technical)
    blocks = selected["blocks"]
    totals, _ = aggregate(x, blocks)
    labels = route(totals, selected["nodes"])
    if not np.array_equal(labels, selected["labels"]):
        raise ValueError("Не совпадают метки дерева и маршрутизация.")
    models = []
    coords = [None] * len(x)
    restored = np.empty_like(x, dtype=float)
    for group in range(len(selected["sizes"])):
        if progress:
            progress(f"G3 · группа {group + 1} из {len(selected['sizes'])}")
        ix = np.flatnonzero(labels == group)
        model = fit_local(x[ix], blocks, technical=technical)
        models.append(model)
        block_scores = encode(totals[ix], model)
        restored[ix] = decode(block_scores, model)
        for i, row in zip(ix, block_scores, strict=True):
            coords[i] = row.tolist()
    return dict(models=models, coordinates=coords, reconstructed=restored.tolist())
