import os
from pathlib import Path

import numpy as np
import pytest

from ballot.coordinates import matrix
from ballot.distance import checked, rank
from ballot.selection import nominate
from ballot.tree_bank import complete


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
    if m not in (4, 14):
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

    assert [budgets(i) for i in [2, 3, 4, 5, 13, 14]] == [[], [1], [1, 2], [3], [3, 6, 9], [3, 6, 9, 12]]
