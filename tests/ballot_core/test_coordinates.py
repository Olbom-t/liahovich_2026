import json

import numpy as np
import openpyxl
import pandas as pd

from ballot.coordinates import decode, dictionary, encode, fit_local
from ballot.distance import aggregate
from ballot.tree import tree

from .test_tree import reference20


def test_zero_and_single():
    blocks = tuple(1 << j for j in range(14))
    x = np.eye(14, dtype=int)[:1]
    model = fit_local(x, blocks)
    assert model["eig"] == []
    np.testing.assert_array_equal(decode(encode(x, model), model), x)
    p = np.vstack([x, np.arange(14), np.arange(14)[::-1]])
    assert np.isfinite(fit_local(p, blocks)["V"]).all()


def test_dictionary():
    folder, x, _ = reference20()
    root = folder.parents[1]
    with np.load(folder / "run0.npz") as f:
        blocks = tuple(map(int, str(f["fixed"]).split(".")))
        y = f["ys"][3]
    _, nodes = tree(aggregate(x, blocks)[0])
    result = dictionary(x, dict(blocks=blocks, nodes=nodes, labels=y, sizes=np.bincount(y)))
    path = root / "local_coordinates/results"
    ref = [r for r in json.loads((path / "G_models.json").read_text()) if r["id"] == 20]
    assert len(ref) == len(result["models"]) == 8
    for g, model in enumerate(result["models"]):
        source = next(r for r in ref if r["group"] == g + 1)
        for key in ("mu", "V", "W", "eig"):
            np.testing.assert_allclose(model[key], source[key], atol=1e-8, rtol=0)
        for k, decoder in model["decoder"].items():
            np.testing.assert_allclose(decoder, source["decoder"][k], atol=1e-8, rtol=0)
        p = x[y == g] / x[y == g].sum(1, keepdims=True)
        a = (p - model["mu"]) @ model["V"]
        np.testing.assert_allclose(a, [result["coordinates"][j] for j in np.flatnonzero(y == g)], atol=1e-12)
    restored = np.asarray(result["reconstructed"])
    assert np.min(restored) >= 0 and np.allclose(restored.sum(1), 1)
    df = pd.read_csv(folder / "input.csv")
    book = openpyxl.load_workbook(root.parents[1] / "FINAL/FINAL_RESULTS.xlsx", read_only=True, data_only=True)
    try:
        by_line = {}
        for row in book["УИК"].iter_rows(min_row=4, values_only=True):
            if row[0] == 20:
                by_line[row[1]] = row
            if len(by_line) == len(x):
                break
        assert len(by_line) == 186
        for i, line in enumerate(df.source_line):
            r = by_line[line]
            code = result["coordinates"][i]
            assert r[4] == y[i] + 1 and r[15] == len(code)
            np.testing.assert_allclose(code, r[16 : 16 + len(code)], atol=1e-8, rtol=0)
    finally:
        book.close()
