"""Private T32 workspace. Only aggregate measurement records can leave this directory."""

import csv
import json
import os
import secrets
from hashlib import sha256
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[2]
STORE = ROOT / ".t32"
CASES = json.loads((ROOT / "scripts/t32_cases.json").read_text(encoding="utf-8"))
INPUT = ROOT / "t32-input"
PORT = 8137
URL = f"http://127.0.0.1:{PORT}"


def selected():
    result = {}
    for branch in ("president", "duma"):
        rows = sorted((c for c in CASES if c["branch"] == branch), key=lambda c: c["n"])
        middle = median(c["n"] for c in rows)
        near = min(rows, key=lambda c: (abs(c["n"] - middle), -c["n"]))
        for size, case in zip(("small", "middle", "large"), (rows[0], near, rows[-1]), strict=True):
            result[case["id"]] = dict(case, size=size, median=middle)
    return result


def source(case):
    path = INPUT / f"{case['id']}.csv"
    if sha256(path.read_bytes()).hexdigest() != case["sha256"]:
        raise ValueError(f"Другой файл {path.name}")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        header, *rows = csv.reader(stream)
    width = 4 if case["branch"] == "president" else 14
    if header[:2] != ["source_line", "uik"] or len(header) != width + 2 or len(rows) != case["n"]:
        raise ValueError("Неверные заголовки или число строк")
    return path, header, rows


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def configure(folder):
    folder.mkdir(exist_ok=True, parents=True)
    key = folder / "secret"
    if not key.exists():
        key.write_text(secrets.token_urlsafe(50), encoding="ascii")
    os.environ.update(
        DJANGO_SETTINGS_MODULE="config.settings.development",
        DJANGO_SECRET_KEY=key.read_text(encoding="ascii"),
        DATABASE_URL="sqlite:///" + (folder / "test.sqlite3").as_posix(),
        MEDIA_ROOT=str(folder / "media"),
        DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1",
        OPENBLAS_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
        PYTHONUTF8="1",
    )


def setup(folder):
    import django

    django.setup()
    from django.contrib.auth import get_user_model
    from django.core.management import call_command

    from apps.projects.models import Project, ProjectMembership

    call_command("check")
    call_command("migrate", interactive=False, verbosity=0)
    password = secrets.token_urlsafe(20)
    user, _ = get_user_model().objects.get_or_create(username="t32", defaults={"role": "analyst"})
    user.set_password(password)
    user.save()
    project, _ = Project.objects.get_or_create(name="T32", created_by=user)
    ProjectMembership.objects.get_or_create(project=project, user=user, defaults={"role": "analyst"})
    return dict(password=password, project=str(project.uuid))
