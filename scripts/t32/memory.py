"""Simultaneous sampled RSS. No summing unrelated per-process lifetime maxima."""

from threading import Event, Thread
from time import perf_counter

import psutil


def tree(root):
    return {root, *root.children(recursive=True)}


def resident(processes):
    total = 0
    for p in processes:
        try:
            total += p.memory_info().rss
        except psutil.NoSuchProcess:
            continue
    return total / 2**20


class Memory:
    def __init__(self, web, worker):
        self.web = psutil.Process(web.pid)
        self.worker = psutil.Process(worker.pid)
        self.runner = psutil.Process()
        self.stop = Event()
        self.results = dict(samples=0, app_peak_mib=0, with_browser_peak_mib=0, max_gap_s=0)
        self.error = None
        self.thread = Thread(target=self.watch, daemon=True)

    def watch(self):
        r = self.results
        last = start = perf_counter()
        try:
            while not self.stop.is_set():
                a, b = tree(self.web), tree(self.worker)
                browser = set(self.runner.children(recursive=True)) - a - b
                web, worker = resident(a), resident(b)
                client = resident(browser)
                now = perf_counter()
                r["max_gap_s"] = max(now - last, r["max_gap_s"])
                last = now
                r["samples"] += 1
                if web + worker > r["app_peak_mib"]:
                    r.update(app_peak_mib=web + worker, web_mib=web, worker_mib=worker, at_s=now - start)
                r["with_browser_peak_mib"] = max(r["with_browser_peak_mib"], web + worker + client)
                self.stop.wait(0.1)
        except Exception as exc:
            self.error = exc

    def __enter__(self):
        self.thread.start()
        return self.results

    def __exit__(self, typ, value, tb):
        self.stop.set()
        self.thread.join()
        if not typ and (self.error or not self.results["samples"]):
            raise RuntimeError("Не удалось измерить память") from self.error
