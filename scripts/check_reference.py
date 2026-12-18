"""Small checks against a trusted offline Project_cluster checkout. One process per environment."""
import argparse
import sys
from pathlib import Path
from time import monotonic

import numpy as np
import pandas as pd


def president(root):
    sys.path.insert(0, str(root / "dimensional_selection"))
    from selection_api import evaluate, key, old, setting

    df = pd.read_csv(root / "hellinger_all/15/input.csv")
    x, _ = old.canonical(df.iloc[:, 2:].to_numpy(), list(df.columns[2:]))
    grid, labels = evaluate(x)
    best, reason = setting(grid)
    y = labels[key(best)]
    archive = root / "EV1_receipt2/runs"
    ref = pd.read_csv(archive / "labels/15.csv")
    np.testing.assert_array_equal(df.source_line, ref.source_line)
    np.testing.assert_array_equal(y + 1, ref.full)
    expected = pd.read_csv(archive / "grid/15.csv")
    for row in grid:
        pick = expected[(expected.alg == row["alg"]) & (expected.k == row["k"])].iloc[0]
        for field in ("q", "sil", "H", "M", "c10", "c15", "c20"):
            np.testing.assert_allclose(row[field], pick[field], atol=1e-8, rtol=0)
    if len(grid) != 22 or key(best) != ("hierarchy", 2):
        raise ValueError("ID 15: неожиданное решение")
    from recommend import dimensions, select

    archive = root / "dimensional_validation/results/24"
    native = pd.read_csv(archive / "candidates.csv", dtype={"mask": str})
    replay = pd.read_csv(archive / "replays.csv", dtype={"mask": str})
    _, choices = select(dimensions(native, replay[replay.rep < 4]))
    np.testing.assert_equal(choices.loc[choices.winner, "mask"].item(), "2.13")
    print("ID 24 a18: 2.13 (сохранённые измерения)")
    print("ID 15", len(grid), key(best), reason, np.bincount(y), best["q"])


def duma(root):
    sys.path[:0] = [str(root / name) for name in ("local_coordinates", "hellinger_selection")]
    from experiment import f, select_tree

    from audit import cv, tv

    base = root / "hellinger_all/20"
    df = pd.read_csv(base / "input.csv")
    x = df.iloc[:, 2:].to_numpy()
    arc = pd.read_csv(base / "bank0.csv", dtype={"mask": str})
    if (root / "hellinger_selection/20/tree.npy").exists():
        raise ValueError("Нужен чистый вход без кэша дерева")
    bank, labels, result = select_tree(20, x, list(df.columns[2:]), arc, f.exact_matrix(x, f.atom(14)), 0)
    mask = result["auto"]
    y = labels[mask]
    with np.load(base / "run0.npz") as saved:
        np.testing.assert_equal(mask, str(saved["fixed"]))
        np.testing.assert_array_equal(y, saved["ys"][3])
    blocks = tuple(map(int, mask.split(".")))
    pred = cv(x, blocks, y[None, :], blind=True, modes="G", controls=False)["pred"]
    hits = int((tv(x / x.sum(1, keepdims=True), pred["G3"]) <= 0.1).sum())
    np.testing.assert_equal(hits, 178)
    print("ID 20", len(bank), mask, np.bincount(y), hits)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("branch", choices=("president", "duma"))
    args = parser.parse_args()
    start = monotonic()
    (president if args.branch == "president" else duma)(args.checkout.resolve() / "research/feature_selection")
    print(f"{monotonic() - start:.2f} s")
