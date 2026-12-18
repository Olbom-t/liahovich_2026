"""Read-only comparison with frozen research outputs. Never imported by the application."""

import json
from hashlib import sha256
from pathlib import Path

import numpy as np
import pandas as pd


def partition(keys, labels):
    keylist = list(keys)
    if len(set(keylist)) != len(keylist):
        raise ValueError("Повтор ключа")
    groups = {}
    for key, label in zip(keylist, labels, strict=True):
        groups.setdefault(int(label), []).append(key)
    return sorted(sorted(g) for g in groups.values())


def digest(data):
    return sha256(data).hexdigest()


def inspect_case(root, i):
    folder = root / "hellinger_all" / str(i)
    p = folder / "input.csv"
    df = pd.read_csv(p, dtype={"uik": str})
    keys = list(zip(df.source_line.tolist(), df.uik, strict=True))
    with np.load(folder / "run0.npz") as run:
        index = {15: 0, 20: 3, 24: 1}[i]
        labels = run["ys"][index]
        mask = {15: "FULL", 20: str(run["fixed"]), 24: str(run["mask"])}[i]
        assert int(run["seed"]) == 0
    groups = partition(keys, labels)
    if i != 20:
        path = "EV1_receipt2/runs/labels/15.csv" if i == 15 else "dimensional_validation/results/24/labels.csv"
        other = pd.read_csv(root / path, dtype={"uik": str})
        assert groups == partition(zip(other.source_line, other.uik, strict=True), other.iloc[:, 2])
        if i == 24:
            saved = json.loads((root / "dimensional_validation/results/24/outcome.json").read_text())
            assert saved["recommendation"] == mask and saved["production"] == "FULL"
    summary = pd.read_csv(root / "hellinger_all/results/summary.csv", dtype={"mask": str})
    row = summary[(summary.id == i) & (summary.v == index + 1)].iloc[0]
    sizes = np.bincount(labels).tolist()
    assert sizes == list(map(int, row.sizes.split())) and row["mask"] == mask
    return dict(
        input_sha=digest(p.read_bytes()),
        partition_sha=digest(json.dumps(groups).encode()),
        n=len(keys),
        width=df.shape[1] - 2,
        mask=mask,
        sizes=sizes,
        algorithm=row.alg,
        variant=index + 1,
    )


def compare(actual, expected):
    for field in expected:
        if actual[field] != expected[field]:
            raise ValueError(f"Расхождение эталона {field}")


if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1]) / "research/feature_selection"
    expected = json.loads(Path(__file__).with_name("manifest.json").read_text())
    for i, case in expected.items():
        compare(inspect_case(root, int(i)), case)
        print(i, case["mask"], case["sizes"])
