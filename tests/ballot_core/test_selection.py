import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ballot.selection import CRITERIA, effects, nominate, rank_rows, select


def archive(i):
    if not os.getenv("CLUSTER_REFERENCE"):
        pytest.skip("Нужны внешние таблицы")
    return Path(os.environ["CLUSTER_REFERENCE"]) / "research/feature_selection/dimensional_validation/results" / str(i)


def rows(i, table):
    return pd.read_csv(archive(i) / (table + ".csv"), dtype={"mask": str, "other": str}).to_dict("records")


def ranks(table):
    return {r["mask"]: (r["rank_vector"], r["winner"]) for r in table}


def test_known_ranks():
    native = rows(24, "candidates")
    curves, choice = select(native)
    assert ranks(curves) == ranks(native)
    assert ranks(choice) == ranks(rows(24, "choice"))


def test_ties():
    src = {k: 0.0 for k in CRITERIA}
    a = dict(src, dim=1, mask="2")
    b = dict(src, dim=1, mask="10", q=-1e-13)
    assert rank_rows([b, a], CRITERIA)[1]["winner"]
    with pytest.raises(ValueError):
        select([])
    with pytest.raises(ValueError):
        select([a, a])
    with pytest.raises(ValueError):
        rank_rows([], CRITERIA)
    full = dict(src, mask="FULL", dim=3, q=-1, sil=1, c10=1)
    assert select([a, full])[1][-1]["winner"]


def test_operations():
    x = np.random.default_rng(42).integers(1, 70, (60, 4))
    ops = effects(x, ("hierarchy", 2))
    assert len(ops) == 16
    assert all(r["harm"] == [r["delta_Q"], -r["delta_C"], -r["delta_sil"]] for r in ops)
    bank = nominate(x, ops)
    assert len(bank) == len(set(bank)) and {"mass", "utility", "variance", "utility_aggregate"} <= set(
        sum(bank.values(), [])
    )
    assert "FULL" not in bank


@pytest.mark.parametrize("i,expected", [(22, "1.2.12"), (24, "2.13")])
def test_practical(i, expected):
    from ballot.selection import practical

    native = rows(i, "candidates")
    replays = rows(i, "replays")
    bare = [{k: v for k, v in r.items() if k not in ("H", "M", "stability", "rank_vector", "winner")} for r in native]
    a, b = practical(bare, replays)
    assert ranks(a) == ranks(native) and ranks(b) == ranks(rows(i, "choice"))
    assert [r["mask"] for r in b if r["winner"]] == [expected]
    assert [r["mask"] for r in rows(i, "by_dimension") if r["practical_default"]] == [expected]
    hold = [{**r, "ari": -1.0} for r in replays if r["rep"] >= 4][::-1]
    learn = [r for r in replays if r["rep"] < 4]
    assert practical(bare, hold + learn[::-1]) == (a, b)
    with pytest.raises(ValueError):
        practical(bare, learn[1:])
    with pytest.raises(ValueError):
        practical(bare, learn + [learn[0]])
