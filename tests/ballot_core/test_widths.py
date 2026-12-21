import os
from pathlib import Path

import numpy as np
import pytest

from ballot.coordinates import decode, dictionary, encode, fit_local, matrix
from ballot.distance import checked, rank
from ballot.duma import select_tree
from ballot.selection import nominate
from ballot.tree_bank import complete
from ballot.widths import budgets as actual
from ballot.widths import require, supported


@pytest.mark.parametrize("m", [2, 3, 4, 5, 13, 14, 15])
def test_domain(m):
    x = np.ones((60, m), int)
    atoms = tuple(1 << j for j in range(m))
    if m == 15:
        with pytest.raises(ValueError):
            checked(x, training=True)
        return
    assert checked(x, training=True).shape == (60, m)
    assert rank(atoms, m) == rank(atoms[:-1], m) == m - 1
    assert rank(complete(atoms[:-1], m), m) == m - 1
    if not (supported("president", m) or supported("duma", m)):
        with pytest.raises(ValueError, match="бюджета"):
            nominate(x, [])
    if m == 14:
        b = matrix(atoms)
        assert np.linalg.matrix_rank(b.T @ b - 1 / m) == 13
    else:
        with pytest.raises(ValueError):
            matrix(atoms)


def test_reference_budgets(monkeypatch):
    if not os.getenv("CLUSTER_REFERENCE"):
        pytest.skip("Нужен снимок Project_cluster")
    monkeypatch.syspath_prepend(
        str(Path(os.environ["CLUSTER_REFERENCE"]) / "research/feature_selection/hellinger_selection")
    )
    from routines import budgets

    assert all(actual(i) == budgets(i) for i in range(4, 15))
    assert [budgets(i) for i in [2, 3, 4, 5, 13, 14]] == [[], [1], [1, 2], [3], [3, 6, 9], [3, 6, 9, 12]]


def test_closed_whitelist():
    for m in range(17):
        for branch, minimum in (("president", 4), ("duma", 5)):
            assert supported(branch, m) == (minimum <= m <= 14)
            if not minimum <= m <= 14:
                with pytest.raises(ValueError):
                    require(branch, m)


@pytest.mark.parametrize("m", range(5, 15))
def test_g3_rank_and_fallback(m):
    atoms = tuple(1 << j for j in range(m))
    for d in range(4):
        x = np.eye(m, dtype=int)[: d + 1] * 100
        model = fit_local(x, atoms)
        z = encode(x, model)
        assert z.shape == (d + 1, d)
        assert np.allclose(decode(z, model), x / 100)
    low = fit_local(x, (1, (1 << m) - 2))
    assert len(low["eig"]) == 1
    x = np.ones((60, m), int)
    result = select_tree(x, list(map(str, range(m))), {"FULL": ["full"], f"1.{(1 << m) - 2}": ["pair"]}, 401)
    assert result["reason"] == "empty" and result["mask"] == "FULL"
    g = dictionary(x, result)
    assert g["coordinates"] == [[]] * 60
    assert np.allclose(g["reconstructed"], 1 / m)
