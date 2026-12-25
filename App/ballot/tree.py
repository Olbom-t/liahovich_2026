"""Binary partitions of smoothed square-root block frequencies."""

import numpy as np
from scipy.special import entr, ndtr

from ballot.distance import checked


def root_profiles(counts):
    x = checked(counts)
    n = x.sum(1)
    return np.sqrt((x + 0.5) / (n[:, None] + x.shape[1] / 2)), n


def entropy(p):
    return entr(p) + entr(1 - p)


def _row_scores(points, axis):
    # Fixed summation order independent of the number of rows sent to BLAS.
    return (points * axis).sum(axis=1)


def split(points, n):
    m, d = points.shape
    if m < 4 or np.all(points == points[0]):
        return None
    deviations = points - points.mean(axis=0)
    scatter = deviations.T @ deviations
    total = scatter.trace()
    if total <= 0:
        return None
    axis = np.linalg.eigh(scatter)[1][:, -1]
    if axis[np.abs(axis).argmax()] < 0:
        axis = -axis
    return _cut(points, n, deviations, total, axis, points @ axis, retry=True)


def _cut(points, n, deviations, total, axis, projections, *, retry):
    m, d = points.shape
    order = np.argsort(projections, kind="stable")
    sorted_scores = projections[order]
    boundaries = np.flatnonzero(np.diff(sorted_scores) > 0) + 1
    cuts = boundaries[(boundaries >= 2) & (boundaries <= m - 2)]
    if not len(cuts):
        return None
    sums = deviations[order].cumsum(axis=0)[cuts - 1]
    improvements = (sums * sums).sum(axis=1) * m / (cuts * (m - cuts))
    best = improvements.argmax()
    j = cuts[best]
    threshold = sorted_scores[j - 1 : j + 1].sum() / 2
    # Adjacent floats may have no representable midpoint. Keep the same
    # partition with <= on the left. Never introduce a minimum gap tolerance.
    if threshold == sorted_scores[j]:
        threshold = sorted_scores[j - 1]
    if retry:
        stable = _row_scores(points, axis)
        if not np.array_equal(stable <= threshold, projections <= threshold):
            # A batch-only boundary cannot be used to route individual rows.
            return _cut(points, n, deviations, total, axis, stable, retry=False)
    se = np.sqrt(np.maximum(1 - projections**2, 1e-16) / (4 * n))
    uncertainty = entropy(ndtr(-np.abs(projections - threshold) / se)).sum()
    residual = max(1 - improvements[best] / total, np.finfo(float).eps)
    gain = -m * (d - 1) / 2 * np.log(residual) - m * entropy(j / m) - d / 2 * np.log(m) - uncertainty
    if gain <= 0:
        return None
    return (
        dict(axis=axis.tolist(), threshold=float(threshold), gain=float(gain), boundary_entropy=float(uncertainty)),
        order[:j],
        order[j:],
    )


def tree(counts):
    points, n = root_profiles(counts)
    labels = np.empty(len(n), dtype=int)
    nodes = []
    stack = [("R", np.arange(len(n)))]
    leaf = 0
    while stack:
        path, ix = stack.pop()
        node = dict(path=path, size=len(ix))
        nodes.append(node)
        branch = split(points[ix], n[ix])
        if branch is None:
            node["label"] = leaf
            labels[ix] = leaf
            leaf += 1
        else:
            rule, left, right = branch
            node.update(rule)
            stack.append((path + "1", ix[right]))
            stack.append((path + "0", ix[left]))
    return labels, nodes


def route(counts, nodes):
    points, _ = root_profiles(counts)
    labels = np.full(len(points), -1)
    pending = {"R": np.arange(len(points))}
    for node in nodes:
        path = node["path"]
        if path not in pending:
            raise ValueError("Нарушена структура дерева.")
        ix = pending.pop(path)
        if "label" in node:
            labels[ix] = node["label"]
        else:
            left = _row_scores(points[ix], node["axis"]) <= node["threshold"]
            pending[path + "0"] = ix[left]
            pending[path + "1"] = ix[~left]
    if pending or (labels < 0).any():
        raise ValueError("Не все пути завершены.")
    return labels
