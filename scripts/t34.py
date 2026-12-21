"""Offline acceptance of the distribution with real manage.py vote_worker processes."""

import argparse
import json
import platform
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from tempfile import mkdtemp
from uuid import UUID
from zipfile import ZipFile

import psutil
from playwright.sync_api import sync_playwright
from scripts.t07 import compare, correction, import_case, observe, require, results
from scripts.t32.common import ROOT, STORE, URL, configure, selected, setup, source
from scripts.t32.evidence import check_export, inspect
from scripts.t32.memory import Memory
from scripts.t32.session import browser, reopen, services, session, upload


def saved(page, servers, folder, uid, record, click):
    """Poll a separate read-only connection. No stdout in the timed interval."""
    with closing(sqlite3.connect((folder / "test.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            require(all(p.poll() is None for p in servers), "Остановился процесс приложения")
            state, created, ended = db.execute(
                "SELECT state,created_at,ended FROM analytics_votejob WHERE uuid=?", (UUID(uid).hex,)
            ).fetchone()
            if state == "done":
                observed = time.time()

                def utc(value):
                    return datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp()

                end = utc(ended)
                record.update(
                    click_to_created_s=utc(created) - click,
                    click_to_ended_s=end - click,
                    click_to_observed_s=observed - click,
                    ended_to_observed_s=observed - end,
                )
                return end
            require(state in ("queued", "running"), "Ошибка выполнения расчёта")
            page.wait_for_timeout(150)
    raise TimeoutError("Нет завершения за 300 секунд")


def measure(page, servers, folder, case, stats, parallel):
    op = case["branch"]
    record = dict(case=case["id"], mode="parallel" if parallel else "serial", input_sha=case["sha256"])
    stats["runs"].append(record)
    print(f"ID {case['id']} · {record['mode']} · штатный исполнитель", flush=True)
    button = page.locator(f'button[name="operation"][value="{op}"]')
    button.wait_for()
    with Memory(*servers) as memory:
        record["memory"] = memory
        click = time.time()
        begin = time.perf_counter()
        button.click()
        page.wait_for_url("**/votes/jobs/*/")
        uid = page.url.rstrip("/").split("/")[-1]
        end = saved(page, servers, folder, uid, record, click)
        # FULL charts may already be visible while the selection is still running.
        page.locator("h1").filter(has_text="Завершено").wait_for(timeout=90000)
        timing = page.locator("#vote-chart-data[data-timing]").get_attribute("data-timing", timeout=90000)
        page.wait_for_selector("#vote-sizes .barlayer path")
        page.wait_for_selector("#vote-means .heatmaplayer image")
        record["observer_total_s"] = time.perf_counter() - begin
        origin, response, start, charts, frame = [x / 1000 for x in json.loads(timing)]
        record.update(
            ended_to_navigation_s=origin - end,
            navigation_to_response_s=response,
            response_to_plots_s=start - response,
            plotly_s=charts - start,
            charts_to_frame_s=frame - charts,
            ended_to_frame_s=origin + frame - end,
            click_to_frame_s=origin + frame - click,
            clock_delta_s=time.time() - click - (time.perf_counter() - begin),
        )
    uploaded = sha256((folder / "20.xlsx").read_bytes()).hexdigest() if op == "duma" else None
    labels = inspect(folder, uid, case, op, record, uploaded_sha=uploaded)
    results(page, case)
    print(
        f"Сохранение обнаружено за {record['click_to_observed_s']:.3f} с · графики через {record['ended_to_frame_s']:.3f} с после отметки завершения",
        flush=True,
    )
    return uid, record, labels


def exercise(folder, stats, president):
    auth = setup(folder)
    versions = {}
    runs = []
    with sync_playwright() as pw:
        for mode, ids in (("serial", [20, president]), ("parallel", [president]), ("reopen", [])):
            stats["step"] = mode
            args = ["--parallel-replays"] if mode == "parallel" else []
            with (
                services(folder, worker_args=args) as servers,
                browser(pw) as engine,
                session(engine, auth, stats) as page,
            ):
                observe(page, stats)
                stats["browser"] = engine.version
                stats["commands"].append("manage.py vote_worker" + "".join(" " + s for s in args))
                start = f"{URL}/projects/{auth['project']}/votes/"
                if mode == "serial":
                    page.goto(start)
                    correction(page, folder)
                    stats["correction"] = True
                for i in ids:
                    case = selected()[i]
                    if i not in versions:
                        page.goto(start)
                        versions[i] = (
                            upload(page, auth["project"], case)
                            if case["branch"] == "president"
                            else import_case(page, folder, case)
                        )
                    else:
                        page.goto(versions[i])
                    uid, record, labels = measure(page, servers, folder, case, stats, mode == "parallel")
                    if mode == "parallel":
                        old = runs[-1]
                        require(
                            old[2]["fingerprint"] == record["fingerprint"] and old[3] == labels,
                            "Результаты двух режимов различаются",
                        )
                        compare(page, old[1])
                        stats["equal"] = True
                    runs.append((case, uid, record, labels))
                if mode == "reopen":
                    for case, uid, record, labels in runs:
                        version = versions[case["id"]]
                        path = reopen(page, version, uid, folder, case["branch"], record)
                        check_export(path, case, case["branch"], uid, labels)
                        record["export_ok"] = True
                        page.get_by_text("Применить модель к УИК", exact=True).click()
                        page.locator("#target").select_option(version.rstrip("/").split("/")[-1])
                        page.locator('[name="confirm"]').check()
                        page.get_by_text("Назначить без переобучения", exact=True).click()
                        page.wait_for_url("**/votes/jobs/*/")
                        page.locator("h1").filter(has_text="Завершено").wait_for()
                        compare(page, uid)
                        record["reapplied"] = True
                    page.goto(versions[president])
                    page.locator('button[value="president"]').click()
                    page.get_by_text("Отменить расчёт", exact=True).click()
                    page.locator("h1").filter(has_text="Отменено").wait_for()
                    stats["cancelled"] = True
    require(
        not stats.get("websocket")
        and not stats["font_requests"]
        and {"plotly.min.js", "vote-charts.js", "app.css"} <= stats["assets"],
        "Ошибка ресурсов страницы",
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true", help="ID 15 вместо ID 2, только проверка сценария")
    args = parser.parse_args()
    STORE.mkdir(exist_ok=True)
    folder = Path(mkdtemp(prefix="T34 тест ", dir=STORE))
    configure(folder)
    build = ROOT / "T32-build.txt"
    stats = dict(
        status="incomplete",
        build=build.read_text().strip() if build.exists() else "source",
        os=platform.system(),
        kernel=platform.version(),
        started_utc=datetime.now(UTC).isoformat(),
        cpu=platform.processor(),
        cache="fresh analyses, no result reuse, OS cache not flushed",
        blas_threads=1,
        python=platform.python_version(),
        boot=psutil.boot_time(),
        ram_mib=psutil.virtual_memory().total / 2**20,
        cpus=psutil.cpu_count(),
        smoke=args.smoke,
        assets=set(),
        font_requests=0,
        runs=[],
        commands=[],
        step="inputs",
    )
    try:
        president = 15 if args.smoke else 2
        for i in (president, 20):
            source(selected()[i])
        exercise(folder, stats, president)
        stats.update(status="ok", step="done")
    except Exception as exc:
        stats["error"] = type(exc).__name__
        raise
    finally:
        stats["assets"] = sorted(stats["assets"])
        with ZipFile(ROOT / "T34-results.zip", "w") as archive:
            archive.writestr("checks.json", json.dumps(stats, ensure_ascii=False, indent=2, allow_nan=False))
        print("Для передачи — T34-results.zip")
    print("OK · два режима, повторное применение, XLSX, отмена")


if __name__ == "__main__":
    main()
