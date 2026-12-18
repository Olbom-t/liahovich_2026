import numpy as np
import pandas as pd
import pytest

from ballot.admission import confirm, family, individual, jackknife, pick, screened, sequential, shape_checks, witness
from ballot.distance import canonical, remap, tv
from ballot.protection import margins
from ballot.selection import fixed_fit, mask_key

from .test_selection import archive, rows


def test_thresholds():
    assert len(family()) == 45
    base = dict(q=0.1, c10=0.96, sil=0.5, bigq=0.11, worst=0.18)
    edge = dict(q=0.11, c10=0.94, sil=0.48, bigq=0.12, worst=0.19)
    assert all(shape_checks(edge, base, 0.01).values())
    assert not shape_checks(edge, base, 0.010001)["Q_bound"]
    for n in (12, 32, 96):
        for delta, state in ((-0.02, "uncertain"), (-0.021, "harm"), (-0.019, "NI")):
            assert sequential(np.full((2, n, 2), delta), 45)[0] == state
    assert pick({"1": {"accepted": False, "test": "uncertain"}}, (0, 1, 2, 3)) == "FULL"
    assert confirm(None, None, {}, 45) == {}


def test_early_stop():
    x = np.array([[80, 20, 0, 0], [20, 80, 0, 0]] * 30)
    labels = np.arange(60) % 2
    config = (("medoids", 2), labels)
    events = []
    r = confirm(x, config, {(1, 2): config}, 45, events.append)[1, 2]
    assert len(events) == 24 and r["R"] == 12 and r["test"] == "NI" and r["accepted"]


@pytest.mark.parametrize("i", [22, 24])
def test_native(i):
    root = archive(i).parents[2]
    df = pd.read_csv(root / "hellinger_all" / str(i) / "input.csv")
    labels = pd.read_csv(archive(i) / "labels.csv")
    np.testing.assert_array_equal(labels.source_line, df.source_line)
    y = labels.strict.to_numpy() - 1
    x, order = canonical(df.iloc[:, 2:].to_numpy(), list(df.columns[2:]))
    d = tv(x)
    baseline = margins(d, y)
    core = baseline > 0.02 + 1e-12
    certificates = rows(i, "certificates")
    pool, mult = screened(x, order, d, y, core, [r["mask"] for r in certificates])
    assert mult == 45
    for r in certificates:
        w = tv(x, remap(mask_key(r["mask"]), order, True))
        assert (witness(d, w, y, core) is not None) == (r["native_status"] == "protected_pair"), r["mask"]
    if i == 22:
        table = {r["mask"]: r for r in rows(22, "strict_native")}
        assert set(table) == set(pool)
        assert pick(table, order) == "4.8"
        assert table["4.8"]["selected_native"]
        row = table["1.12"]
        w = tv(x, remap((1, 12), order, True))
        z = fixed_fit(w, (row["alg"], int(row["k"])))[0]
        bad, restored = individual(d, w, y, z, baseline)
        assert (bad, len(restored)) == (row["old_bad"], row["rescued"])
        from scipy.stats import t

        q = pd.read_csv(archive(22) / "candidates.csv").query("mask=='FULL'").iloc[0].q
        upper = row["q"] - q + t.ppf(1 - 0.05 / mult, 7) * np.sqrt(7) * np.std(jackknife(d, z) - jackknife(d, y))
        assert upper == pytest.approx(row["upper"], abs=1e-8, rel=0)


def test_no_nomination():
    from ballot.admission import internal
    from ballot.control import full_control
    from ballot.selection import effects, nominate

    x = np.repeat(100 * np.eye(4, dtype=int), 15, axis=0)
    names = list("ABCD")
    base = full_control(x, names)
    cfg = base.chosen["alg"], base.chosen["k"]
    assert cfg[1] == 4
    bank = nominate(x, effects(x, cfg))
    result = internal(x, names, base, bank)
    assert result["rows"] and all(r["failures"] == "protected_pair" for r in result["rows"].values())
    assert result["nomination"] == result["applied"] == "FULL" and not result["requires_external"]
