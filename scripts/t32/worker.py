"""Wall-clock probes, installed only in the isolated benchmark worker."""

from collections import Counter
from contextlib import ExitStack
from time import perf_counter
from unittest.mock import patch

from .common import write


class Stages:
    def __init__(self):
        self.stack = []
        self.times = Counter()
        self.calls = Counter()

    def wrap(self, fn, name):
        def measured(*args, **kwargs):
            key = "publish_" + args[1] if name == "publish" else name
            start = perf_counter()
            self.stack.append(0)
            try:
                return fn(*args, **kwargs)
            finally:
                elapsed = perf_counter() - start
                self.times[key] += elapsed - self.stack.pop()
                self.calls[key] += 1
                if self.stack:
                    self.stack[-1] += elapsed

        return measured


def worker(folder):
    import django

    django.setup()
    from django.core.management import call_command

    from apps.analytics import local_worker as local
    from apps.analytics.management.commands import vote_worker
    from apps.analytics.vote_jobs import PHASES
    from ballot import duma, ha, president, restoration, strict

    run = local.run_next
    publish = local.publish

    def measured_job(*, parallel_replays=False):
        timings = Stages()
        outcome = {}

        def save(job, phase, data):
            publish(job, phase, data)
            if PHASES[job.request_data["operation"]][-1] == phase:
                outcome.update(saved=perf_counter(), job=str(job.uuid))

        with ExitStack() as stack:
            for module, names in (
                (local, ("full_control", "recommend", "dictionary", "verify_holdout", "decide")),
                (president, ("effects", "nominate", "measurements", "replays", "parallel_replays")),
                (duma, ("build", "select_tree")),
                (strict, ("replays", "assess", "external")),
                (ha, ("evaluate", "stream")),
                (restoration, ("evaluate", "predict")),
            ):
                for name in names:
                    key = f"{module.__name__.split('.')[-1]}.{name}"
                    stack.enter_context(patch.object(module, name, timings.wrap(getattr(module, name), key)))
            stack.enter_context(patch.object(local, "publish", timings.wrap(save, "publish")))
            ran = run(parallel_replays=parallel_replays)
            if outcome:
                write(folder / (outcome["job"] + ".json"), dict(**outcome, stages_s=timings.times, calls=timings.calls))
            return ran

    with patch.object(vote_worker, "run_next", measured_job):
        call_command("vote_worker", parallel_replays=folder.name.startswith("parallel-"))
