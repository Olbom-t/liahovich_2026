"""Small full-process pilots only. Separate SQLite, no production jobs or result cache."""

import argparse
import json
import os
import platform
import sys
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

import psutil

ROOT = Path(__file__).resolve().parents[1]


def cpu_name():
    cpu = platform.processor()
    if not cpu and sys.platform == "linux":
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.partition(":")[2].strip()
    return cpu or platform.machine()


def peak():
    if os.name == "nt":
        return psutil.Process().memory_info().peak_wset / 2**20
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (2**20 if sys.platform == "darwin" else 1024)


def prepare(ref, i):
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.test import Client

    from apps.datasets.versions import save_version
    from apps.projects.models import Project, ProjectMembership
    from ballot.schema import Campaign, Mapping
    from ballot.tables import read_table
    from ballot.validation import validate

    call_command("migrate", interactive=False, verbosity=0)
    user = get_user_model().objects.create_user(username="pilot")
    project = Project.objects.create(name="pilot", created_by=user)
    ProjectMembership.objects.create(user=user, project=project, role="analyst")
    client = Client()
    client.force_login(user)
    branch = "president" if i == 15 else "duma"
    before = perf_counter()
    raw = (ref / "research/feature_selection/hellinger_all" / str(i) / "input.csv").read_bytes()
    expected = json.loads((ROOT / "tests/ballot_core/manifest.json").read_text(encoding="utf-8"))[str(i)]
    if sha256(raw).hexdigest() != expected["input_sha"]:
        raise ValueError("Другой исходный файл")
    table = read_table("input.csv", raw, separator=",", encoding="utf-8-sig")
    mapping = Mapping(1, tuple(enumerate(table.headers[2:], 2)))
    report = validate(table, mapping, branch)
    if not report.eligible or len(report.accepted) != expected["n"]:
        raise ValueError("Не совпадают принятые строки")
    data = save_version(
        dict(
            project=project,
            table=table,
            mapping=mapping,
            report=report,
            filename="input.csv",
            campaign=Campaign(branch, "pilot", 2024 if i == 15 else 2021, "pilot"),
        ),
        raw,
        user,
    )
    return client, project, data, branch, perf_counter() - before


def unit_cost(data, parts, seed):
    """Time isolated components only. No incomplete evidence goes to a job."""
    import numpy as np
    from threadpoolctl import threadpool_limits

    from ballot import ha, president, restoration
    from ballot.distance import aggregate
    from ballot.holdout import REPS
    from ballot.selection import nominate
    from ballot.tree import tree

    x = np.asarray([r["counts"] for r in data["report"]["accepted"]])
    names = [name for _, name in data["mapping"]["votes"]]
    result = {}
    with threadpool_limits(limits=1):
        for h, tag in enumerate("HM"):
            start = perf_counter()
            ha.stream(x, names, parts, seed, h, 0)
            result[f"ha_stream_{tag}"] = perf_counter() - start
        if "tree" in parts:
            selected = parts["tree"]
            blocks = selected["blocks"]
            for h, tag in enumerate("OHM"):
                start = perf_counter()
                raw = x if not h else ha.data_draw(x, names, ha.MODELS[h - 1], 1964000000 + 10000 * seed + 10 * (h - 1))
                states = [None, np.asarray(selected["labels"]), np.zeros(len(x), dtype=int)]
                if h:
                    states.append(tree(aggregate(raw, blocks)[0])[0])
                for labels in states:
                    restoration.predict(raw, blocks, labels)
                result[f"cf_predictions_{tag}"] = perf_counter() - start
        else:
            control = president.full_control(x, names)
            bank = nominate(x, parts["proposal"]["operations"])
            _, baseline = president.measurements(x, control, bank)
            starts = []

            def mark(label):
                if label.startswith("Повтор ") and " · " not in label:
                    starts.append(perf_counter())

            president.replays(x, names, bank, baseline, seed, [REPS[0]], mark)
            a, b = starts
            result.update(holdout_H=b - a, holdout_M=perf_counter() - b)
    print(json.dumps(dict(seed=seed, unit_seconds=result, process_peak_mib=peak())))


def measure(ref, i, units):
    from django.urls import reverse

    from apps.analytics import local_worker as worker
    from apps.analytics.vote_jobs import read_results
    from apps.datasets.versions import digest
    from ballot import duma, president

    client, project, data, op, prep = prepare(ref, i)
    print(
        json.dumps(
            dict(
                id=i,
                os=platform.platform(),
                cpu=cpu_name(),
                threads=os.cpu_count(),
                ram_mib=psutil.virtual_memory().total / 2**20,
                python=platform.python_version(),
                packages={p: version(p) for p in ("Django", "numpy", "scipy")},
                processes=1,
                blas=1,
                read_validate_save=prep,
                initial_peak_mib=peak(),
                sha=data.source_sha,
            )
        ),
        flush=True,
    )
    expected = None
    for attempt in ("first", "repeat"):
        stages = Counter()

        def wrap(fn, name, stages=stages):
            def timed(*args, **kwargs):
                then = perf_counter()
                result = fn(*args, **kwargs)
                stages[name] += perf_counter() - then
                return result

            return timed

        with ExitStack() as stack:
            for module, names in (
                (worker, ("full_control", "publish", "dictionary")),
                (president, ("effects", "measurements", "replays")),
                (duma, ("build", "select_tree")),
            ):
                for name in names:
                    stack.enter_context(patch.object(module, name, wrap(getattr(module, name), name)))
            start = perf_counter()
            response = client.post(
                reverse("projects:vote_start", args=[project.uuid, data.uuid]), dict(operation=op, request_id=uuid4())
            )
            if response.status_code != 302 or not worker.run_next():
                raise RuntimeError("Не запущено")
            job = data.jobs.first()
            if job.state != job.State.DONE:
                raise RuntimeError(job.error)
            saved = perf_counter() - start
            render = perf_counter()
            if client.get(response.url).status_code != 200:
                raise RuntimeError("Нет страницы")
            shown = perf_counter() - render
        parts = read_results(job)
        selected = parts.get("tree") or parts["proposal"]
        fingerprint = digest(
            [(part, partdata["mask"], partdata["labels"], partdata["chosen"]) for part, partdata in parts.items()]
        )
        print(
            json.dumps(
                dict(
                    id=i,
                    run=attempt,
                    save_s=saved,
                    html_s=shown,
                    peak_mib=peak(),
                    bank=len(selected.get("bank") or selected["candidates"]),
                    fingerprint=fingerprint,
                    stages=stages,
                )
            ),
            flush=True,
        )
        if saved > 180 or (expected and fingerprint != expected):
            raise RuntimeError("Превышено время или различаются результаты")
        expected = fingerprint
        if units and attempt == "repeat":
            unit_cost(data.snapshot, parts, job.request_data["seed_id"])
        del parts, selected


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("reference", type=Path)
    parser.add_argument("case", type=int, choices=(15, 20))
    parser.add_argument("--units", action="store_true", help="Один H и M для оценки затрат")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.test"
    import django
    from django.conf import settings
    from django.db import connections

    with TemporaryDirectory() as temp:
        settings.DATABASES["default"]["NAME"] = str(Path(temp) / "pilot.sqlite3")
        django.setup()
        try:
            measure(args.reference, args.case, args.units)
        finally:
            connections.close_all()
