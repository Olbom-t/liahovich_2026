import numpy as np
import pandas as pd
import pytest

from ballot import restoration as cv

from .test_ha import case


def test_folds(monkeypatch):
    folder, x, _, parts = case(20)
    blocks = parts["tree"]["blocks"]
    seen = []
    fit = cv.tree

    def track(v):
        seen.append(v)
        return fit(v)

    monkeypatch.setattr(cv, "tree", track)
    pred, missing = cv.predict(x, blocks)
    assert not missing and len(seen) == 8
    fold = cv.folds(len(x))
    totals = cv.aggregate(x, blocks)[0]
    for i, arr in enumerate(seen):
        np.testing.assert_array_equal(arr, totals[fold != i])
    for a in pred.values():
        np.testing.assert_allclose(a.sum(1), 1)
    y = np.zeros(len(x), int)
    y[0] = 1
    conditional, missing = cv.predict(x, blocks, y)
    assert missing == 1
    np.testing.assert_allclose(conditional["G3"][0], cv.shares(x[fold != fold[0]]).mean(0))


def test_matched():
    folder, x, names, parts = case(20)
    root = folder.parents[1] / "coordinates_final/results"
    plan = pd.read_csv(root / "plan.csv").query("id==20").set_index(["model", "rep"])
    ref = pd.read_csv(root / "metrics.csv").query("id==20").set_index(["state", "tag", "model", "rep"])
    means = pd.read_csv(root / "means.csv").query("id==20").set_index(["state", "tag", "model"])
    output = cv.evaluate(x, names, parts["tree"], 20)
    assert [r["hit"] for r in output["original"] if r["state"] != "FIX"] == [155, 178, 181]
    for r in output["original"] + output["trials"]:
        saved = ref.loc[r["state"], r["tag"], r["model"], r["rep"]]
        if r["rep"]:
            assert r["seed"] == plan.loc[r["model"], r["rep"]].seed
        for key in cv.FIELDS:
            if key != "drift" or r["rep"]:
                assert r[key] == pytest.approx(saved[key], abs=1e-8, rel=0), (r["state"], r["tag"], key)
    for r in cv.aggregate_trials(ref.reset_index().query("rep>0").to_dict("records")):
        saved = means.loc[r["state"], r["tag"], r["model"]]
        for key in (*cv.FIELDS, "worst", "passnum"):
            assert r[key] == pytest.approx(saved[key], abs=1e-8, rel=0)
    with pytest.raises(ValueError):
        cv.aggregate_trials(output["trials"][:-1])
