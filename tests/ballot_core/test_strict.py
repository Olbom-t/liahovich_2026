import json

import numpy as np
import pytest

from ballot import strict
from ballot.control import full_control

from .test_selection import archive, rows


def evidence(count):
    return [
        dict(
            model=m,
            rep=j,
            reduced=j < count,
            ARI=0.8,
            delta_ARI=0,
            delta_J=0,
            gain_Q=0.02,
            gain_C=0.01,
            **{"slack_" + key: 0.0 for key in strict.SLACK},
        )
        for m in ("hyper", "multi")
        for j in range(16)
    ]


def test_verdict():
    r = dict(qpath=True, cpath=False)
    assert strict.verdict(r, evidence(14))[0] == "full"
    assert strict.verdict(r, evidence(15))[0] == "improving"
    assert strict.verdict(dict(qpath=False, cpath=False), evidence(15))[0] == "sufficient"
    with pytest.raises(ValueError):
        strict.verdict(r, evidence(16)[:-1])
    invalid = evidence(16)
    invalid[3]["delta_J"] = np.nan
    with pytest.raises(ValueError):
        strict.verdict(r, invalid)
    invalid[3]["delta_J"] = -1.0
    assert strict.verdict(r, invalid)[0] == "full"


def test_other_mask(monkeypatch):
    x = np.array([[80, 20, 0, 0], [20, 80, 0, 0]] * 30)
    names = list("abcd")
    base = full_control(x, names)
    config = dict(alg="medoids", k=2, qpath=False, cpath=False)
    monkeypatch.setattr(strict, "assess", lambda *args: dict(nomination="2", rows={"2": config}))
    monkeypatch.setattr(strict, "external", lambda *args: evidence(15))
    result = strict.decide(x, names, base)
    assert result["mask"] == "2" and result["chosen"]["alg"] == "medoids"
    assert len(result["centers"]) == 2 and len(result["labels"]) == 60
    monkeypatch.setattr(strict, "external", lambda *args: evidence(14))
    fallback = strict.decide(x, names, base)
    assert fallback["mask"] == "FULL" and fallback["labels"] == base.labels.tolist()


@pytest.mark.parametrize("i,practical", [(22, "1.2.12"), (24, "2.13")])
def test_archive(i, practical):
    outcome = json.loads((archive(i) / "outcome.json").read_text())
    assert outcome["recommendation"] == practical and outcome["production"] == "FULL"
    assert not any("сокращение" in r["cm12"] for r in rows(i, "certificates"))
    if i == 22:
        witness = rows(i, "strict_reselection_witness")
        assert any(sum(r["mask"] == "FULL" for r in witness if r["model"] == m) >= 2 for m in ("hyper", "multi"))
    else:
        assert all(r["native_status"] for r in rows(i, "certificates"))
