"""Install the Windows acceptance kit from local wheels only."""

import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def verify_files(root):
    manifest = json.loads((root / "T32-files.json").read_text(encoding="utf-8"))
    for name, digest in manifest.items():
        path = root / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Повреждён или отсутствует {name}")
    wheels = {p.relative_to(root).as_posix() for p in (root / "wheelhouse").iterdir()}
    if not wheels or wheels != {n for n in manifest if n.startswith("wheelhouse/")}:
        raise ValueError("Состав каталога wheelhouse не совпадает с комплектом")
    print(f"Проверено файлов — {len(manifest)}")


def install():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or struct.calcsize("P") != 8:
        sys.exit("Требуется CPython 3.12 x64 для Windows.")
    os.chdir(ROOT)
    verify_files(ROOT)
    os.environ["PYTHONUTF8"] = "1"
    python = ROOT / ".venv" / "Scripts" / "python.exe"
    if not python.exists():
        subprocess.run([sys.executable, "-m", "venv", ".venv"], check=True)
    for args in (
        [
            "pip",
            "--isolated",
            "--disable-pip-version-check",
            "install",
            "--no-index",
            "--no-cache-dir",
            "--only-binary=:all:",
            "--find-links=wheelhouse",
            "-r",
            "requirements/t32.txt",
        ],
        ["pip", "--isolated", "--disable-pip-version-check", "check"],
        ["scripts.t32", "check"],
    ):
        subprocess.run([str(python), "-m", *args], check=True)
    print("Офлайн-установка завершена. Закройте другие программы перед проверкой.")


if __name__ == "__main__":
    install()
