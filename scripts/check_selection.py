"""Compare a single fresh 80-row input with the trusted research checkout, first 4+4 only."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd


def check(root):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from apps.datasets.samples import sample_rows
    from ballot.control import full_control
    from ballot.president import recommend

    sys.path.insert(0, str(root / "research/feature_selection/dimensional_selection"))
    import selection_api as ref
    from recommend import dimensions, select

    data = list(sample_rows())
    names = [s.split("|")[-1].strip() for s in data[0][1:-1]]
    x = np.array([row[1:-1] for row in data[1:]], dtype=np.int64)
    c, order = ref.old.canonical(x, names)
    grid, labs = ref.evaluate(c)
    cfg = ref.key(ref.setting(grid)[0])
    base = labs[cfg]
    trial = full_control(x, names)
    np.testing.assert_array_equal(trial.labels, base)
    np.testing.assert_equal(cfg, (trial.chosen["alg"], trial.chosen["k"]))
    ops = ref.measure_operations(x, cfg)
    bank = ref.nominate(x, ops)
    mult = max(4, len(ref.cm_bank(c, ref.screen(c, base)[0])))
    native, original = ref.measurements(x, cfg, bank, labels0=base, strict_mult=mult)
    result = recommend(x, names, trial, seed_id=401)
    for left, right in zip(result.operations, ops.to_dict("records"), strict=True):
        assert left["s"] == right["s"] and left["operation"] == right["operation"]
        for field in ("delta_Q", "delta_C", "delta_sil", "ARI_base"):
            np.testing.assert_allclose(left[field], right[field], atol=1e-12, rtol=0)
    assert {r["mask"]: r["methods"] for r in result.candidates} == {
        r["mask"]: r["methods"] for r in native.to_dict("records")
    }
    observed = pd.DataFrame(result.trials).set_index(["mask", "model", "rep"])
    batches = []
    for model in ("hyper", "multi"):
        for j in range(4):
            seed = 8121000 + 401000 + j + 100000 * (model == "multi")
            perturbed = ref.old.draw(c, seed, model)[:, np.argsort(order)]
            canonical, _ = ref.old.canonical(perturbed, names)
            grid, _ = ref.evaluate(canonical)
            rows, _ = ref.measurements(perturbed, ref.key(ref.setting(grid)[0]), bank, original, j)
            for record in rows.to_dict("records"):
                actual = observed.loc[record["mask"], model, j]
                assert actual.alg == record["alg"] and actual.k == record["k"]
                for key in ("q", "c10", "sil", "unjustified", "loss", "ari", "J", "weak"):
                    np.testing.assert_allclose(actual[key], record[key], atol=1e-8, rtol=0)
            batches.append(rows.assign(model=model, rep=j))
    candidates, chosen = select(dimensions(native, pd.concat(batches)))
    for actual, expected in ((result.candidates, candidates), (result.decision, chosen)):
        assert {r["mask"]: (r["rank_vector"], r["winner"]) for r in actual} == {
            r["mask"]: (r["rank_vector"], r["winner"]) for r in expected.to_dict("records")
        }
    assert result.mask == chosen.loc[chosen.winner, "mask"].item()
    np.testing.assert_array_equal(result.labels, original[result.mask])
    print("seed_id=401", len(x), cfg, len(result.operations), len(result.candidates), len(result.trials), result.mask)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
