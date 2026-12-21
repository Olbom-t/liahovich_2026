"""Check the database and re-open the exported workbook outside the measured interval."""

import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from uuid import UUID

from .common import source


def fingerprint(parts):
    stable = {phase: {k: v for k, v in content.items() if k != "seconds"} for phase, content in parts.items()}
    return sha256(json.dumps(stable, sort_keys=True, allow_nan=False).encode()).hexdigest()


def inspect(folder, uid, case, op, record, parent=None, *, uploaded_sha=None):
    with closing(sqlite3.connect((folder / "test.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute(
            """SELECT j.id, j.state, j.request_data, v.source_sha, v.snapshot,
            j.created_at, j.started, j.ended FROM analytics_votejob j
            JOIN datasets_voteversion v ON v.id=j.version_id WHERE j.uuid=?""",
            (UUID(uid).hex,),
        ).fetchone()
        if not row or row[1] != "done" or row[3] != (uploaded_sha or case["sha256"]):
            raise ValueError("Нет завершённого задания этого входа")
        from datetime import datetime

        created, started, ended = map(datetime.fromisoformat, row[5:])
        spec = json.loads(row[2])
        if spec["operation"] != op or spec.get("parent") != parent or spec["seed_id"] != 401:
            raise ValueError("Не совпадают условия запуска")
        record.update(
            queue_s=(started - created).total_seconds(),
            worker_s=(ended - started).total_seconds(),
            protocol=spec["protocol"],
            seed=spec["seed_id"],
        )
        data = json.loads(row[4])
        parts = {
            phase: json.loads(payload)["content"]
            for phase, payload in db.execute(
                "SELECT phase,payload FROM analytics_votepart WHERE job_id=? ORDER BY id", (row[0],)
            )
        }
    record["phase_s"] = {name: part["seconds"] for name, part in parts.items() if "seconds" in part}
    _, header, rows = source(case)
    accepted = data["report"]["accepted"]
    if (
        data["report"]["errors"]
        or data["report"]["excluded"]
        or [name for _, name in data["mapping"]["votes"]] != [h.strip() for h in header[2:]]
    ):
        raise ValueError("Нарушена карта или потеряны строки")
    for item, raw in zip(accepted, rows, strict=True):
        if item["label"] != raw[1] or item["counts"] != list(map(int, raw[2:])):
            raise ValueError("Голоса не совпали")
    record.update(fingerprint=fingerprint(parts), phases=list(parts), accepted=len(accepted))
    if op == "president":
        if parts["proposal"]["applied"] != "FULL":
            raise ValueError("Нет исходного контроля")
        record.update(bank=len(parts["proposal"]["candidates"]), applied="FULL", proposal=parts["proposal"]["mask"])
    if op == "duma":
        record.update(bank=len(parts["tree"]["bank"]), applied=parts["tree"]["mask"])
    if op == "verify":
        decision = parts["strict"]
        record.update(outcome=decision["outcome"], applied=decision["mask"], external_replays=len(decision["external"]))
    if op in ("ha", "cf"):
        record["trial_records"] = len(parts[op]["trials"])
    active = parts.get("strict") or parts.get("tree") or parts.get("full")
    if active:
        record["groups"] = active["chosen"]["k"]
        return active["labels"]
    return None


def check_export(path, case, op, uid, labels):
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=True)
    try:
        if dict(book["Паспорт"].values).get("Запуск") != uid:
            raise ValueError("Выгружен другой запуск")
        name = {"ha": "УИК HA1" if case["branch"] == "president" else "УИК HA3", "cf": "Ошибки УИК"}.get(op, "УИК")
        rows = book[name].iter_rows(min_row=2, values_only=True)
        for i, (row, raw) in enumerate(zip(rows, source(case)[2], strict=True)):
            if row[2 if labels is not None else 1] != raw[1]:
                raise ValueError("Различаются ключи УИК в XLSX")
            if labels is not None and (row[3] != labels[i] + 1 or row[6] != sum(map(int, raw[2:]))):
                raise ValueError("Неверная группа или знаменатель в XLSX")
    finally:
        book.close()
