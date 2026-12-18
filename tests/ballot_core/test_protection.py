import numpy as np
import pandas as pd
import pytest

from ballot.distance import tv
from ballot.protection import changes, damage, ha, reliable

from .test_selection import archive


def test_thresholds():
    y = np.arange(20) % 2
    z = y.copy()
    iso = np.zeros(20, bool)
    delta = np.zeros((20, 3))
    delta[0] = [0.01, 0.02, 0.02]
    assert damage(delta, y, z, iso)["harm"] == 0
    delta[0] = [0.02, 0.05, 0.01]
    r = damage(delta, y, z, iso)
    assert r["harm"] == 1 and r["P1"] and not r["hard"]
    z[2] = 1
    assert not damage(delta, y, z, iso)["P1"]
    iso[0] = True
    assert not damage(delta, y, y, iso)["P1"]
    delta[0, 0] = 0.051
    assert damage(delta, y, y, iso)["hard"] == 1
    assert reliable(np.ones(3, bool), np.array([1.0, 0.0, 1.0]), np.array([0.5, 0.5, 0.49]), np.ones(3)).tolist() == [
        True,
        False,
        False,
    ]


def test_ha20():
    base = archive(24).parents[2] / "hellinger_all"
    folder = base / "results"
    summary = pd.read_csv(folder / "summary.csv").set_index(["id", "v"], drop=False)
    trials = pd.read_csv(folder / "trials.csv").query("id==20").to_dict("records")
    a, b = summary.loc[20, 4], summary.loc[20, 3]
    verdict = ha(a, b, trials)
    expected = pd.read_csv(folder / "contrasts.csv").query("id==20 and v==4").iloc[0]
    assert verdict["verdict"] == "Частичное преимущество"
    for field, v in verdict.items():
        assert v == expected[field]
    d = tv(pd.read_csv(base / "20/input.csv").iloc[:, 2:].to_numpy())
    with np.load(base / "20/run0.npz") as saved:
        result = changes(d, *saved["ys"][2:4])
    for key, v in result.items():
        assert v == pytest.approx(a[key])
