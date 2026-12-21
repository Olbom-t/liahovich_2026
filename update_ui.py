"""Offline UI overlay for the Windows T34 kit. Only the files below can change."""

import argparse
import hashlib
import json
import os
import socket
import tempfile
from pathlib import Path

BUILD = "0b45f59b705d88bfdc73e320058efccc681c55b2"
FILES = Path(__file__).resolve().parent / "files"
HASHES = {
    "apps/projects/views.py": (
        "fc6d0b54ba9d8dfd40d6cb37edd14b52dfbb77df412b651b35bdd8fec4d4cf11",
        "ab64a77f166a1a27190c0a9e6b245254c89f712389732b5059515693d9d97ca1",
    ),
    "static/app.css": (
        "1aa1bc9d5fc2aba090a1dec6ff6f53f26a5988aaf623d60391c66e6f7d428184",
        "7e39826395f39aad3b41badc5bf69efc6e77d10279e7de4a1602438ca9222ada",
    ),
    "templates/accounts/lockout.html": (
        "6af66d28aedcf673df2f4bdc63a1fd6e5ca6e154fbf23fbd2986845a9391899e",
        "fb2576216fe3a1f5e1fb541c7d1d7a714ad214fd3ebb6d9a0810f975f4f23a3c",
    ),
    "templates/accounts/login.html": (
        "3ef0186f58cc7dda962d166d63a3b468b9cf898e8baed65b24e62761629454ff",
        "e42c6bae84931665a860a9c53535e642ace8db1db9aaebd91f33483def49e3ea",
    ),
    "templates/accounts/users.html": (
        "57b2279d7465e6e8af594a51e031caddb44d6d3e3751a343a30f62858814d6ee",
        "1ba5cd3fc54ef471adb8bf2ab1c9247c2d3efdeefde0f7e2199a8813a1041eac",
    ),
    "templates/audit/list.html": (
        "07bba7eabc70b0aa0c80c47dd4b22428ddc33e2372f2a9d3861d6f55900cedf7",
        "5e5fad1d6bcdb3f3ac283c77d687bda9dfb5a69c934e355cf9f62331aed33588",
    ),
    "templates/base.html": (
        "5be0d2d59b61e8b1d9c0b91d3f11ec35578bcdf98f92bc1360a40b92c448b6fe",
        "faa7cce4efb9dd016c52b994638c6b6c01906d3689be4d1a8e5687ea996c2ac4",
    ),
    "templates/datasets/apply.html": (
        "b0f0197b716fdc09f24b83d116b80a6d563ae7f1786d2c39c66e5bae694c157c",
        "a0a07118406b9d4fbb63b4d61acf5e035f7ad7bbaf9f5647c03c2a8938ae8eef",
    ),
    "templates/datasets/ballot.html": (
        "48904be43246ef0bd799a65467a12904613307d7965475723ef6baf27999c228",
        "a6cfde65a0336dd2addcfc1d160cf45eead389915fb6e2ff7d5342df8cb1d991",
    ),
    "templates/datasets/compare.html": (
        "78862afce67315b0822ee118fde1429ad1f5d80ee9f9fe5c7922aa97c9971b43",
        "fe0edac59285671a1a1410b76fbfbb562006ae52eb31805a20d7f5200f0aab8b",
    ),
    "templates/datasets/job.html": (
        "28c3d2f8b7159ccb8ab1456f96638156fcc2743d59e226c686bf71e72a542f5b",
        "ac40494daf7106b850019c685a6e815169aaac1bf52e7737a4c7b439604b373a",
    ),
    "templates/datasets/quality.html": (
        "b3775ecb7f1a7e06b9d0e1694ca6f746e5b2c1c60c72d5c473bdd4d79dc48ab3",
        "54e9abda138f93e92e2426088227c0c8d86dfcb16567a4e33ea66914fe158c05",
    ),
    "templates/datasets/upload.html": (
        "52531bd01737b87299856d863c1d4110f323a6e57dac63454d25e1f9d397feb5",
        "ba76ff1425184bb1a110548ce21d0c5dd1b6f2b68ce0f86fd80bbcf5381dd6b3",
    ),
    "templates/datasets/versions.html": (
        "720dad7daca9d56405ba453a00e699fd2445b7d2505a9b3d0c223571eff0df17",
        "2829e6dfe4fd95671098b142691730da9e49ea1731366012c32d97a3cd618da7",
    ),
    "templates/errors/400.html": (
        "ef965ba841109600a84b65ae6ac2431f797b8a62e584249de614fd14712df663",
        "a822df886468a3fae45fe98103fe0a058a8db27dc551461e61eaea4c91a4b793",
    ),
    "templates/errors/403.html": (
        "c56878c5a1e157d295f7461e1197a6ae106c6c2d1679780e96b92ea665f22b3e",
        "7895a5943bc06be8207737f2290c1c7628caffb771313964cfd1c42ec7999fc3",
    ),
    "templates/errors/404.html": (
        "4f2b6899682a939e57c4c7fd0bbb8fee148030e47ef1b7f8d80c5bd3ed1e12c7",
        "b97f95718e19ebb9cd0a5d1a18a161b1974200e3be17edec2a2cbb81e2a574da",
    ),
    "templates/errors/500.html": (
        "c481477f8788d4dedd035a4d9516e3f9c709c8ba44f32e01936b8576bd83dde9",
        "cb27c3aa414875059689c9c4fac38a8a0add7cdecbf48f8848ee0eeb09093472",
    ),
    "templates/includes/mark.html": (None, "c58949601f0904e63ba8d1e58f49440ae1cbbb7430d2ca455d062a368356a461"),
    "templates/projects/dashboard.html": (
        "e643c9f7836fc729d457feca96e8cb8583c6887654cb63a9376f363dac999fd2",
        "41a160bcc6e254b2d967e7f240196742bd9fc04765a9e0b730558ace9efe9fea",
    ),
    "templates/projects/detail.html": (
        "adb5e199d2c7ee5e2dd686b13786934dae36b43f98189d2eb7c4ca367b88b3f5",
        "e1d78254662eb168272d7d31166f88f818cc5166970fa0658029a6d3bf2e078e",
    ),
    "templates/projects/form.html": (
        "2166dcc7ebf459837f65835b8a30b33eb7296ab46698e3f019e44395b7875443",
        "a211c9a64b3ecd1253b70d662de2db6146c6171fdb3c28466276a608710e8d3f",
    ),
    "templates/projects/members.html": (
        "114bf1184a48ca15fc8328b6ce274dd5beb00179cdd4fbace38d6093b99cb95a",
        "5254fcc907697a60276ddad4968191360989f82e4b37571e984265fed2b408c1",
    ),
}


