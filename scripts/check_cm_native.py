"""Reproduce the existing positive control once, without the 32 outer fits."""

import sys
from pathlib import Path

import pandas as pd


def compare(checkout):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from ballot.control import full_control
    from ballot.strict import assess

    root = checkout / "research/feature_selection"
    sys.path.insert(0, str(root / "dimensional_selection"))
    import selection_api  # noqa: F401  # Configure the frozen research import paths.
    from study_cm import data

    _, x, names, _ = data(201)
    ref = pd.read_csv(root / "cm1_sufficient/results/201/native.csv", dtype={"mask": str})
    expected = ref.set_index("method").loc["CM1.2-D"]
    result = assess(x, names, full_control(x, names))
    accepted = {k for k, v in result["rows"].items() if v["accepted"]}
    assert result["nomination"] == expected["mask"] and accepted == set(expected.alternatives.split("|"))
    row = result["rows"][result["nomination"]]
    assert row["dim"] == expected["dim"] and row["c10"] == expected["c10"] and row["k"] == expected["k"]
    print("201", len(x), "accepted", len(accepted), "nominee", result["nomination"], "C10", row["c10"])


if __name__ == "__main__":
    compare(Path(sys.argv[1]).resolve())
