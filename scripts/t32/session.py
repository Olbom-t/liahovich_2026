"""Loopback-only UI check through the production browser forms and queue."""

import os
import socket
import subprocess
import sys
from contextlib import contextmanager
from time import perf_counter, sleep

import psutil

from .common import PORT, ROOT, URL, read, source
from .memory import Memory


@contextmanager
def process(folder, name, args):
    with (folder / (name + ".log")).open("ab") as log:
        proc = subprocess.Popen([sys.executable, *args], stdout=log, stderr=subprocess.STDOUT, cwd=ROOT)
        try:
            yield proc
        finally:
            if proc.poll() is None:
                # A Windows venv launcher can have a separate Python child.
                children = psutil.Process(proc.pid).children(recursive=True)
                for child in reversed(children):
                    try:
                        child.terminate()
                    except psutil.NoSuchProcess:
                        pass
                proc.terminate()
                proc.wait(timeout=10)


@contextmanager
def services(folder, *, worker_args=None):
    command = (
        ["-m", "scripts.t32", "_worker", folder.name]
        if worker_args is None
        else ["manage.py", "vote_worker", *worker_args]
    )
    with socket.socket() as test:
        if test.connect_ex(("127.0.0.1", PORT)) == 0:
            raise RuntimeError(f"Порт {PORT} занят. Закройте ручной сеанс T32 перед замером.")
    with (
        process(folder, "worker", command) as w,
        process(folder, "web", ["manage.py", "runserver", f"127.0.0.1:{PORT}", "--noreload"]) as s,
    ):
        for _ in range(300):
            if w.poll() is not None or s.poll() is not None:
                raise RuntimeError("Ошибка старта приложения, проверьте локальные журналы")
            try:
                with socket.create_connection(("127.0.0.1", PORT), timeout=0.3):
                    break
            except OSError:
                sleep(0.1)
        else:
            raise TimeoutError("Не запущен веб-сервер")
        yield s, w


def browser(pw):
    if os.name == "nt":
        return pw.chromium.launch(channel="msedge", headless=True)
    return pw.chromium.launch(executable_path="/usr/bin/chromium", headless=True)


@contextmanager
def session(engine, auth, stats):
    ctx = engine.new_context(service_workers="block")
    errors = dict(external=0, http_errors=0, js_errors=0)
    stats.setdefault("browser_checks", []).append(errors)

    def issue(key):
        errors[key] += 1

    def restrict(route):
        if route.request.url.startswith(URL + "/"):
            return route.continue_()
        issue("external")
        route.abort()

    ctx.route("**/*", restrict)
    page = ctx.new_page()
    page.set_default_timeout(30000)
    page.on("pageerror", lambda exc: issue("js_errors"))
    page.on("response", lambda r: issue("http_errors") if r.status >= 400 else None)
    try:
        page.goto(URL + "/accounts/login/")
        page.locator('[name="username"]').fill("t32")
        page.locator('[name="password"]').fill(auth["password"])
        page.locator('[name="password"]').press("Enter")
        page.wait_for_url(URL + "/")
        yield page
        if any(errors.values()):
            raise RuntimeError("Обнаружена ошибка страницы или внешний запрос")
    finally:
        ctx.close()


def upload(page, project, case):
    path, header, _ = source(case)
    page.goto(f"{URL}/projects/{project}/votes/")
    page.locator("#file").set_input_files(str(path))
    page.locator('[value="upload"]').click()
    page.locator("#map").wait_for()
    page.locator('select[name="branch"]').select_option(case["branch"])
    for key, value in dict(
        campaign="T32", year="2024" if case["branch"] == "president" else "2021", region=case["region"]
    ).items():
        page.locator(f'[name="{key}"]').fill(value)
    for i, name in enumerate(header):
        page.locator(f'[name="role{i}"]').select_option("skip" if i == 0 else "id" if i == 1 else "vote")
        if i >= 2:
            page.locator(f'[name="order{i}"]').fill(str(i - 1))
            if page.locator(f'[name="name{i}"]').input_value() != name.strip():
                raise ValueError("Различаются позиции")
    page.locator('[value="check"]').click()
    page.get_by_text("Данные прошли проверку", exact=True).wait_for()
    page.locator('[value="save"]').click()
    page.wait_for_url("**/votes/versions/*/")
    page.locator(f'button[value="{case["branch"]}"]').wait_for()
    if case["sha256"] not in page.content():
        raise ValueError("В приложении сохранён другой файл")
    return page.url


def launch(page, servers, folder, op, record, checkpoint):
    button = page.locator(f'button[name="operation"][value="{op}"]')
    button.wait_for()
    start_url = page.url
    with Memory(*servers) as memory:
        record["memory"] = memory
        begin = perf_counter()
        button.click()
        page.wait_for_url(lambda u: "/votes/jobs/" in u and u != start_url)
        uid = page.url.rstrip("/").split("/")[-1]
        stamp = folder / (uid + ".json")
        update = 0
        while not stamp.exists():
            if any(s.poll() is not None for s in servers):
                raise RuntimeError("Остановился процесс приложения")
            if perf_counter() - begin >= update:
                update += 15
                record["incomplete_elapsed_s"] = perf_counter() - begin
                status = page.locator(".vote-hint [aria-live]").first
                if status.count():
                    record["last_stage"] = status.inner_text()[:145]
                record["memory"] = memory.copy()
                checkpoint()
                print(f"{op} · {int(perf_counter() - begin)} с · {record.get('last_stage', '')}", flush=True)
                if page.locator("h1").filter(has_text="Ошибка").count():
                    raise RuntimeError("Исполнитель сообщил об ошибке")
            page.wait_for_timeout(200)
        record["memory"] = memory
        record.pop("last_stage", None)
        record.pop("incomplete_elapsed_s", None)
        event = read(stamp)
        record.update(total_s=event["saved"] - begin, stages_s=event["stages_s"], calls=event["calls"])
        if record["total_s"] <= 0:
            raise RuntimeError("Ошибка системного таймера")
    page.locator('a[href$="report.xlsx"]').wait_for()
    if op in ("president", "duma"):
        page.locator("#research summary").wait_for()
        page.wait_for_selector("#vote-sizes .barlayer path")
        page.wait_for_selector("#vote-means .heatmaplayer image")
    record["visible_s"] = perf_counter() - begin
    print(f"{op} · сохранено за {record['total_s']:.3f} с, пик приложения {memory['app_peak_mib']:.1f} МиБ", flush=True)
    return uid


def reopen(page, version, uid, folder, op, record):
    page.goto(version)
    page.locator(f'a[href$="/jobs/{uid}/"]').click()
    page.wait_for_url("**/jobs/" + uid + "/")
    page.locator("h1").filter(has_text="Завершено").wait_for()
    before = perf_counter()
    with page.expect_download(timeout=120000) as event:
        page.locator('a[href$="report.xlsx"]').click()
    target = folder / (uid + ".xlsx")
    event.value.save_as(target)
    record["export_s"] = perf_counter() - before
    return target
