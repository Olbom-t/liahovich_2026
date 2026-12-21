"""One isolated benchmark of the presidential primary path against an existing T32 report."""

import argparse
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import psutil
from scripts.t32.__main__ import info, run
from scripts.t32.common import INPUT, ROOT, STORE, configure, read, selected, write


def baseline(report, case):
    if (
        report["case"] != case
        or report["operation"] != "main"
        or report["status"] not in ("ok", "over_180")
        or not report["build"].startswith("488c6a5")
    ):
        raise ValueError("Нужна исходная сводка main из комплекта 488c6a5.")
    first = report["runs"][0]
    if first["seed"] != 401 or first["applied"] != "FULL" or not first["reopened_and_export_checked"]:
        raise ValueError("Условия исходного расчёта не подтверждены.")
    return first


def benchmark(original, i):
    case = selected()[i]
    folder = STORE / f"parallel-{i}"
    report = folder / "report-main.json"
    target = ROOT / f"T33-{i}.zip"
    if folder.exists() or target.exists() or original.resolve() == ROOT:
        raise ValueError("Используйте отдельную чистую папку T33. Не удаляйте прежние результаты.")
    prior = read(original / ".t32" / f"case-{i}" / "report-main.json")
    first = baseline(prior, case)
    data = (original / "t32-input" / f"{i}.csv").read_bytes()
    if sha256(data).hexdigest() != case["sha256"]:
        raise ValueError("Не совпадает исходный файл.")
    if psutil.virtual_memory().available < 4 * 2**30:
        raise MemoryError("Для пробы освободите не менее 4 ГиБ ОЗУ.")
    INPUT.mkdir(exist_ok=True)
    source = INPUT / f"{i}.csv"
    if not source.exists():
        with source.open("xb") as f:
            f.write(data)
    configure(folder)
    stats = info(case, "main")
    stats.update(baseline_fingerprint=first["fingerprint"], baseline_s=first["total_s"], replay_processes=2)
    write(report, stats)
    try:
        run(folder, case, "main", stats)
    except (Exception, KeyboardInterrupt) as exc:
        stats.update(status="interrupted", error_type=type(exc).__name__)
        raise
    finally:
        write(report, stats)
        with ZipFile(target, "x", ZIP_DEFLATED) as z:
            z.write(report, "report-parallel.json")
        print(f"Для передачи — {target.name}")
    print("Результаты совпали. Проверены открытие и XLSX.")
    if stats["status"] == "over_180":
        raise SystemExit("Превышено 180 секунд. Повторять не нужно.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("original", type=Path, help="Папка исходной установки T32")
    benchmark(parser.parse_args().original, 8)
