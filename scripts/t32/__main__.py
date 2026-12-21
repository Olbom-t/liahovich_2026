"""Run from the root with python -m scripts.t32."""

import argparse
import os
import platform
import sys
from datetime import UTC, datetime
from importlib.metadata import version
from time import perf_counter
from zipfile import ZIP_DEFLATED, ZipFile

import psutil

from .common import ROOT, STORE, URL, configure, read, selected, setup, source, write
from .evidence import check_export, inspect
from .session import browser, launch, reopen, services, session, upload


def package():
    out = ROOT / "T32-results.zip"
    tmp = out.with_suffix(".tmp")
    with ZipFile(tmp, "w", compression=ZIP_DEFLATED) as z:
        for i in selected():
            for mode in ("main", "ha", "cf", "verify"):
                report = STORE / f"case-{i}" / f"report-{mode}.json"
                if report.is_file() and not report.is_symlink():
                    z.write(report, report.relative_to(STORE))
    tmp.replace(out)
    print("Для передачи — T32-results.zip")


def info(case, mode):
    build = ROOT / "T32-build.txt"
    return dict(
        case=case,
        operation=mode,
        build=build.read_text().strip() if build.exists() else "source",
        start_utc=datetime.now(UTC).isoformat(),
        os=platform.system(),
        kernel=platform.version(),
        cpu=platform.processor(),
        logical_cpu=os.cpu_count(),
        ram_mib=psutil.virtual_memory().total / 2**20,
        available_mib=psutil.virtual_memory().available / 2**20,
        boot=psutil.boot_time(),
        python=platform.python_version(),
        packages={p: version(p) for p in ("Django", "numpy", "scipy", "openpyxl", "psutil", "playwright")},
        blas_threads=1,
        cache="no result cache; filesystem cache not cleared",
        runs=[],
        status="started",
    )


def check_baseline(stats, record):
    if "baseline_fingerprint" in stats:
        if record["calls"].get("president.parallel_replays") != 1:
            raise ValueError("Не подтверждён параллельный расчёт.")
        if record["fingerprint"] != stats["baseline_fingerprint"]:
            raise ValueError("Результат отличается от последовательного запуска.")


def run(folder, case, mode, stats):
    from playwright.sync_api import sync_playwright

    source(case)
    auth = setup(folder)
    state = folder / "primary.json"
    if mode == "main":
        passes = ("first", "repeat")
        parent = None
        op = case["branch"]
    else:
        saved = read(state)
        parent = saved["uid"]
        url = saved["version"]
        op = mode
        passes = ("separate",)
        stats["parent_fingerprint"] = saved["fingerprint"]
    exports = []
    with sync_playwright() as pw:
        engine = browser(pw)
        stats["browser"] = engine.version
        before = perf_counter()
        with services(folder) as servers, session(engine, auth, stats) as page:
            stats["startup_and_login_s"] = perf_counter() - before
            if mode == "main":
                start = perf_counter()
                url = upload(page, auth["project"], case)
                stats["upload_map_check_save_s"] = perf_counter() - start
            for index, tag in enumerate(passes):
                if parent:
                    page.goto(f"{URL}/projects/{auth['project']}/votes/jobs/{parent}/")
                elif index:
                    page.goto(url)
                record = dict(attempt=tag, reuse_primary=bool(parent), reuse_input=bool(parent or index))
                stats["runs"].append(record)
                uid = launch(page, servers, folder, op, record, lambda: write(folder / f"report-{mode}.json", stats))
                labels = inspect(folder, uid, case, op, record, parent)
                check_baseline(stats, record)
                exports.append((uid, record, labels))
                if mode == "main" and record["total_s"] > 180:
                    stats["over_target"] = True
                    break
        if mode == "main" and len(exports) == 2:
            first, repeat = stats["runs"]
            if first["fingerprint"] != repeat["fingerprint"] or exports[0][0] == exports[1][0]:
                raise ValueError("Повторы не совпадают или повторно прочитан первый результат")
            stats.update(
                delta_s=repeat["total_s"] - first["total_s"],
                delta_mib=repeat["memory"]["app_peak_mib"] - first["memory"]["app_peak_mib"],
            )
        # Fresh server, queue consumer, login, and browser context. No calculation on reopening.
        with services(folder), session(engine, auth, stats) as page:
            for uid, record, labels in exports:
                path = reopen(page, url, uid, folder, op, record)
                check_export(path, case, op, uid, labels)
                record["reopened_and_export_checked"] = True
        engine.close()
    if stats.get("over_target"):
        stats["status"] = "over_180"
        return
    if mode == "main":
        write(state, dict(uid=exports[0][0], version=url, fingerprint=stats["runs"][0]["fingerprint"]))
    stats["status"] = "ok"


def cli():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "mode", choices=("pair", "extra", "main", "verify", "ha", "cf", "serve", "_worker", "pack", "check")
    )
    parser.add_argument("case", nargs="?")
    args = parser.parse_args()
    mode = args.mode
    cases = selected()
    if mode in ("pair", "extra"):
        from .batch import batch

        if args.case not in ("small", "middle", "large"):
            parser.error("Нужен размер small, middle или large")
        batch(args.case, extended=mode == "extra")
        return
    if mode == "pack":
        package()
        return
    if mode == "check":
        for case in cases.values():
            source(case)
            print(case["id"], case["region"], case["branch"], case["n"])
        return
    if mode in ("serve", "_worker"):
        name = "manual" if mode == "serve" else args.case
        if name not in ("manual", "t07", "parallel-8", "parallel-15", *(f"case-{i}" for i in cases)):
            parser.error("Неверный каталог")
        folder = STORE / name
        configure(folder)
        if mode == "_worker":
            from .worker import worker

            worker(folder)
            return
        credentials = setup(folder)
        with services(folder):
            print(f"{URL}/projects/{credentials['project']}/votes/\nЛогин t32\nПароль {credentials['password']}")
            input("Для остановки нажмите Enter. ")
        return
    if not args.case or not args.case.isdecimal() or int(args.case) not in cases:
        parser.error("Укажите один из ID 15, 20, 2, 1, 8, 7")
    case = cases[int(args.case)]
    if mode not in ("main", "ha", "verify" if case["branch"] == "president" else "cf"):
        parser.error("Проверка не относится к этой ветви")
    folder = STORE / f"case-{case['id']}"
    configure(folder)
    report = folder / f"report-{mode}.json"
    if report.exists() and read(report)["status"] in ("ok", "over_180"):
        print("Замер уже сохранён. Повторно не запускается.")
        package()
        if read(report)["status"] == "over_180":
            sys.exit("Замер превысил 180 с. Передайте результаты.")
        return
    if mode != "main" and not (folder / "primary.json").exists():
        parser.error("Сначала нужен завершённый основной замер этого ID")
    if report.exists():
        sys.exit("Уже есть незавершённый или ошибочный замер. Сначала передайте отчёт командой pack.")
    stats = info(case, mode)
    write(report, stats)
    try:
        run(folder, case, mode, stats)
    except (Exception, KeyboardInterrupt) as exc:
        stats.update(
            status="interrupted" if isinstance(exc, KeyboardInterrupt) else "error", error_type=type(exc).__name__
        )
        import traceback

        stats["location"] = [f"{frame.name}:{frame.lineno}" for frame in traceback.extract_tb(exc.__traceback__)[-8:]]
        raise
    finally:
        write(report, stats)
        package()
    if stats["status"] != "ok":
        sys.exit("Превышено 180 секунд. Остановите серию и передайте результаты.")
    print("OK · проверены сохранение, повторное открытие и XLSX.")


if __name__ == "__main__":
    cli()
