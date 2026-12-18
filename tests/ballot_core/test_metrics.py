import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ballot.metrics import describe

from .reference import compare, inspect_case


def test_manual():
    a = describe([[4, 0], [3, 1], [0, 4], [0, 4], [0, 4], [0, 4], [2, 2]], [0, 0, 1, 1, 1, 1, 2])
    np.testing.assert_allclose(a.groups[0].mean, [0.875, 0.125])
    assert np.isnan(a.groups[0].upper) and a.groups[0].reason
    assert a.groups[1].upper == 0 and a.scores["c10"] == 4 / 7
    assert a.groups[2].reason and a.silhouettes[-1] == 0 and np.isnan(a.margins[-1])
    assert a.scores["q"] == pytest.approx(0.175) and a.scores["worst"] == 0.25 and a.scores["bigq"] == 0
    assert a.margins[0] == 0.25 and a.margins[1] == 0 and a.scores["unjustified"] == pytest.approx(2 / 7)


def test_single():
    a = describe([[1, 1]] * 9, [0] * 9)
    assert a.reason and np.isnan(a.scores["sil"]) and np.isnan(a.scores["unjustified"]) and a.scores["c10"] == 1
    with pytest.raises(ValueError):
        describe([[1, 1]] * 3, [0, 0, 2])


@pytest.fixture
def research():
    if "CLUSTER_REFERENCE" not in os.environ:
        pytest.skip("Нужен снимок Project_cluster")
    return Path(os.environ["CLUSTER_REFERENCE"]) / "research/feature_selection"


@pytest.mark.parametrize("i", [15, 20])
def test_geometry(research, i):
    manifest = json.loads(Path(__file__).with_name("manifest.json").read_text())[str(i)]
    compare(inspect_case(research, i), manifest)
    folder = research / "hellinger_all"
    summary = pd.read_csv(folder / "results/summary.csv")
    v = manifest["variant"]
    row = summary[(summary.id == i) & (summary.v == v)].iloc[0]
    x = pd.read_csv(folder / str(i) / "input.csv").iloc[:, 2:].to_numpy()
    with np.load(folder / str(i) / "run0.npz") as run:
        result = describe(x, run["ys"][v - 1])
    for key, value in result.scores.items():
        assert value == pytest.approx(row[key], abs=1e-8, rel=0), key
