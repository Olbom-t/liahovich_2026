"""Assignment only. No estimator is fitted on incoming precincts."""

import numpy as np

from ballot.coordinates import decode, encode, matrix
from ballot.distance import aggregate, checked, rank
from ballot.policy import POLICY, TEST_NOTICE, routes_for
from ballot.selection import mask_key
from ballot.tree import route
from ballot.widths import ALGORITHM, NOTICE, STANDARD, require

SCHEMA = "vote-model/1"


def metadata(branch, m, *, campaign=None, technical=False):
    if campaign is not None and "kind" in campaign:
        if branch not in routes_for(campaign, m, technical):
            raise ValueError("Несовместимая процедура модели.")
        out = dict(
            schema="vote-model/3",
            procedure=branch,
            width=m,
            policy=POLICY,
            technical=technical,
            algorithm=ALGORITHM if technical or STANDARD[branch] != m else "original/1",
        )
        if technical or STANDARD[branch] != m:
            out["notice"] = TEST_NOTICE if technical else NOTICE
        return out

    require(branch, m)
    if STANDARD[branch] == m:
        # Preserve the original vote-model/1 digest, including saved application jobs.
        return {"schema": SCHEMA}
    return dict(schema="vote-model/2", algorithm=ALGORITHM, width=m, notice=NOTICE)


def array(value, shape):
    a = np.asarray(value, dtype=float)
    if a.shape != shape or not np.isfinite(a).all():
        raise ValueError("Неверная размерность или значения модели.")
    return a


def validate_structure(model, branch, m):
    if (
        "kind" not in model["campaign"]
        and STANDARD[branch] == m
        and ("algorithm" in model or model.get("width", m) != m)
    ):
        raise ValueError("Несовместимая версия алгоритма.")
    for key, value in metadata(branch, m, campaign=model["campaign"], technical=model.get("technical", False)).items():
        if model.get(key) != value:
            raise ValueError("Несовместимая версия алгоритма.")
    blocks = tuple(model["blocks"])
    r = rank(blocks, m)
    atoms = tuple(1 << i for i in range(m))
    if blocks != (atoms if model["mask"] == "FULL" else mask_key(model["mask"])):
        raise ValueError("Маска не соответствует блокам.")
    k = model["k"]
    if not 1 <= k <= 5000:
        raise ValueError("Некорректное число групп.")
    if branch == "president":
        if (m != 4 or model.get("technical")) and model["mask"] != "FULL":
            raise ValueError("Экспериментальная модель допускает только FULL.")
        if checked(model["medoids"]).shape != (k, m):
            raise ValueError("Неверные размеры медоидов.")
        return
    b = matrix(blocks, m)
    pending = {"R"}
    leaves = {}
    for node in model["nodes"]:
        path = node["path"]
        if path not in pending:
            raise ValueError("Нарушена структура дерева.")
        pending.remove(path)
        if "label" in node:
            if node["label"] in leaves:
                raise ValueError("Повтор листа.")
            leaves[node["label"]] = node["size"]
        else:
            array(node["axis"], (len(blocks),))
            array(node["threshold"], ())
            pending.update((path + "0", path + "1"))
    if pending or set(leaves) != set(range(k)) or len(model["models"]) != k:
        raise ValueError("Несовместимые листья и словари.")
    for g, local in enumerate(model["models"]):
        d = len(local["eig"])
        mu = array(local["mu"], (m,))
        if (
            tuple(local["blocks"]) != blocks
            or d > min(3, r, leaves[g] - 1)
            or np.any(mu < 0)
            or not np.isclose(mu.sum(), 1)
            or np.any(array(local["eig"], (d,)) <= 1e-14)
            or set(local["decoder"]) != {str(j) for j in range(1, d + 1)}
        ):
            raise ValueError("Несовместимый словарь группы.")
        v = array(local["V"], (m, d))
        w = array(local["W"], (len(blocks), d))
        if not np.allclose(b.T @ w, v, atol=1e-10, rtol=0):
            raise ValueError("Кодировщик не соответствует блокам.")
        for j in range(1, d + 1):
            decoder = array(local["decoder"][str(j)], (j, m))
            # The decoder was fitted to these same scores, with full column rank.
            if not np.allclose(decoder @ v[:, :j], np.eye(j), rtol=0, atol=1e-8):
                raise ValueError("Декодер несовместим с локальными осями.")


def model_procedure(model):
    if "kind" in model["campaign"]:
        return model["procedure"]
    return model["campaign"]["branch"]


def compatible(model, campaign, names):
    if campaign != model["campaign"]:
        raise ValueError("Различаются версия модели, кампания или регион.")
    source = model["positions"]
    if len(set(names)) != len(names) or len(names) != len(source) or set(names) != set(source):
        raise ValueError("Не совпадают все подтверждённые позиции бюллетеня.")
    try:
        validate_structure(model, model_procedure(model), len(names))
    except (TypeError, KeyError, IndexError, OverflowError) as exc:
        raise ValueError("Повреждена модель.") from exc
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
    if model_procedure(model) == "president":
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
