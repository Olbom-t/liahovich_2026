import os
from contextlib import contextmanager
from pathlib import Path
from time import sleep

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from apps.analytics.local_worker import recover, run_next


@contextmanager
def lock(path):
    with path.open("a+b") as f:
        try:
            if os.name == "nt":
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise CommandError("Локальный исполнитель уже запущен или файл блокировки недоступен.") from exc
        yield


class Command(BaseCommand):
    help = "Выполнение локальной очереди анализа УИК"

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Выполнить не более одного задания и выйти")

        parser.add_argument(
            "--parallel-replays",
            action="store_true",
            help="Два процесса для повторов H/M основного президентского анализа",
        )

    def handle(self, *args, **options):
        db = settings.DATABASES["default"]
        if db["ENGINE"] != "django.db.backends.sqlite3":
            raise CommandError("Используйте локальную SQLite.")
        path = Path(db["NAME"]).resolve()
        with lock(path.with_suffix(path.suffix + ".worker.lock")):
            recover()
            self.stdout.write("Очередь готова. Для выхода нажмите Ctrl+C.")
            try:
                while True:
                    close_old_connections()
                    ran = run_next(parallel_replays=options["parallel_replays"])
                    if options["once"]:
                        break
                    if not ran:
                        sleep(0.6)
            except KeyboardInterrupt:
                recover()
