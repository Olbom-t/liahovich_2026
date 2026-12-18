"""Sample the combined resident memory of explicitly selected local processes."""

import argparse
import json
from time import perf_counter, sleep

import psutil


def observe(pids, seconds):
    roots = {psutil.Process(pid) for pid in pids}
    started = perf_counter()
    peak = {}
    samples = 0
    try:
        while perf_counter() - started < seconds:
            processes = set(roots)
            for root in roots:
                if not root.is_running():
                    raise RuntimeError(f"Завершился процесс {root.pid}. Замер прерван.")
                processes.update(root.children(recursive=True))
            current = {}
            for proc in processes:
                try:
                    current[proc.pid] = proc.memory_info().rss / 2**20
                except psutil.NoSuchProcess:
                    if proc in roots:
                        raise
            total = sum(current.values())
            samples += 1
            if total > peak.get("sampled_peak_mib", -1):
                peak = dict(sampled_peak_mib=total, at_s=perf_counter() - started, by_pid=current)
            sleep(0.1)
    except KeyboardInterrupt:
        pass
    return dict(samples=samples, duration_s=perf_counter() - started, **peak)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int, nargs="+")
    parser.add_argument("--seconds", type=int, default=190)
    args = parser.parse_args()
    if args.seconds <= 0 or min(args.pid) <= 0:
        parser.error("Нужны положительные PID и длительность.")
    print(json.dumps(observe(args.pid, args.seconds)))
