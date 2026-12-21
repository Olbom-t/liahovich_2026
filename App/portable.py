"""Portable offline entry point. State and dependencies live next to App."""

import hashlib
import json
import logging
import os
import secrets
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parent
ROOT = APP.parent
DATA = ROOT / "Data"
LIB = ROOT / "Packages"
PORT = 8137


def unpack():
    manifest = (APP / "wheels.json").read_bytes()
    marker = hashlib.sha256(manifest).hexdigest()
    if LIB.exists():
        stamp = LIB / ".complete"
        if not stamp.is_file() or stamp.read_text() != marker:
            raise RuntimeError(
                "Проверьте папку Packages. Распакуйте чистую копию программы."
            )
        return
    print("Первый запуск. Подготовка локальных библиотек…", flush=True)
    wheels = json.loads(manifest)
    with tempfile.TemporaryDirectory(dir=ROOT, prefix="prepare-") as temp:
        target = Path(temp) / "Packages"
        for i, (name, sha) in enumerate(wheels.items(), 1):
            wheel = ROOT / "Wheels" / name
            if hashlib.sha256(wheel.read_bytes()).hexdigest() != sha:
                raise ValueError(f"Повреждён файл {name}")
            if i % 10 == 0 or i == len(wheels):
                print(f"Библиотеки {i}/{len(wheels)}", flush=True)
            with zipfile.ZipFile(wheel) as archive:
                for item in archive.infolist():
                    name = item.filename
                    if name.split("/")[0].endswith(".data"):
                        if name.split("/")[1] not in ("purelib", "platlib"):
                            continue
                        name = name.split("/", 2)[2]
                    if item.is_dir():
                        continue
                    dest = target / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(archive.read(item))
        (target / ".complete").write_text(marker, encoding="ascii")
        target.rename(LIB)


def configure():
    os.chdir(APP)
    DATA.mkdir(exist_ok=True)
    (APP / "staticfiles").mkdir(exist_ok=True)
    key = DATA / "secret"
    if not key.exists():
        key.write_text(secrets.token_urlsafe(52), encoding="ascii")
    os.environ.update(
        DJANGO_SETTINGS_MODULE="config.settings.portable",
        DJANGO_SECRET_KEY=key.read_text(encoding="ascii"),
        DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1",
        DATABASE_URL="sqlite:///" + (DATA / "uik.sqlite3").as_posix(),
        MEDIA_ROOT=str(DATA / "media"),
        OPENBLAS_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
        NUMEXPR_NUM_THREADS="1",
        LOG_LEVEL="WARNING",
    )


def serve():
    import django

    django.setup()
    from apps.analytics.local_worker import recover, run_next
    from apps.analytics.management.commands.vote_worker import lock
    from apps.projects.models import Project, ProjectMembership
    from django.contrib.auth import get_user_model
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.management import call_command
    from django.core.servers.basehttp import ThreadedWSGIServer, WSGIRequestHandler
    from django.core.wsgi import get_wsgi_application
    from django.db import close_old_connections, connections

    try:
        server = ThreadedWSGIServer(
            ("127.0.0.1", PORT), WSGIRequestHandler, allow_reuse_address=False
        )
    except OSError as exc:
        raise RuntimeError(
            f"Порт {PORT} занят. Закройте предыдущий сеанс приложения."
        ) from exc
    with server, lock(DATA / "uik.worker.lock"):
        call_command("check", verbosity=0)
        call_command("migrate", interactive=False, verbosity=0)
        user, _ = get_user_model().objects.get_or_create(
            username="analyst", defaults={"role": "analyst"}
        )
        password = secrets.token_urlsafe(12)
        user.set_password(password)
        user.save()
        project, _ = Project.objects.get_or_create(name="Анализ УИК", created_by=user)
        ProjectMembership.objects.get_or_create(
            project=project, user=user, defaults={"role": "analyst"}
        )
        recover()
        server.set_app(StaticFilesHandler(get_wsgi_application()))
        logging.getLogger("django.server").setLevel(logging.ERROR)
        stop = threading.Event()

        def worker():
            try:
                while not stop.is_set():
                    close_old_connections()
                    if not run_next():
                        stop.wait(0.6)
            except Exception:
                print("Исполнитель остановлен. Перезапустите приложение.", flush=True)
                raise
            finally:
                connections.close_all()

        queue = threading.Thread(target=worker)
        web = threading.Thread(target=server.serve_forever, daemon=True)
        web.start()
        queue.start()
        try:
            url = f"http://127.0.0.1:{PORT}/"
            print(f"\n{url}\nЛогин: analyst\nПароль: {password}\n", flush=True)
            if os.name == "nt":
                try:
                    os.startfile(url)
                except OSError:
                    print("Откройте указанный адрес в браузере.")
            input("Оставьте это окно открытым. Для остановки нажмите Enter.\n")
        finally:
            stop.set()
            print(
                "Завершение работы. Дождитесь окончания текущего расчёта.", flush=True
            )
            queue.join()
            server.shutdown()
            connections.close_all()


if __name__ == "__main__":
    print("Анализ УИК · запуск локального приложения", flush=True)
    if os.name == "nt":
        unpack()
        sys.path.insert(0, str(LIB))
        sys.path_importer_cache.pop(str(LIB), None)
    configure()
    serve()
