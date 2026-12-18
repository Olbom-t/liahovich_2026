import numpy as np
import pandas as pd
import pytest

from ballot.duma import select_tree
from ballot.tree_bank import expand

from .test_tree import reference20


def test_id20():
    folder, x, names = reference20()
    bank = expand(x, pd.read_csv(folder / "bank0.csv", dtype={"mask": str}).to_dict("records"))
    result = select_tree(x, names, bank, 1632200000)
    expected = pd.read_csv(folder / "tree_bank.csv", dtype={"mask": str}).set_index("mask")
    assert len(result["bank"]) == len(expected) == 18
    for r in result["bank"]:
        ref = expected.loc[r["mask"]]
        assert ref.k == r["k"]
        if 2 <= ref.k <= 80:
            for field in ("q", "c10", "sil", "unjustified", "loss", "trainH", "trainM", "stability"):
                assert r[field] == pytest.approx(ref[field], abs=1e-8, rel=0), (field, r["mask"])
    with np.load(folder / "run0.npz") as saved:
        assert result["mask"] == str(saved["fixed"])
        np.testing.assert_array_equal(result["labels"], saved["ys"][3])
    assert result["sizes"] == [142, 2, 2, 17, 2, 2, 13, 6]
    record = pd.read_csv(folder.parent / "results/tree_bank.csv").query("id==3 and mask=='FULL'").iloc[0]
    assert record.k == 104


def test_empty():
    x = np.ones((60, 14), int)
    r = select_tree(x, list(map(str, range(14))), {"FULL": ["full"]}, 1636010000)
    assert r["reason"] == "empty" and r["mask"] == "FULL" and not r["decision"] and r["sizes"] == [60]
    assert r["chosen"]["sil"] is None
