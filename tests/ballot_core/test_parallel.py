from dataclasses import asdict

import numpy as np
import pytest

from ballot.control import full_control
from ballot.president import parallel_replays, recommend


def sample():
    return np.random.default_rng(42).integers(1, 70, (60, 4)), list("ABCD")


def test_spawn_matches_serial_recommendation():
    x, names = sample()
    base = full_control(x, names)
    expected = recommend(x, names, base, seed_id=402)
    messages = []
    actual = recommend(x, names, base, seed_id=402, progress=messages.append, parallel=True)
    np.testing.assert_equal(asdict(actual), asdict(expected))
    assert actual.applied == "FULL" and actual.admission == "not_checked"
    for model in "HM":
        for i in range(1, 5):
            assert f"Повтор {model} {i}" in messages


def test_spawn_propagates_stop():
    def stop(message):
        raise RuntimeError("Остановлено")

    x, names = sample()
    with pytest.raises(RuntimeError, match="Остановлено"):
        parallel_replays(x, names, {}, {}, 401, range(1), stop)


def test_spawn_propagates_invalid_replay():
    x, names = sample()
    with pytest.raises(ValueError, match="Нет такого повтора"):
        parallel_replays(x, names, {}, {}, 401, [16])
