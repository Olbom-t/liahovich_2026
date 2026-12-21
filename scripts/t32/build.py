"""Build a distributable from a clean Git revision and six verified CSVs, without working files."""

import argparse
import json
import subprocess
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from .common import ROOT, selected


def build(reference, wheels):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT)

    if git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("Сначала зафиксируйте изменения исходников")
    revision = git("rev-parse", "HEAD").decode().strip()
    target = ROOT / "UIK-T32.zip"
    payload = {}
    with ZipFile(BytesIO(git("archive", "--format=zip", revision))) as repo:
        for path in repo.namelist():
            if not path.endswith("/") and not path.startswith(".github/"):
                payload[path] = repo.read(path)
    payload["T32-build.txt"] = (revision + "\n").encode()
    for case in selected().values():
        key = str(case["id"])
        raw = (reference / "research/feature_selection/hellinger_all" / key / "input.csv").read_bytes()
        if sha256(raw).hexdigest() != case["sha256"]:
            raise ValueError("Другой файл ID " + key)
        payload[f"t32-input/{key}.csv"] = raw
    files = list(wheels.glob("*.whl"))
    if not files:
        raise ValueError("Нет колёс Windows")
    manifest = {}
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as kit:
        for name, data in payload.items():
            kit.writestr(name, data)
            manifest[name] = sha256(data).hexdigest()
        for f in files:
            name = "wheelhouse/" + f.name
            kit.write(f, name, compress_type=ZIP_STORED)
            manifest[name] = sha256(f.read_bytes()).hexdigest()
        kit.writestr("T32-files.json", json.dumps(manifest, sort_keys=True, indent=2))
    with ZipFile(target) as kit:
        if kit.testzip() is not None:
            raise ValueError("Ошибка проверки ZIP")
    print(target.name, revision, sha256(target.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("reference", type=Path)
    parser.add_argument("wheels", type=Path)
    args = parser.parse_args()
    build(args.reference, args.wheels)
