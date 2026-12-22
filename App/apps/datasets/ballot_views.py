"""One-process, temporary import. Never dispatch legacy analytics for these data."""

import re
from secrets import token_hex
from uuid import UUID, uuid4

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache.backends.locmem import LocMemCache
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.common.access import get_visible_project, require_project_role
from apps.projects.models import ProjectMembership
from ballot.schema import BRANCHES, Campaign, Mapping
from ballot.tables import SEPARATORS, TableError, read_table
from ballot.validation import check_map, validate
from ballot.widths import EXPERIMENTAL, NOTICE

from .models import VoteVersion
from .versions import save_version, verified

drafts = LocMemCache("votes-v1", {"TIMEOUT": 900, "OPTIONS": {"MAX_ENTRIES": 4, "CULL_FREQUENCY": 4}})
roles = {"skip": "Пропустить", "id": "УИК", "vote": "Голоса", "total": "Итого"}


def position_type(title):
    if re.search(r"%|процент|явка|недействительн|служебн", title, re.I):
        return None
    if re.match(r"^(?:\d+[.)]\s*)?(?:(?:всероссийская )?политическая )?партия\b", title, re.I):
        return "duma"
    if re.fullmatch(r"[А-ЯЁ][а-яё-]+ [А-ЯЁ][а-яё-]+ [А-ЯЁ][а-яё-]+(?:ич|на)", title):
        return "president"
    return None


def columns(table, post):
    types = [position_type(h.strip()) for h in table.headers]
    order = 0
    for i, header in enumerate(table.headers):
        title = header.strip()
        role = {"уик": "id", "uik": "id", "номер уик": "id", "итого": "total"}.get(title.casefold(), "skip")
        prefix, sep, suffix = title.partition("|")
        if (
            sep
            and prefix.strip().casefold() == "голоса"
            and not re.search(r"%|процент|явка|недействительн|служебн", title, re.I)
        ):
            role = "vote"
            title = suffix.strip()
        elif (
            types[i]
            and types.count(types[i]) >= 4
            and all(re.fullmatch(r"[0-9]+", str(row[i]).strip()) for _, row in table.rows[:3])
        ):
            role = "vote"
        if role == "vote":
            order += 1
        yield dict(
            index=i,
            header=header,
            examples=[row[i] for _, row in table.rows[:3]],
            role=post.get(f"role{i}", role),
            name=post.get(f"name{i}", title),
            order=post.get(f"order{i}", str(order) if role == "vote" else ""),
        )


def confirmed(cols, post):
    by_role = {r: [] for r in roles}
    votes = []
    for c in cols:
        i = c["index"]
        role = c["role"]
        if role not in roles or len(post.getlist(f"role{i}")) != 1:
            raise ValueError(f"Столбец {i + 1}. Выберите ровно одну роль.")
        by_role[role].append(i)
        if role == "vote":
            if not re.fullmatch("[0-9]{1,2}", c["order"]):
                raise ValueError(f"Столбец {i + 1}. Укажите номер позиции в бюллетене.")
            votes.append((int(c["order"]), i, c["name"].strip()))
    if len(by_role["id"]) != 1 or len(by_role["total"]) > 1:
        raise ValueError("Нужен один столбец УИК и не более одного итога.")
    votes.sort()
    if [v[0] for v in votes] != list(range(1, len(votes) + 1)):
        raise ValueError("Пронумеруйте позиции от 1 без повторов и пропусков.")
    mapping = Mapping(by_role["id"][0], tuple((i, s) for _, i, s in votes), next(iter(by_role["total"]), None))
    check_map(mapping, len(cols))
    if post.get("branch") not in BRANCHES or not re.fullmatch("[1-9][0-9]{3}", post.get("year", "")):
        raise ValueError("Выберите вид выборов и укажите год из четырёх цифр.")
    name = post.get("campaign", "").strip()
    region = post.get("region", "").strip()
    if not name or not region or max(len(name), len(region)) > 200:
        raise ValueError("Заполните название кампании и регион, до 200 символов в каждом поле.")
    return Campaign(post["branch"], name, int(post["year"]), region), mapping


def control_preview(ctx, post):
    campaign, mapping, report = ctx["campaign"], ctx["mapping"], ctx["report"]
    if not report.eligible:
        return
    if campaign.branch != "president":
        ctx["unavailable"] = "Для думской ветви сохраните версию и запустите расчёт дерева и G3."
        return
    if len(report.accepted) > 384:
        ctx["unavailable"] = "Для живого показа доступно до 384 принятых УИК. Данные не сокращены."
        return
    if any(sum(row.counts) >= 10**9 for row in report.accepted):
        ctx["unavailable"] = "Объём голосов превышает возможности генератора гипергеометрических выборок NumPy."
        return
    table = ctx["table"]
    proof = repr((ctx["token"], table.sheet, table.encoding, table.separator, table.header_line, campaign, mapping))
    ctx["proof"] = salted_hmac("votes-control", proof, algorithm="sha256").hexdigest()
    if post.get("action") != "control":
        return
    if not constant_time_compare(post.get("proof", ""), ctx["proof"]):
        raise ValueError("Настройки изменились. Подтвердите их повторно перед расчётом.")
    from ballot.control import full_control

    rows = report.accepted
    result = full_control([p.counts for p in rows], [name for _, name in mapping.votes])
    ctx.update(
        result=result,
        assignments=[(row, int(label) + 1) for row, label in zip(rows, result.labels, strict=True)],
        centers=[rows[i].line for i in result.centers],
        unsupported=result.reason.startswith("unsupported_"),
        coverage=100 * result.chosen["c10"],
    )