def checksum(path):
    if path.is_symlink():
        raise ValueError(f"Ссылка вместо файла {path}")
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def write(path, data):
    if data is None:
        path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    os.replace(tmp.name, path)


def update(root, undo):
    if (root / "T32-build.txt").read_text().strip() != BUILD:
        raise ValueError("Нужна исходная сборка T34 0b45f59.")
    manifest = root / "T32-files.json"
    backup = root / ".t32" / "ui-backup-dfcca84"
    if root not in backup.resolve().parents:
        raise ValueError("Недопустимый каталог резервной копии")
    with socket.socket() as sock:
        sock.settimeout(0.5)
        if sock.connect_ex(("127.0.0.1", 8137)) == 0:
            raise ValueError("Закройте приложение клавишей Enter и повторите обновление.")
    paths = {name: root / name for name in HASHES}
    for name, p in paths.items():
        if root not in p.resolve().parents or checksum(FILES / name) != HASHES[name][1]:
            raise ValueError(f"Проверьте комплект обновления · {name}")
    current = {name: checksum(p) for name, p in paths.items()}
    dst = 0 if undo else 1
    if all(current[n] == HASHES[n][dst] for n in paths):
        print("Эта версия уже установлена.")
        return
    entries = json.loads(manifest.read_text(encoding="utf-8"))
    before = {}
    after = {}
    for n, p in paths.items():
        if current[n] != HASHES[n][1 - dst] or current[n] != entries.get(n):
            raise ValueError(f"Локальные изменения в {n}. Обновление остановлено.")
        before[p] = p.read_bytes() if current[n] else None
        src = (backup if undo else FILES) / n
        if checksum(src) != HASHES[n][dst]:
            raise ValueError(f"Нет проверенной копии {n}")
        after[p] = src.read_bytes() if HASHES[n][dst] else None
        if after[p] is None:
            entries.pop(n)
        else:
            entries[n] = HASHES[n][dst]
    before[manifest] = manifest.read_bytes()
    if undo:
        original = (backup / manifest.name).read_bytes()
        if json.loads(original) != entries:
            raise ValueError("Состав приложения изменился после обновления.")
        after[manifest] = original
    else:
        for path, data in before.items():
            if data is not None:
                write(backup / path.relative_to(root), data)
        after[manifest] = json.dumps(entries, indent=2, sort_keys=True).encode()
    changed = []
    try:
        for p, data in after.items():
            write(p, data)
            changed.append(p)
        if any(checksum(p) != HASHES[n][dst] for n, p in paths.items()):
            raise ValueError("Проверка обновления не пройдена.")
    except BaseException:
        for p in reversed(changed):
            write(p, before[p])
        raise
    print("Исходный интерфейс восстановлен." if undo else "Интерфейс обновлён. Можно запускать приложение.")


def choose():
    from tkinter import Tk, filedialog

    window = Tk()
    window.withdraw()
    try:
        chosen = filedialog.askopenfilename(
            title="Выберите install_t32.py в папке установленного приложения T34",
            filetypes=[("Установщик T34", "install_t32.py")],
        )
    finally:
        window.destroy()
    if not chosen:
        raise SystemExit("Отменено.")
    return Path(chosen).parent


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", nargs="?", type=Path)
    parser.add_argument("--undo", action="store_true")
    args = parser.parse_args()
    try:
        update((args.folder or choose()).resolve(), args.undo)
    except (OSError, ValueError) as error:
        raise SystemExit(f"Ошибка · {error}") from error
