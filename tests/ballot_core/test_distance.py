import numpy as np
import pytest

from ballot.distance import canonical, checked, rank, remap, shares, tv
from ballot.validation import MAX_TOTAL


def test_tv():
    x = [[3, 1, 0, 0], [1, 1, 1, 1], [0, 0, 1, 0]]
    d = tv(x)
    assert d[0, 1] == 0.5 and np.array_equal(d, d.T) and not d.diagonal().any()
    assert (tv(x, (3, 12)) <= d).all()
    assert shares(x, (3,))[1, 0] == 0.5 and rank((1, 2, 4), 4) == rank((1, 2, 4, 8), 4) == 3
    assert rank((3, 12), 4) == 1 and tv([[MAX_TOTAL, 0], [0, MAX_TOTAL]])[0, 1] == 1


@pytest.mark.parametrize("blocks", [(), (0,), (-1,), (3, 2), (16,), (1.0,)])
def test_bad_mask(blocks):
    with pytest.raises(ValueError):
        rank(blocks, 4)


def test_order():
    x = np.tile([8, 1, 1, 2], (60, 1))
    v, order = canonical(x, ["А", "Я", "В", "Г"])
    assert order == (2, 1, 3, 0) and np.array_equal(v[:, np.argsort(order)], x)
    assert remap(remap((1, 6), order), order, True) == (1, 6)
    with pytest.raises(ValueError):
        canonical(x, ["А"] * 4)


@pytest.mark.parametrize("row", [[0, 0], [1, -1], [0.0, 1.0], [MAX_TOTAL, 1], [2**63, 1]])
def test_bad_row(row):
    with pytest.raises(ValueError):
        checked([row])


def test_n():
    for n in (59, 60, 5000, 5001):
        a = np.ones((n, 2), dtype=int)
        if n in (59, 5001):
            with pytest.raises(ValueError):
                checked(a, training=True)
        else:
            assert len(checked(a, training=True)) == n
