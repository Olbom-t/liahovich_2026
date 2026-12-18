import numpy as np
import pandas as pd
import pytest

from ballot.ha import evaluate, original, stream, trials
from ballot.tree_bank import blocks_for

from .test_selection import archive


def case(i):
    folder = archive(24).parents[2] / "hellinger_all" / str(i)
    df = pd.read_csv(folder / "input.csv")
    bank = pd.read_csv(folder / "bank0.csv", dtype={"mask": str})
    with np.load(folder / "run0.npz") as saved:
        y = saved["ys"]
        if i == 20:
            mask = str(saved["fixed"])
            parts = dict(
                tree=dict(
                    mask=mask,
                    blocks=blocks_for(mask, 14),
                    labels=y[3],
                    full=dict(labels=y[2]),
                    source=dict(sources=bank.to_dict("records")),
                )
            )
        else:
            parts = dict(
                full=dict(chosen=bank.iloc[0], labels=y[0]), proposal=dict(mask=str(saved["mask"]), labels=y[1])
            )
    return folder, df.iloc[:, 2:].to_numpy(), list(df.columns[2:]), parts


@pytest.mark.parametrize("i", [15, 20])
def test_pair(i):
    folder, x, names, parts = case(i)
    for h, index in enumerate((1, 5)):
        _, models, seed, _ = stream(x, names, parts, i, h, 0)
        with np.load(folder / f"run{index}.npz") as saved:
            assert int(saved["seed"]) == seed
            for v, (mask, labels) in models.items():
                np.testing.assert_array_equal(labels, saved["ys"][v - 1])
                assert mask == str(saved["chosen"]) if v == 5 else mask == original(parts)[v][0]


def test_partial(monkeypatch):
    folder, x, names, parts = case(20)
    from ballot import ha

    with np.load(folder / "run0.npz") as saved:
        for v, (_mask, labels) in original(parts).items():
            np.testing.assert_array_equal(labels, saved["ys"][v - 1])
        assert original(parts)[4][0] == original(parts)[5][0] == str(saved["chosen"])

    def stop(message):
        if "H 2/4" in message:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        list(trials(x, names, parts, 20, stop))
    monkeypatch.setattr(ha, "trials", lambda *a: [])
    with pytest.raises(ValueError):
        evaluate(x, names, parts, 20)


@pytest.mark.parametrize("i", [15, 20])
def test_all_ha(i):
    folder, x, names, parts = case(i)
    output = evaluate(x, names, parts, i)
    ref = pd.read_csv(folder / "summary.csv", dtype={"mask": str}).set_index("v")
    draws = pd.read_csv(folder / "trials.csv", dtype={"mask": str}).set_index(["v", "model", "rep"])
    checks = pd.read_csv(folder.parent / "results/contrasts.csv").query("id==@i").set_index("v")
    uik = pd.read_csv(folder / "uik.csv.gz")
    for row in output["trials"]:
        saved = draws.loc[row["v"], row["model"], row["rep"]]
        assert saved["mask"] == row["mask"]
        for key in ("seed", "k", "ari", "J", "q", "c10", "sil", "dim", "same", "same_k"):
            assert row[key] == pytest.approx(saved[key], abs=1e-8, rel=0), key
    for row in output["summary"]:
        v = row["v"]
        for key in ("P1", "harm", "hard", "reliable", "ariH", "ariM", "JH", "JM", "sameH", "sameM", "q", "c10", "sil"):
            assert row[key] == pytest.approx(ref.loc[v, key], abs=1e-8, rel=0), key
        for key, field in (("peerH", "JH"), ("peerM", "JM"), ("flags", "reliable")):
            np.testing.assert_allclose(row[key], uik.loc[uik.v == v, field], atol=1e-8, rtol=0)
        if v in checks.index:
            assert row["verdict"] == checks.loc[v, "verdict"]
