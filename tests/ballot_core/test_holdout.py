import numpy as np
import pytest

from ballot.holdout import paired
from ballot.selection import practical

from .test_selection import archive, rows


def test_paired():
    native, replays = rows(24, "candidates"), rows(24, "replays")
    candidates, decision = practical(native, replays)
    result = paired(candidates, decision, [r for r in replays[::-1] if r["rep"] >= 4])
    assert len(result["settings"]) == 24
    expected = {r["mask"]: r for r in rows(24, "by_dimension")}
    for item in result["by_dimension"]:
        for key, value in item.items():
            ref = expected[item["mask"]][key]
            if value is None:
                assert np.isnan(ref)
            elif isinstance(value, float):
                assert value == pytest.approx(ref, abs=1e-8, rel=0)
            else:
                assert value == ref

    def key(r):
        return tuple(r[k] for k in ("mask", "other", "against", "model", "metric"))

    table = {key(r): r for r in rows(24, "comparisons")}
    assert len(table) == len(result["comparisons"]) == 96
    for row in result["comparisons"]:
        for metric in ("delta", "lower", "upper"):
            assert row[metric] == pytest.approx(table[key(row)][metric], abs=1e-8, rel=0)
    with pytest.raises(ValueError, match="парного"):
        paired(candidates, decision, replays[:-1])
    with pytest.raises(ValueError, match="настройка"):
        paired(candidates, decision, replays[:-1] + [{**replays[-1], "k": 999}])


def test_one_holdout_input(monkeypatch):
    import pandas as pd

    from ballot.stability import data_draw, replay_seed

    root = archive(24).parents[2]
    monkeypatch.syspath_prepend(str(root / "hellinger_selection"))
    import frozen

    df = pd.read_csv(root / "hellinger_all/24/input.csv")
    x = df.iloc[:, 2:].to_numpy()
    names = list(df.columns[2:])
    seed = replay_seed(24, "hyper", 4)
    assert seed == 8145004
    np.testing.assert_array_equal(data_draw(x, names, "hyper", seed), frozen.data_draw(x, names, seed, "hyper"))
