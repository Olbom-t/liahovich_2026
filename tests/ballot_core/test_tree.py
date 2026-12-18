import numpy as np
import pandas as pd
import pytest

from ballot.tree import root_profiles, route, tree

from .test_selection import archive


def reference20():
    base = archive(24).parents[2] / "hellinger_all/20"
    df = pd.read_csv(base / "input.csv")
    return base, df.iloc[:, 2:].to_numpy(), list(df.columns[2:])


def test_tree_full():
    folder, x, _ = reference20()
    y, nodes = tree(x)
    np.testing.assert_array_equal(route(x, nodes), y)
    with np.load(folder / "run0.npz") as f:
        np.testing.assert_array_equal(y, f["ys"][2])


def test_splits():
    for x in ([[3, 5]] * 12, [[1, 2], [8, 1], [9, 1]], [[50, 50], [49, 51], [51, 49], [50, 50]]):
        y, nodes = tree(x)
        assert not y.any() and len(nodes) == 1
    x = [[2, 2], [3, 1]]
    nodes = [
        dict(path="R", axis=[1.0, 0.0], threshold=root_profiles(x)[0][0, 0]),
        dict(path="R0", label=0),
        dict(path="R1", label=1),
    ]
    assert route(x, nodes).tolist() == [0, 1]
    with pytest.raises(ValueError):
        route(x, nodes[:2])
