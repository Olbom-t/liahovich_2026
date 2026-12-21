import json
from hashlib import sha256
from zipfile import ZipFile

import pytest
from install_t32 import verify_files
from scripts.t32 import __main__ as runner
from scripts.t32 import batch, common, worker
from scripts.t32.evidence import fingerprint


def test_six_cases():
    assert len({c["id"] for c in common.CASES}) == 24
    cases = common.selected()
    assert {i: r["n"] for i, r in cases.items()} == {15: 188, 20: 186, 2: 1698, 1: 1834, 8: 3985, 7: 4103}
    assert cases[2]["median"] == 1553
    assert cases[1]["median"] == 1654.5
    assert list(batch.commands("middle")) == [("main", "2"), ("main", "1")]
    assert list(batch.commands("small", True)) == [("ha", "15"), ("verify", "15"), ("ha", "20"), ("cf", "20")]
    assert len(list(batch.commands("large"))) == 2


def test_input_integrity(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "INPUT", tmp_path)
    (tmp_path / "20.csv").write_bytes(b"edited")
    with pytest.raises(ValueError, match="Другой файл"):
        common.source(common.selected()[20])


def test_exclusive_seconds(monkeypatch):
    ticks = iter([1, 2, 4, 8])
    monkeypatch.setattr(worker, "perf_counter", lambda: next(ticks))
    stages = worker.Stages()
    nested = stages.wrap(lambda x: x + 1, "inner")
    outer = stages.wrap(lambda x: nested(x), "outer")
    assert outer(10) == 11
    assert stages.times == {"inner": 2, "outer": 5}
    assert not stages.stack


def test_fingerprint():
    def result(seconds, mask="FULL", labels=(1, 0)):
        return {"part": dict(seconds=seconds, mask=mask, labels=labels)}

    expected = fingerprint(result(1))
    assert expected == fingerprint(result(2))
    assert expected != fingerprint(result(1, "1.2"))
    assert expected != fingerprint(result(1, labels=(0, 1)))


def test_return_files(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "STORE", tmp_path / ".t32")
    case = runner.STORE / "case-15"
    case.mkdir(parents=True)
    for name in ("secret", "test.sqlite3", "primary.json", "my.xlsx", "report-notes.json", "web.log"):
        (case / name).write_text("private")
    common.write(case / "report-main.json", dict(status="interrupted"))
    runner.package()
    with ZipFile(tmp_path / "T32-results.zip") as z:
        assert z.namelist() == ["case-15/report-main.json"]
        assert json.loads(z.read(z.namelist()[0]))["status"] == "interrupted"


def test_install_guard(tmp_path):
    (tmp_path / "wheelhouse").mkdir()
    wheel = tmp_path / "wheelhouse" / "test.whl"
    wheel.write_bytes(b"sample")
    common.write(tmp_path / "T32-files.json", {"wheelhouse/test.whl": sha256(b"sample").hexdigest()})
    verify_files(tmp_path)
    wheel.write_bytes(b"truncated")
    with pytest.raises(ValueError):
        verify_files(tmp_path)


def test_stop_after_miss(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "STORE", tmp_path)
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "configure", lambda path: None)
    (tmp_path / "case-15").mkdir()
    common.write(tmp_path / "case-15" / "report-main.json", dict(status="over_180"))
    monkeypatch.setattr(runner.sys, "argv", ["test", "main", "15"])
    with pytest.raises(SystemExit, match="180"):
        runner.cli()
    monkeypatch.setattr(batch, "STORE", tmp_path)
    with pytest.raises(SystemExit, match="успешно"):
        batch.batch("small", True)


def test_parallel_evidence():
    from scripts.t33 import baseline

    case = common.selected()[8]
    record = dict(seed=401, applied="FULL", reopened_and_export_checked=True, fingerprint="original")
    report = dict(case=case, operation="main", status="over_180", build="488c6a5", runs=[record])
    assert baseline(report, case) == record
    with pytest.raises(ValueError):
        baseline(report, common.selected()[15])
    stats = dict(baseline_fingerprint="original")
    with pytest.raises(ValueError, match="параллельный"):
        runner.check_baseline(stats, dict(record, calls={}))
    record["calls"] = {"president.parallel_replays": 1}
    runner.check_baseline(stats, record)
    with pytest.raises(ValueError, match="отличается"):
        runner.check_baseline(stats, dict(record, fingerprint="changed"))


def test_parallel_separate_report(tmp_path, monkeypatch):
    from scripts import t33

    src = tmp_path / "source"
    out = tmp_path / "probe"
    (src / "t32-input").mkdir(parents=True)
    (src / "t32-input/8.csv").write_bytes(b"input")
    case = dict(common.selected()[8], sha256=sha256(b"input").hexdigest())
    record = dict(seed=401, applied="FULL", reopened_and_export_checked=True, fingerprint="original", total_s=230)
    path = src / ".t32/case-8/report-main.json"
    path.parent.mkdir(parents=True)
    common.write(path, dict(case=case, operation="main", status="over_180", build="488c6a5", runs=[record]))
    before = path.read_bytes()
    out.mkdir()
    monkeypatch.setattr(t33, "ROOT", out)
    monkeypatch.setattr(t33, "STORE", out / ".t32")
    monkeypatch.setattr(t33, "INPUT", out / "t32-input")
    monkeypatch.setattr(t33, "configure", lambda f: f.mkdir(parents=True))
    monkeypatch.setattr(t33, "selected", lambda: {8: case})
    monkeypatch.setattr(t33, "info", lambda *args: {})
    monkeypatch.setattr(t33.psutil, "virtual_memory", lambda: type("Memory", (), {"available": 5 * 2**30}))
    monkeypatch.setattr(t33, "run", lambda folder, case, mode, stats: stats.update(status="ok"))
    t33.benchmark(src, 8)
    with ZipFile(out / "T33-8.zip") as z:
        assert z.namelist() == ["report-parallel.json"]
        assert json.loads(z.read(z.namelist()[0]))["baseline_s"] == 230
    assert path.read_bytes() == before
    with pytest.raises(ValueError, match="чистую папку"):
        t33.benchmark(src, 8)
