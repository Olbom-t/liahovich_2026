"""One-process, temporary import. Never dispatch legacy analytics for these data."""

import re
from dataclasses import asdict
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
from ballot.columns import columns, position_type
from ballot.intake import audit_percent, ballot_map
from ballot.policy import KINDS, PROCEDURES, SECTIONS, TEST_NOTICE, election, notice, routes, routes_for
from ballot.schema import BallotCampaign
from ballot.tables import SEPARATORS, TableError, read_table
from ballot.validation import summary_lines, validate
from ballot.widths import EXPERIMENTAL, NOTICE

from .models import VoteVersion
from .versions import save_version, verified

drafts = LocMemCache("votes-v1", {"TIMEOUT": 900, "OPTIONS": {"MAX_ENTRIES": 4, "CULL_FREQUENCY": 4}})
roles = {"skip": "Пропустить", "id": "УИК", "vote": "Голоса", "total": "Итого", "percent": "Проценты (аудит)"}


def confirmed(cols, post):
    mapping = ballot_map(cols, post)
    kind = post.get("kind")
    if kind not in KINDS or not re.fullmatch("[1-9][0-9]{3}", post.get("year", "")):
        raise ValueError("Выберите вид выборов и укажите год из четырёх цифр.")
    name = post.get("campaign", "").strip()
    region = post.get("region", "").strip()
    if not name or not region or max(len(name), len(region)) > 200:
        raise ValueError("Заполните название кампании и регион, до 200 символов в каждом поле.")
    tour = post.get("round", "").strip()
    district = post.get("district", "").strip()
    if not tour or not district or len(tour) > 40 or len(district) > 200:
        raise ValueError("Укажите тур и округ или единую территорию бюллетеня.")
    if post.get("section") != SECTIONS[kind] or post.get("marks") != "1":
        raise ValueError("Выберите отдельную секцию с одним голосом. Несколько отметок и смешанный состав недоступны.")
    return BallotCampaign(kind, name, int(post["year"]), region, tour, district, post["section"]), mapping


def control_preview(ctx, post):
    campaign, mapping, report = ctx["campaign"], ctx["mapping"], ctx["report"]
    if not report.eligible:
        return
    if campaign.kind != "president":
        ctx["unavailable"] = (
            "Для думской ветви сохраните версию и запустите расчёт дерева и G3."
            if campaign.kind == "duma"
            else "Для технической проверки сохраните версию."
        )
        return
    if len(report.accepted) > 384:
        ctx["unavailable"] = "Для живого показа доступно до 384 принятых УИК. Данные не сокращены."
        return
    if any(sum(row.counts) >= 10**9 for row in report.accepted):
        ctx["unavailable"] = "Объём голосов превышает возможности генератора гипергеометрических выборок NumPy."
        return
    table = ctx["table"]
    proof = repr(
        (
            ctx["token"],
            table.sheet,
            table.encoding,
            table.separator,
            table.header_line,
            len(table.levels),
            campaign,
            mapping,
        )
    )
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
        height=post.get("height", "1"),
        options=post,
    )
    if not re.fullmatch("[0-9]{1,5}", ctx["header"]):
        raise ValueError("Укажите номер строки заголовков.")
    if not re.fullmatch("[1-9]|10", ctx["height"]):
        raise ValueError("Укажите от 1 до 10 строк заголовка.")
    try:
        table = read_table(
            name,
            raw,
            header=int(ctx["header"]),
            height=int(ctx["height"]),
            sheet=post.get("sheet", ""),
            encoding=post.get("encoding", ""),
            separator=post.get("separator", ""),
        )
    except TableError as e:
        ctx["sheets"] = getattr(e, "sheets", ())
        raise
    cols = list(columns(table, post if action not in ("upload", "read") else {}))
    ctx.update(
        table=table,
        options=table,
        sheets=table.sheets,
        cols=cols,
        roles=roles,
        kinds=KINDS,
        technical_mode=getattr(settings, "VOTE_TECHNICAL", False),
    )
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
        ambiguous=[c["index"] + 1 for c in cols if c["warning"]],
        summary_lines=sorted(summary_lines(table)),
        visible=[c for c in cols if c["role"] != "skip"],
        skipped=[c for c in cols if c["role"] == "skip"],
        branch=default_branch,
        kind=post.get("kind", ""),
        region=post.get("region", region),
        widths={k: list(v) for k, v in EXPERIMENTAL.items()},
        warning=NOTICE,
    )
    if action == "audit":
        ctx["percent_report"] = audit_percent(table, cols, post)
        return
    if action in ("check", "control", "save", "analyze") or "page" in post:
        ctx["campaign"], ctx["mapping"] = confirmed(cols, post)
        campaign = ctx["campaign"]
        kind = campaign.kind
        m = len(ctx["mapping"].votes)
        technical = post.get("synthetic") == "yes"
        if technical and (not ctx["technical_mode"] or kind not in ("governor", "legislature")):
            raise ValueError("Технические испытания отключены.")
        ctx["technical"] = technical
        allowed = routes_for(asdict(campaign), m, technical)
        report = validate(table, ctx["mapping"], kind, admitted=bool(allowed))
        if technical:
            ctx["notice"] = TEST_NOTICE
        elif kind not in EXPERIMENTAL:
            ctx["notice"] = "Пока доступна только проверка входа. Вычислительная процедура не утверждена."
        elif m in EXPERIMENTAL[kind]:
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
                    len(table.levels),
                    ctx["campaign"],
                    ctx["mapping"],
                    technical,
                )
            )
            ctx["save_proof"] = salted_hmac("votes-save", proof, algorithm="sha256").hexdigest()
            if action == "analyze" and technical:
                raise ValueError("Для технического сравнения сначала сохраните проверенную версию.")
            if action == "analyze" and report.eligible:
                if report.issues and not constant_time_compare(post.get("save_proof", ""), ctx["save_proof"]):
                    ctx["problem"] = (
                        "Есть предупреждения или исключённые строки. Проверьте их перед повторным нажатием «Начать анализ»."
                    )
                else:
                    from apps.analytics.vote_jobs import submit

                    with transaction.atomic():
                        version = save_version(ctx, raw, request.user)
                        job = submit(version, request.user, UUID(token), operation=allowed[0])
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
        allowed = routes(data)
        if data.get("technical") and not getattr(settings, "VOTE_TECHNICAL", False):
            allowed = ()
        ctx.update(
            request_id=uuid4(),
            reviewed_columns=[
                (col["column"], data["headers"][col["column"] - 1], roles[col["proposed"]], roles[col["confirmed"]])
                for col in data.get("provenance", {}).get("columns", ())
            ],
            election_title=KINDS[election(data["campaign"])],
            choices=[(b, PROCEDURES[b]) for b in allowed],
            technical=data.get("technical"),
            notice=notice(data, allowed[0] if allowed else None),
            runnable=bool(allowed)
            and data["report"]["eligible"]
            and all(sum(r["counts"]) < 10**9 for r in data["report"]["accepted"]),
            version=version,
            data=data,
            report=data["report"],
            mapping=data["mapping"],
            campaign=data["campaign"],
            events=Paginator(data["report"]["issues"], 50).get_page(request.GET.get("page")),
        )
    return render(request, "datasets/versions.html", ctx)
