"""Descriptive comparison only. No fit, model selection or admission decision."""

from collections import Counter
from math import isfinite

PAIRS = ((1, 3), (1, 4), (2, 1), (4, 3), (5, 4))
CRITERIA = {"q": "Q95", "c10": "C10", "sil": "силуэт", "ariH": "ARI H", "ariM": "ARI M", "JH": "J* H", "JM": "J* M"}


def compare_pair(first, second):
    left, right = first["v"], second["v"]
    result = dict(left=left, right=right, winner=None, better=[], worse=[], delta={})
    if not first["admissible"] or not second["admissible"]:
        return dict(result, reason="Разбиение вне 2–80 групп")
    for key, label in CRITERIA.items():
        a, b = first[key], second[key]
        if a is None or b is None or not isfinite(a) or not isfinite(b):
            return dict(result, reason="Показатель недоступен")
        result["delta"][key] = b - a
        if a != b:
            improved = b < a if key == "q" else b > a
            result["better" if improved else "worse"].append(label)
    if result["better"] and result["worse"]:
        return dict(result, reason="Компромисс")
    if result["better"] or result["worse"]:
        return dict(result, winner=right if result["better"] else left, reason="Доминирование по Парето")
    return dict(result, reason="Все критерии совпали")


def paired_ha(first, second):
    """Call only for the same verified snapshot, with the same seed schedule."""
    records = {}
    draws = {}
    for batch, ids in ((first, {1, 2}), (second, {3, 4, 5})):
        summaries = batch["summary"]
        if len(summaries) != len(ids) or {v["v"] for v in summaries} != ids:
            raise ValueError("Разные варианты HA.")
        for item in summaries:
            v = item["v"]
            sizes = Counter(item["labels"])
            if set(sizes) != set(range(item["k"])):
                raise ValueError("Не совпадают размеры разбиения.")
            records[v] = dict(
                item,
                sizes=[sizes[j] for j in range(len(sizes))],
                singletons=sum(n == 1 for n in sizes.values()),
                admissible=2 <= item["k"] <= 80,
                collapsed={"H": 0, "M": 0},
            )
        trials = batch["trials"]
        expected = {(v, h, j) for v in ids for h in "HM" for j in range(4)}
        if len(trials) != len(expected) or {(t["v"], t["model"], t["rep"]) for t in trials} != expected:
            raise ValueError("Неполный набор H/M.")
        for t in trials:
            key = t["model"], t["rep"]
            signature = (t["seed"], t.get("draw_sha"))
            if not signature[1] or draws.setdefault(key, signature) != signature:
                raise ValueError("Не совпадают внешние входы H/M.")
            record = records[t["v"]]
            if t["v"] != 5 and t["mask"] != record["mask"]:
                raise ValueError("Изменён фиксированный состав.")
            if t["k"] == 1:
                record["collapsed"][t["model"]] += 1
    if (records[4]["mask"], records[4]["labels"]) != (records[5]["mask"], records[5]["labels"]):
        raise ValueError("HA5 должна начинаться с закреплённого результата.")
    return dict(
        variants=[records[i] for i in sorted(records)],
        pairs=[compare_pair(records[a], records[b]) for a, b in PAIRS],
        draws=len(draws),
    )
