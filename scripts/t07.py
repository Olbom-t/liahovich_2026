"""Small end-to-end rehearsal using local files, a private database and a real browser."""

import argparse
import csv
import json
import platform
import re
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import psutil
from openpyxl import Workbook
from playwright.sync_api import sync_playwright
from scripts.t32 import common
from scripts.t32.common import ROOT, STORE, URL, configure, selected, setup, source
from scripts.t32.evidence import check_export
from scripts.t32.session import browser, launch, reopen, services, session


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_table(page, path, branch, header=None):
    page.locator("#file").set_input_files(str(path))
    page.locator('[value="upload"]').click()
    page.locator("#map").wait_for()
    page.locator('select[name="branch"]').select_option(branch)
    for key, value in dict(
        campaign="T07", year="2024" if branch == "president" else "2021", region="Севастополь"
    ).items():
        page.locator(f'[name="{key}"]').fill(value)
    if header:
        require(page.locator("#map tbody tr").count() == len(header), "Неполный предпросмотр")
        require("УИК №1" in page.locator("#map tbody").inner_text(), "Нет образца УИК")
        for i, name in enumerate(header):
            page.locator(f'[name="role{i}"]').select_option("skip" if i == 0 else "id" if i == 1 else "vote")
            if i >= 2:
                page.locator(f'[name="order{i}"]').fill(str(i - 1))
                require(page.locator(f'[name="name{i}"]').input_value() == name.strip(), "Позиция не совпала")
    page.locator('[value="check"]').click()
    report = page.locator('[aria-label="Результаты проверки"]')
    report.wait_for()
    return report


def accepted(report, n):
    require(report.locator("dd").all_text_contents() == [str(n), str(n), "0", "0"], "Не совпало число строк")


def correction(page, folder):
    with page.expect_download() as e:
        page.get_by_text("Скачать CSV", exact=True).click()
    path = folder / "sample.csv"
    e.value.save_as(path)
    bad = folder / "fraction.csv"
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f, delimiter=";"))
    require(rows[1][0] == "0001", "Изменился образец")
    rows[1][1] = "0.5"
    with bad.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f, delimiter=";").writerows(rows)
    report = check_table(page, bad, "president")
    issue = report.locator("tbody tr").filter(has_text="Дробная запись")
    cells = issue.first.locator("td").all_text_contents()
    require(cells[1:3] == ["2", "2"] and "целое число" in cells[-1], "Не показаны адрес или способ исправления")
    require(not page.locator('button[value="save"],button[value="control"]').count(), "Доступен ошибочный ввод")
    page.get_by_text("Выбрать другой файл").click()
    accepted(check_table(page, path, "president"), 80)


def import_case(page, folder, case):
    path, header, rows = source(case)
    if case["branch"] == "duma":
        path = folder / "20.xlsx"
        book = Workbook()
        sheet = book.active
        sheet.title = "Голоса"
        sheet.append(header)
        for row in rows:
            sheet.append([int(row[0]), row[1], *map(int, row[2:])])
        book.save(path)
        book.close()
    accepted(check_table(page, path, case["branch"], header), case["n"])
    page.locator('[value="save"]').click()
    page.wait_for_url("**/votes/versions/*/")
    require(sha256(path.read_bytes()).hexdigest() in page.content(), "Сохранён другой файл")
    return page.url


def results(page, case):
    page.wait_for_selector("#vote-sizes .barlayer path")
    page.wait_for_selector("#vote-means .heatmaplayer image")
    text = page.locator("body").inner_text().lower()
    require(
        all(
            v in text
            for v in ("q95", "c10", "силуэт", "группы и назначения", "full" if case["branch"] == "president" else "g3")
        ),
        "Нет показателей",
    )
    key = source(case)[2][-1][1]
    page.locator("#rows input").fill(key)
    page.locator("#rows button").click()
    page.wait_for_url("**?q=*")
    rows = page.locator("#rows + div tbody tr")
    require(rows.count() == 1 and rows.first.locator("td").nth(1).inner_text() == key, "Ошибка поиска")
    return rows.first.locator("td").nth(2).inner_text()


def compare(page, uid):
    page.get_by_text("Сравнить с другим запуском").click()
    page.locator("#other").select_option(value=uid)
    page.get_by_role("button", name="Сравнить", exact=True).click()
    text = page.locator("section.vote-hint").inner_text()
    require(re.search(r"ARI 1[.,]000000", text), "Различаются повторные назначения")


