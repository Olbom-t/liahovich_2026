import numpy as np
import pandas as pd

from ballot.tree_bank import blocks_for, build, complete, expand

from .test_selection import archive


def test_closure():
    assert complete((1, 2), 4) == (1, 2, 12)
    assert complete((3, 12), 4) == (3, 12)
    x = np.arange(1, 14 * 60 + 1).reshape(60, 14)
    bank = expand(x, [dict(mask="1.2", methods="test"), dict(mask="1.2.16380", methods="duplicate")])
    assert bank["1.2.16380"] == ["duplicate", "test"]
    assert sum("pair_now" in tags for tags in bank.values()) == 6
    assert all(sum(blocks_for(m, 14)) == 16383 for m in bank)


def test_seven():
    base = archive(24).parents[2] / "hellinger_all"
    x = pd.read_csv(base / "7/input.csv").iloc[:, 2:].to_numpy()
    source = pd.read_csv(base / "7/bank0.csv", dtype={"mask": str}).to_dict("records")
    expected = pd.read_csv(base / "results/tree_bank.csv", dtype={"mask": str}).query("id==7")
    assert len(source) == 21
    pool = expand(x, source)
    assert len(pool) == 22 and set(pool) == set(expected["mask"])


def test_clean_bank(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "bank0.csv").write_text("invalid")
    (tmp_path / "tree.npy").write_text("invalid")
    x = np.random.default_rng(42).integers(1, 120, (60, 14))
    bank = build(x, list(map(str, range(14))))
    assert bank["origin"] == "new" and "FULL" in bank["bank"]
    assert not any("archive" in r["methods"] for r in bank["sources"])
