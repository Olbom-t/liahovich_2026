"""Small independent checks on two additional arrays. No cohort or external reselection."""

import json

import numpy as np
import pandas as pd
import pytest

from ballot.control import full_control
from ballot.coordinates import dictionary
from ballot.distance import aggregate, tv
from ballot.metrics import describe
from ballot.protection import changes
from ballot.stability import chance
from ballot.tree import tree

from .test_selection import archive


def test_president_10():
    root = archive(24).parents[2]
    folder = root / "hellinger_all/10"
    df = pd.read_csv(folder / "input.csv")
    fit = full_control(df.iloc[:, 2:].to_numpy(), list(df.columns[2:]))
    with np.load(folder / "run0.npz") as saved:
        np.testing.assert_array_equal(fit.labels, saved["ys"][0])
    grid = pd.read_csv(root / "v12/results/grid/10.csv").set_index(["alg", "k"])
    assert len(df) == 694 and len(grid) == len(fit.grid) == 22
    assert fit.chosen["k"] == 12
    for row in fit.grid:
        ref = grid.loc[row["alg"], row["k"]]
        for field in ("q", "bigq", "worst", "sil", "c10", "c15", "c20", "H", "M"):
            assert row[field] == pytest.approx(ref[field], abs=1e-8, rel=0), (row["alg"], row["k"], field)


def test_fixed_21():
    root = archive(24).parents[2]
    folder = root / "hellinger_all/21"
    x = pd.read_csv(folder / "input.csv").iloc[:, 2:].to_numpy()
    with np.load(folder / "run0.npz") as saved:
        blocks = tuple(map(int, str(saved["fixed"]).split(".")))
        base, expected = saved["ys"][2:4]
    labels, nodes = tree(aggregate(x, blocks)[0])
    np.testing.assert_array_equal(labels, expected)
    ref = pd.read_csv(folder / "summary.csv").set_index("v").loc[4]
    assert len(x) == 588 and ref.r == len(blocks) - 1 == 6 and ref.k == 4
    d = tv(x)
    for record in (describe(x, labels, d).scores, changes(d, base, labels)):
        for field, value in record.items():
            assert value == pytest.approx(ref[field], abs=1e-8, rel=0), field
    trials = pd.read_csv(folder / "trials.csv").query("v==4")
    for row in trials.itertuples():
        with np.load(folder / f"run{1 + row.rep + 4 * (row.model == 'M')}.npz") as saved:
            other = saved["ys"][3]
            assert int(saved["seed"]) == row.seed
        agreement = chance(labels, other, 114500 + row.rep)
        assert agreement.ari == pytest.approx(row.ari, abs=1e-10, rel=0)
        assert agreement.individual.mean() == pytest.approx(row.J, abs=1e-10, rel=0)
    assert len(trials) == 8
    model = dictionary(x, dict(blocks=blocks, labels=labels, nodes=nodes, sizes=np.bincount(labels)))
    frozen = json.loads((root / "local_coordinates/results/G_models.json").read_text())
    for i, current in enumerate(model["models"], 1):
        saved = next(r for r in frozen if r["id"] == 21 and r["group"] == i)
        for key in ("mu", "W", "V", "eig"):
            np.testing.assert_allclose(current[key], saved[key], atol=1e-8, rtol=0)


def test_saved_positive_cm_201():
    from ballot.strict import SLACK, verdict

    root = archive(24).parents[2] / "cm1_sufficient"
    native = pd.read_csv(root / "results/201/native.csv", dtype={"mask": str}).set_index("method").loc["CM1.2-D"]
    trials = pd.read_csv(root / "tables/Полные повторы.csv")
    sample = trials.query("file == 201 and method == 'CM1.2-D'")
    outcome, stats = verdict(native, sample.to_dict("records"))
    assert native["mask"] == "2" and native.c10 == 0 and outcome == "sufficient"
    expected = pd.read_csv(root / "tables/Внешние проверки.csv").query("file == 201 and method == 'CM1.2-D'")
    for row in expected.itertuples():
        actual = stats[row.model]
        assert actual["reduced"] == row.reduced == 16 and actual["passed"]
        for field in ("delta_ARI", "delta_J", *("slack_" + name for name in SLACK)):
            assert actual["bounds"][field] == pytest.approx(getattr(row, field + "_lower"), abs=1e-10, rel=0)


def test_one_leaf_ha():
    from ballot.protection import ha

    path = archive(24).parents[2] / "hellinger_all/results"
    summary = pd.read_csv(path / "summary.csv").set_index(["id", "v"], drop=False)
    trials = pd.read_csv(path / "trials.csv").query("id==10 and v in [3,4]").to_dict("records")
    a, b = summary.loc[10, 4], summary.loc[10, 3]
    actual = ha(a, b, trials)
    expected = pd.read_csv(path / "contrasts.csv").query("id==10 and v==4").iloc[0]
    for key, value in actual.items():
        assert value == (None if pd.isna(expected[key]) else expected[key])
    trials[0]["seed"] += 1
    with pytest.raises(ValueError, match="парность"):
        ha(a, b, trials)


def test_small_integer_ari_and_collapsed_repeat():
    from ballot.stability import adjusted_rand

    labels = np.repeat(np.arange(32, dtype=np.uint8), 2)
    assert adjusted_rand(labels, labels) == 1
    assert adjusted_rand(labels, 31 - labels) == 1
    assert chance(labels, labels * 0, 114500).external_ari == 0
    assert chance(labels * 0, labels, 114500).external_ari is None


def test_incomplete_or_contradictory_cm():
    from ballot.stability import replay_seed
    from ballot.strict import validate_decision, verdict

    from .test_strict import evidence

    candidate = dict(qpath=False, cpath=False, accepted=True)
    records = evidence(15)
    for r in records:
        r.update(mask="2" if r["reduced"] else "FULL", seed=replay_seed(401, r["model"], r["rep"]))
    status, stats = verdict(candidate, records)
    result = dict(
        mask="2", outcome=status, statistics=stats, nomination="2", internal={"2": candidate}, external=records
    )
    validate_decision(result, 401)
    for update in (dict(external=records[:-1]), dict(mask="4"), dict(outcome="improving"), dict(statistics={})):
        with pytest.raises(ValueError):
            validate_decision({**result, **update}, 401)
    with pytest.raises(ValueError):
        validate_decision(result, 402)


def test_primary_evidence_must_match(monkeypatch):
    from ballot import strict
    from ballot.president import recommend

    x = np.repeat(100 * np.eye(4, dtype=int), 15, axis=0)
    names = list("ABCD")
    base = full_control(x, names)
    stored = vars(recommend(x, names, base))
    monkeypatch.setattr(strict, "replays", lambda *args: pytest.fail("Запущена проверочная серия"))
    for change in (
        {"centers": stored["centers"][::-1]},
        {"trials": stored["trials"][:-1]},
        {"decision": [dict(row, rank_vector="0") for row in stored["decision"]]},
    ):
        with pytest.raises(ValueError):
            strict.verify_holdout(x, names, base, {**stored, **change}, 401)
    with pytest.raises(ValueError, match="условия"):
        strict.verify_holdout(x, names, base, stored, 402)