def observe(page, stats):
    def asset(response):
        if response.url.startswith(URL + "/static/") and response.status == 200:
            stats["assets"].add(response.url.split("/")[-1].split("?")[0])
        if response.request.resource_type == "font":
            stats["font_requests"] += 1

    page.on("response", asset)
    page.on("websocket", lambda _: stats.update(websocket=True))


def original_labels(folder, uid, branch):
    """Check all exported assignments against the saved analysis after restarting."""
    phase = "full" if branch == "president" else "tree"
    with closing(sqlite3.connect((folder / "test.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute(
            "SELECT p.payload FROM analytics_votepart p JOIN analytics_votejob j ON p.job_id=j.id "
            "WHERE j.uuid=? AND j.state='done' AND p.phase=?",
            (uid.replace("-", ""), phase),
        ).fetchone()
        require(row, "Нет сохранённого разбиения")
        return json.loads(row[0])["content"]["labels"]


def exercise(folder, stats):
    auth = setup(folder)
    project = f"{URL}/projects/{auth['project']}/"
    saved = {}

    def step(name):
        stats["step"] = name
        print(name, flush=True)

    with sync_playwright() as pw:
        step("Запуск приложения и браузера")
        with services(folder) as servers, browser(pw) as engine, session(engine, auth, stats) as page:
            stats["browser"] = engine.version
            observe(page, stats)
            page.goto(project)
            page.get_by_text("Импорт голосов", exact=True).click()
            step("Дробная запись и исправление")
            correction(page, folder)
            stats["corrected"] = 80
            for i in (15, 20):
                case = selected()[i]
                step(f"ID {i} · импорт и карта столбцов")
                page.goto(project + "votes/")
                url = import_case(page, folder, case)
                ids = []
                groups = []
                for attempt in (1, 2):
                    step(f"ID {i} · запуск {attempt}, графики и поиск")
                    uid = launch(page, servers, folder, case["branch"], {}, lambda: None)
                    ids.append(uid)
                    groups.append(results(page, case))
                    if attempt == 1:
                        page.get_by_text("Версия данных и повторный запуск", exact=False).click()
                        page.wait_for_url(url)
                require(ids[0] != ids[1] and groups[0] == groups[1], "Повтор не подтверждён")
                step(f"ID {i} · сравнение")
                compare(page, ids[0])
                saved[i] = (url, ids)
                stats["compared"].append(i)
        step("Повторный запуск приложения и браузера")
        with services(folder), browser(pw) as engine, session(engine, auth, stats) as page:
            observe(page, stats)
            for i, (url, ids) in saved.items():
                step(f"ID {i} · открытие и выгрузка XLSX")
                page.goto(project)
                page.get_by_text("Сохранённые массивы", exact=True).click()
                page.locator(f'a[href$="/{url.rstrip("/").split("/")[-1]}/"]').click()
                page.wait_for_url(url)
                case = selected()[i]
                labels = []
                for uid in ids:
                    path = reopen(page, url, uid, folder, case["branch"], {})
                    group = results(page, case)
                    y = original_labels(folder, uid, case["branch"])
                    require(int(group) == y[-1] + 1, "Назначение найденной УИК изменилось")
                    check_export(path, case, case["branch"], uid, y)
                    labels.append(y)
                require(labels[0] == labels[1], "Различаются группы в выгрузках")
                stats["exported"].append(i)
    require(
        not stats.get("websocket")
        and {"plotly.min.js", "bootstrap.min.css", "htmx.min.js", "app.css", "vote-charts.js"} <= stats["assets"],
        "Проверьте ресурсы страницы",
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("original", type=Path)
    args = parser.parse_args()
    common.INPUT = args.original.resolve() / "t32-input"
    for i in (15, 20):
        source(selected()[i])
    folder = STORE / "t07"
    configure(folder)
    build = ROOT / "T32-build.txt"
    stats = dict(
        build=build.read_text().strip() if build.exists() else "source",
        os=platform.system(),
        kernel=platform.version(),
        python=platform.python_version(),
        boot=psutil.boot_time(),
        compared=[],
        exported=[],
        assets=set(),
        font_requests=0,
        status="incomplete",
    )
    try:
        exercise(folder, stats)
        stats["status"] = "ok"
    except Exception as exc:
        stats["error"] = type(exc).__name__
        raise
    finally:
        stats["assets"] = sorted(stats["assets"])
        with ZipFile(ROOT / "T07-results.zip", "w") as z:
            z.writestr("checks.json", json.dumps(stats, ensure_ascii=False, indent=2))
        print("Для передачи — T07-results.zip")
    print("OK · обе ветви, повторное открытие и четыре выгрузки XLSX")


if __name__ == "__main__":
    main()