def preview(request, ctx):
    post = request.POST
    action = post.get("action")
    key = f"votes-{request.user.pk}-{ctx['project'].uuid}-{request.session.session_key}"
    if action == "upload":
        f = request.FILES.get("file")
        if not f or f.size > settings.MAX_UPLOAD_SIZE_BYTES:
            raise ValueError(f"Выберите файл до {settings.MAX_UPLOAD_SIZE_BYTES // 1024**2} МиБ.")
        if not f.name.lower().endswith((".xlsx", ".csv")):
            raise ValueError("Выберите файл .csv или .xlsx.")
        draft = (token_hex(16), f.name, f.read())
        drafts.set(key, draft)
    else:
        draft = drafts.get(key)
        if not draft or post.get("token") != draft[0]:
            raise ValueError("Файл заменён или срок хранения истёк. Загрузите файл снова.")
    token, name, raw = draft
    ctx.update(
        token=token,
        filename=name,
        csv=name.lower().endswith(".csv"),
        separators=SEPARATORS,
        header=post.get("header", "1"),
        options=post,
    )
    if not re.fullmatch("[0-9]{1,5}", ctx["header"]):
        raise ValueError("Укажите номер строки заголовков.")
    try:
        table = read_table(
            name,
            raw,
            header=int(ctx["header"]),
            sheet=post.get("sheet", ""),
            encoding=post.get("encoding", ""),
            separator=post.get("separator", ""),
        )
    except TableError as e:
        ctx["sheets"] = getattr(e, "sheets", ())
        raise
    cols = list(columns(table, post if action not in ("upload", "read") else {}))
    ctx.update(table=table, options=table, sheets=table.sheets, cols=cols, roles=roles, branches=BRANCHES)
    voting = [c for c in cols if c["role"] == "vote"]
    kinds = {position_type(c["name"]) for c in voting}
    default_branch = next(iter(kinds)) if len(kinds) == 1 else ""
    region = ""
    for col in cols:
        if col["header"].strip().casefold() in ("region", "регион", "субъект рф"):
            values = {str(row[col["index"]]).strip() for _, row in table.rows}
            if len(values) == 1:
                region = values.pop()
            break
    ctx.update(
        visible=[c for c in cols if c["role"] != "skip"],
        skipped=[c for c in cols if c["role"] == "skip"],
        branch=post.get("branch", default_branch),
        region=post.get("region", region),
        widths={k: list(v) for k, v in EXPERIMENTAL.items()},
        warning=NOTICE,
    )
    if action in ("check", "control", "save", "analyze") or "page" in post:
        ctx["campaign"], ctx["mapping"] = confirmed(cols, post)
        report = validate(table, ctx["mapping"], ctx["campaign"].branch)
        if len(ctx["mapping"].votes) in EXPERIMENTAL[ctx["campaign"].branch]:
            ctx["notice"] = NOTICE
        ctx.update(report=report, events=Paginator(report.issues, 50).get_page(post.get("page")))
        if report.valid:
            proof = repr(
                (
                    token,
                    table.sheet,
                    table.encoding,
                    table.separator,
                    table.header_line,
                    ctx["campaign"],
                    ctx["mapping"],
                )
            )
            ctx["save_proof"] = salted_hmac("votes-save", proof, algorithm="sha256").hexdigest()
            if action == "analyze" and report.eligible:
                if report.issues and not constant_time_compare(post.get("save_proof", ""), ctx["save_proof"]):
                    ctx["problem"] = (
                        "Есть предупреждения или исключённые строки. Проверьте их перед повторным нажатием «Начать анализ»."
                    )
                else:
                    from apps.analytics.vote_jobs import submit

                    with transaction.atomic():
                        version = save_version(ctx, raw, request.user)
                        job = submit(version, request.user, UUID(token), operation=ctx["campaign"].branch)
                    drafts.delete(key)
                    ctx["job"] = job
                    return version
            if action == "save":
                if not constant_time_compare(post.get("save_proof", ""), ctx["save_proof"]):
                    raise ValueError("Настройки изменились. Подтвердите их повторно перед сохранением.")
                return save_version(ctx, raw, request.user)
        control_preview(ctx, post)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def wizard(request, project_uuid):
    project = get_visible_project(request.user, project_uuid)
    require_project_role(request.user, project, ProjectMembership.Role.ANALYST)
    ctx = {"project": project}
    if request.method == "POST":
        try:
            version = preview(request, ctx)
            if ctx.get("job"):
                return redirect("projects:vote_job", project.uuid, ctx["job"].uuid)
            if version:
                return redirect("projects:vote_version", project.uuid, version.uuid)
        except ValueError as exc:
            ctx["problem"] = str(exc)
    return render(request, "datasets/ballot.html", ctx)


@login_required
@never_cache
@require_http_methods(["GET"])
def versions(request, project_uuid, version_uuid=None):
    project = get_visible_project(request.user, project_uuid)
    require_project_role(request.user, project, ProjectMembership.Role.ANALYST)
    ctx = {"project": project}
    if not version_uuid:
        ctx["versions"] = project.vote_versions.defer("snapshot").all()
    else:
        version = get_object_or_404(VoteVersion, uuid=version_uuid, project=project)
        try:
            data = verified(version)
        except ValueError as exc:
            return render(request, "datasets/versions.html", dict(ctx, problem=str(exc)), status=409)
        ctx.update(
            request_id=uuid4(),
            notice=NOTICE if len(data["mapping"]["votes"]) in EXPERIMENTAL[data["campaign"]["branch"]] else "",
            runnable=data["report"]["eligible"] and all(sum(r["counts"]) < 10**9 for r in data["report"]["accepted"]),
            version=version,
            data=data,
            report=data["report"],
            mapping=data["mapping"],
            campaign=data["campaign"],
            events=Paginator(data["report"]["issues"], 50).get_page(request.GET.get("page")),
        )
    return render(request, "datasets/versions.html", ctx)
