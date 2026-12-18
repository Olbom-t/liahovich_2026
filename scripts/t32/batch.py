"""Small, explicit measurement groups. Never advance to the next size automatically."""

import subprocess
import sys

from .common import ROOT, STORE, read, selected


def commands(size, extended=False):
    for i, case in selected().items():
        if case["size"] == size:
            if not extended:
                yield "main", str(i)
            else:
                yield "ha", str(i)
                yield ("verify" if case["branch"] == "president" else "cf"), str(i)


def batch(size, extended=False):
    if size not in ("small", "middle", "large"):
        raise ValueError("Размер small, middle или large")
    steps = list(commands(size, extended))
    if extended:
        for _, i in steps:
            report = STORE / f"case-{i}" / "report-main.json"
            if not report.exists() or read(report)["status"] != "ok":
                sys.exit("Оба основных замера размера должны завершиться успешно.")
    for mode, i in steps:
        print(f"ID {i} · {mode}", flush=True)
        result = subprocess.run([sys.executable, "-m", "scripts.t32", mode, i], cwd=ROOT)
        if result.returncode:
            sys.exit("Серия остановлена. Передайте T32-results.zip и последнее сообщение.")
