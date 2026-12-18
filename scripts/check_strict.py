"""One 60-row fixture where every reduced mask destroys a protected pair."""

import sys
from pathlib import Path

import numpy as np


def compare(checkout):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from ballot.control import full_control
    from ballot.president import recommend
    from ballot.strict import decide, verify_holdout

    sys.path.insert(0, str(checkout / "research/feature_selection/dimensional_selection"))
    from selection_api import fit_counts

    x = np.repeat(100 * np.eye(4, dtype=int), 15, axis=0)
    names = list("ABCD")
    base = full_control(x, names)
    strict = decide(x, names, base)
    if strict["outcome"] != "no_nomination":
        raise ValueError("Остановлено до внешней серии.")
    proposal = recommend(x, names, base)
    hold = verify_holdout(x, names, base, vars(proposal), 401)
    full = fit_counts(x, names, seed_id=401)
    assert strict["mask"] == full["production"] == "FULL"
    assert proposal.mask == full["recommendation"]
    np.testing.assert_array_equal(np.array(strict["labels"]) + 1, full["production_labels"])
    np.testing.assert_array_equal(proposal.labels + 1, full["labels"])
    expected = full["by_dimension"].set_index("mask")
    for item in hold["by_dimension"]:
        r = expected.loc[item["mask"]]
        for k, v in item.items():
            if k != "mask" and v is not None:
                np.testing.assert_allclose(v, r[k], atol=1e-8, rtol=0)
    print(
        "60 rows",
        proposal.mask,
        strict["mask"],
        len(hold["settings"]),
        "holdout draws",
        len(strict["external"]),
        "external",
    )


if __name__ == "__main__":
    compare(Path(sys.argv[1]).resolve())
