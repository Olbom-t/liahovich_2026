"""Assignment only. No estimator is fitted on incoming precincts."""

import numpy as np

from ballot.coordinates import decode, encode
from ballot.distance import aggregate, checked
from ballot.tree import route

SCHEMA = "vote-model/1"


def compatible(model, campaign, names):
    if model.get("schema") != SCHEMA or campaign != model["campaign"]:
        raise ValueError("Различаются версия модели, кампания или регион.")
    source = model["positions"]
    if len(set(names)) != len(names) or len(names) != len(source) or set(names) != set(source):
        raise ValueError("Не совпадают все подтверждённые позиции бюллетеня.")
    return [names.index(name) for name in source]


def nearest(x, centers, blocks):
    votes, n = aggregate(x, blocks)
    medoids, totals = aggregate(centers, blocks)
    # First minimum in saved order, using the full original N on both sides.
    labels = []
    for row, total in zip(votes, n, strict=True):
        numerator = abs(medoids * total - row * totals[:, None]).sum(1)
        labels.append(int(np.argmin(numerator / (2 * total * totals))))
    return labels


def apply_model(model, x, names, campaign, *, training=False):
    order = compatible(model, campaign, names)
    x = checked(x)
    if x.shape[1] != len(order):
        raise ValueError("Число столбцов голосов расходится с подтверждённой картой.")
    x = x[:, order]
    blocks = model["blocks"]
    if campaign["branch"] == "president":
        y = nearest(x, model["medoids"], blocks)
        if training:
            for g, index in enumerate(model["centers"]):
                y[index] = g
        result = dict(labels=y)
    else:
        totals, _ = aggregate(x, blocks)
        y = route(totals, model["nodes"])
        if len(model["models"]) != model["k"] or y.max() >= model["k"]:
            raise ValueError("Не хватает словаря листа.")
        coords = [None] * len(x)
        pred = np.empty(x.shape, float)
        for g, local in enumerate(model["models"]):
            if list(local["blocks"]) != list(blocks):
                raise ValueError("Словарь не соответствует блокам.")
            ids = np.flatnonzero(y == g)
            if len(ids):
                z = encode(totals[ids], local)
                pred[ids] = decode(z, local)
                for i, row in zip(ids, z, strict=True):
                    coords[i] = row.tolist()
        result = dict(labels=y.tolist(), coordinates=coords, reconstructed=pred.tolist())
    if training and result["labels"] != model["labels"]:
        raise ValueError("Расхождение на обучающей версии.")
    return dict(result, order=order, training=training, k=model["k"], mask=model["mask"])
