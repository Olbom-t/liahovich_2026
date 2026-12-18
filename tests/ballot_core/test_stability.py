import os
from pathlib import Path

import numpy as np
import pytest

from ballot.stability import chance, data_draw, replay_seed


def small():
    x = np.random.default_rng(107).integers(0, 20, (60, 4))
    x[0] = [0, 0, 1, 0]
    return x


def test_volume():
    x = small()
    for model in ["hyper", "multi"]:
        seed = replay_seed(401, model, 0)
        out = data_draw(x, list("ABCD"), model, seed)
        np.testing.assert_array_equal(out.sum(1), np.maximum(1, np.rint(x.sum(1) * 0.95)))
        assert np.array_equal(out, data_draw(x, list("ABCD"), model, seed))
    with pytest.raises(ValueError):
        replay_seed(401, "other", 1)


def test_agreement():
    a = np.array([0, 1, 1, 0, 1, 1])
    r = chance(a, 1 - a, 1)
    assert r.ari == 1 and np.allclose(r.individual, 1)
    one = chance(a * 0, a * 0, 1)
    assert one.tree_rank == 0 and one.external_ari is None
    with pytest.raises(ValueError):
        chance(a, a[1:], 1)


def test_vs_frozen(monkeypatch):
    if not os.getenv("CLUSTER_REFERENCE"):
        pytest.skip("Нужен снимок с Numba")
    monkeypatch.syspath_prepend(
        str(Path(os.environ["CLUSTER_REFERENCE"]) / "research/feature_selection/hellinger_selection")
    )
    import frozen

    x = small()
    names = list("ABCD")
    for model in ("hyper", "multi"):
        seed = replay_seed(401, model, 1)
        np.testing.assert_array_equal(data_draw(x, names, model, seed), frozen.data_draw(x, names, seed, model))
    a, b = np.arange(len(x)) % 4, np.arange(len(x)) % 5
    a[0], b[0] = 4, 5
    result = chance(a, b, 91000)
    expected = frozen.chance(a, b, 91000)
    assert expected[0] == result.ari
    np.testing.assert_allclose(result.individual, expected[1], atol=1e-12)
    np.testing.assert_allclose(result.groups, expected[2], atol=1e-12)
