import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ballot.control import choose, fits, full_control, panel


def test_selection():
    a = dict(alg="medoids", k=3, H=0.5, M=0.5, sil=0.5, c10=0.9, c15=0.9, c20=0.9, bigq=0.15, q=0.1)
    b = {**a, "alg": "hierarchy"}
    assert choose([a, b]) == (b, "C10")
    assert choose([{**a, "M": 0}])[1] == "unsupported_C10"
    assert choose([{**a, "H": 0.8, "M": 0.8}])[1] == "separated"
    assert choose([{**a, "c10": 0.8, "c15": 0.8, "c20": 0.8}])[1] == "compromise"
    with pytest.raises(ValueError):
        choose([])


def test_panel_and_centers():
    assert np.array_equal(panel(384), np.arange(384))
    assert np.array_equal(panel(385), np.sort(np.random.default_rng(104971).permutation(385)[:384]))
    results = dict(fits(np.zeros((60, 60))))
    assert len(results) == 20
    for (_, k), (y, md) in results.items():
        assert k < 60 and np.array_equal(y[md], np.arange(k))
    assert results["medoids", 3][1].tolist() == [0, 1, 2]


@pytest.fixture
def root():
    if "CLUSTER_REFERENCE" not in os.environ:
        pytest.skip("Нужен снимок Project_cluster")
    return Path(os.environ["CLUSTER_REFERENCE"]) / "research/feature_selection"


def test_archived_grid(root):
    for path, alg, k in (("v12/results/grid/02.csv", "medoids", 8), ("EV1_receipt2/runs/grid/15.csv", "hierarchy", 2)):
        winner, reason = choose(pd.read_csv(root / path).to_dict("records"))
        assert (winner["alg"], winner["k"]) == (alg, k)
        if k == 2:
            assert reason == "separated"


def test_new_fit(root):
    df = pd.read_csv(root / "hellinger_all/15/input.csv")
    result = full_control(df.iloc[:, 2:].to_numpy(), list(df.columns[2:]))
    archive = root / "EV1_receipt2/runs"
    grid = pd.read_csv(archive / "grid/15.csv").set_index(["alg", "k"])
    assert len(result.grid) == len(grid) == 22
    for row in result.grid:
        ref = grid.loc[(row["alg"], row["k"])]
        for col in ["q", "worst", "bigq", "sil", "c10", "c15", "c20", "H", "M"]:
            assert row[col] == pytest.approx(ref[col], abs=1e-8, rel=0), (row["alg"], row["k"], col)
    assert (result.chosen["alg"], result.chosen["k"], result.reason) == ("hierarchy", 2, "separated")
    expected = pd.read_csv(archive / "labels/15.csv")
    np.testing.assert_array_equal(df.source_line, expected.source_line)
    np.testing.assert_array_equal(result.labels + 1, expected.full)
    assert np.bincount(result.labels).tolist() == [185, 3]


def test_panel_does_not_trim_assignments(monkeypatch):
    from ballot import control

    x = np.random.default_rng(42).integers(1, 500, size=(385, 4))
    sizes = []
    original = control.fits

    def track(d):
        sizes.append(len(d))
        return original(d)

    monkeypatch.setattr(control, "fits", track)
    fit = control.full_control(x, list("ABCD"))
    assert sizes == [384] * 7 + [385]
    assert len(fit.labels) == sum(g.size for g in fit.geometry.groups) == 385
    assert len(fit.grid) == 22
