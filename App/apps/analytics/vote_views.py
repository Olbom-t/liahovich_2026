from uuid import UUID, uuid4

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.audit.services import log_event
from apps.common.access import get_visible_project
from apps.datasets.models import VoteVersion
from apps.reports.checks import export_applied, export_check
from apps.reports.interface import names_for, ui_context
from apps.reports.vote_results import VoteResults, research_details
from apps.reports.vote_xlsx import workbook_bytes
from ballot.policy import KINDS, PROCEDURES, SECTIONS, election

from .vote_jobs import CHECKS, State, cancel, get_job, submit


@login_required
@require_POST
def enqueue(request, project_uuid, version_uuid):
    project = get_visible_project(request.user, project_uuid)
    version = get_object_or_404(VoteVersion, uuid=version_uuid, project=project)
    try:
        key = UUID(request.POST.get("request_id", ""))
        operation = request.POST.get("operation", "control")
        parent = (
            get_job(request.user, project, UUID(request.POST.get("parent", "")))
            if operation in CHECKS or operation in ("verify", "holdout")
            else None
        )
        job = submit(version, request.user, key, operation=operation, parent=parent)
    except ValueError:
        return HttpResponseBadRequest("Проверьте версию и обновите форму.")
    return redirect("projects:vote_job", project.uuid, job.uuid)


@login_required
@require_POST
def stop(request, project_uuid, job_uuid):
    project = get_visible_project(request.user, project_uuid)
    job = get_job(request.user, project, job_uuid)
    cancel(job.pk)
    return redirect("projects:vote_job", project.uuid, job.uuid)


@login_required
@never_cache
@require_GET
def detail(request, project_uuid, job_uuid):
    project = get_visible_project(request.user, project_uuid)
    job = get_job(request.user, project, job_uuid)
    ctx = dict(
        project=project, request_id=uuid4(), job=job, active=job.state in (State.RUNNING, State.QUEUED, State.STOPPING)
    )
    try:
        view = VoteResults(job)
        data = view.data
        rows = data["report"]["accepted"]
        ctx.update(notice=view.notice, campaign=data["campaign"], report=data["report"], filename=job.version.filename)
        kind = election(data["campaign"])
        ctx.update(
            branch=KINDS[kind],
            procedure=view.procedure,
            procedure_title=PROCEDURES[view.procedure],
            list_vote=SECTIONS[kind] == "list",
            technical=data.get("technical"),
            stages=list(view.parts),
        )
        votes = data["mapping"]["votes"]
        op = job.request_data["operation"]
        if op == "apply" and "apply" in view.parts:
            applied = view.parts["apply"]
            entries = [
                (row, y + 1, z, p)
                for row, y, z, p in zip(
                    rows,
                    applied["labels"],
                    applied.get("coordinates", [None] * len(rows)),
                    applied.get("reconstructed", [None] * len(rows)),
                    strict=True,
                )
            ]
            ctx.update(
                applied=applied,
                composition=names_for(applied["mask"], [view.positions[i] for i in applied["order"]]),
                applied_dim=view.dimension,
                applied_rows=Paginator(entries, 50).get_page(request.GET.get("page")),
                can_export=True,
            )
        if op in CHECKS:
            ctx.update(check_title=CHECKS[op], can_export=job.state == State.DONE, diagnostic=view.parts.get(op))
        if job.state == State.DONE and op in ("president", "duma"):
            ctx["actions"] = [
                (key, title, uuid4())
                for key, title in CHECKS.items()
                if (op == "duma" and not data.get("technical"))
                or key == "ha"
                and (not data.get("technical") or len(votes) in (5, 6, 7, 8))
            ]
            ctx["related"] = [
                (r, CHECKS[r.request_data["operation"]])
                for r in job.version.jobs.filter(
                    request_data__parent=str(job.uuid), request_data__operation__in=list(CHECKS)
                )
            ]
            last = next(
                (r for r, title in ctx["related"] if r.state == State.DONE and r.request_data["operation"] == "ha"),
                None,
            )
            if last:
                try:
                    stability = VoteResults(last).parts["ha"]["summary"]
                    working = next(x for x in stability if x["v"] == (4 if op == "duma" else 1))
                    if working["labels"] == view.active["labels"] and working["mask"] == view.active["mask"]:
                        ctx.update(stability=working, stability_job=last, proposal_check=stability[1])
                except ValueError:
                    ctx["stability_error"] = True
        for phase, result in view.parts.items():
            if phase == "holdout":
                ctx["holdout"] = result
                if op == "holdout":
                    ctx["held_proposal"] = view.comparison()[1]
            if phase == "strict":
                blocks = view.blocks
                ctx.update(
                    strict=result,
                    strict_h=result["chosen"].get("panel_H", result["chosen"].get("H")),
                    strict_m=result["chosen"].get("panel_M", result["chosen"].get("M")),
                    centers=[rows[i]["line"] for i in result["centers"]],
                    strict_blocks=[
                        " + ".join(name for i, (_, name) in enumerate(votes) if int(block) & (1 << i))
                        for block in blocks
                    ],
                    strict_omitted=[name for i, (_, name) in enumerate(votes) if not sum(blocks) & (1 << i)],
                    strict_dim=view.dimension,
                )
            if phase == "tree":
                ctx.update(
                    tree=result,
                    tree_blocks=[
                        " + ".join(name for i, (_, name) in enumerate(votes) if block & (1 << i))
                        for block in result["blocks"]
                    ],
                )
            if phase == "coordinates":
                ctx["dictionary"] = result
            if phase == "proposal":
                ctx["checks"] = job.version.jobs.filter(
                    request_data__parent=str(job.uuid), request_data__operation__in=["verify", "holdout"]
                )
                mask = result["mask"]
                context_blocks = (
                    [1 << i for i in range(len(votes))] if mask == "FULL" else list(map(int, mask.split(".")))
                )
                blocks = [
                    " + ".join(name for i, (_, name) in enumerate(votes) if block & (1 << i))
                    for block in context_blocks
                ]
                omitted = [name for i, (_, name) in enumerate(votes) if not sum(context_blocks) & (1 << i)]
                ctx.update(
                    proposal=result,
                    blocks=blocks,
                    omitted=omitted,
                    proposed_rows=[(r, y + 1) for r, y in zip(rows, result["labels"], strict=True)],
                )
            if phase == "full":
                ctx.update(
                    result=result,
                    sizes=result["sizes"],
                    coverage=100 * result["chosen"]["c10"],
                    unsupported=result["reason"].startswith("unsupported_"),
                    centers=[rows[i]["line"] for i in result["centers"]],
                    assignments=[(r, y + 1) for r, y in zip(rows, result["labels"], strict=True)],
                )
        if "tree" in view.parts or "proposal" in view.parts:
            ctx["research"] = research_details(view.parts, view.positions)
        if view.active:
            ui = ui_context(view, request.GET)
            ctx.update(ui=ui, chart={**view.chart, "positions": ui["labels"]}, can_export=job.state == State.DONE)
            group_filter = request.GET.get("filter", "")
            sort = request.GET.get("sort", "line")
            ctx.update(group_filter=group_filter, sort=sort)
            q = request.GET.get("q", "").strip()
            entries = [
                (row, y + 1, z)
                for row, y, z in zip(rows, view.active["labels"], view.coords, strict=True)
                if not group_filter or str(y + 1) == group_filter
                if q.casefold() in row["label"].casefold() or q == str(row["line"])
            ]
            if sort == "label":
                entries.sort(key=lambda item: item[0]["label"].casefold())
            elif sort == "group":
                entries.sort(key=lambda item: item[1])
            elif sort == "votes":
                entries.sort(key=lambda item: -sum(item[0]["counts"]))
            if view.profiles:
                for row, y, _z in entries:
                    if str(row["line"]) == request.GET.get("unit"):
                        if "stability" in ctx and ctx["stability"]["k"] > 1:
                            ctx["reliable"] = ctx["stability"]["flags"][rows.index(row)]
                        actual = [n / sum(row["counts"]) for n in row["counts"]]
                        ctx.update(
                            unit=row,
                            unit_group=y,
                            unit_profile=[
                                (name, p, ref, p - ref)
                                for name, p, ref in zip(ui["labels"], actual, view.profiles[y - 1][1], strict=True)
                            ],
                        )
                        break
            ctx.update(
                positions=view.positions,
                q=q,
                entries=Paginator(entries, 50).get_page(request.GET.get("page")),
                profiles=view.profiles,
            )
    except ValueError:
        return render(
            request,
            "datasets/versions.html",
            dict(project=project, problem="Нарушена целостность результата."),
            status=409,
        )
    return render(request, "datasets/job.html", ctx)


@login_required
@never_cache
@require_GET
def download(request, project_uuid, job_uuid):
    project = get_visible_project(request.user, project_uuid)
    job = get_job(request.user, project, job_uuid)
    if job.state != State.DONE:
        return HttpResponse(
            "Дождитесь завершения запуска. Незавершённый результат недоступен для выгрузки.", status=409
        )
    try:
        view = VoteResults(job)
        if "apply" in view.parts:
            raw = export_applied(view)
        else:
            raw = export_check(view) if job.request_data["operation"] in CHECKS else workbook_bytes(view)
    except ValueError:
        return HttpResponse("Не удалось проверить сохранённые результаты. Выгрузка остановлена.", status=409)
    log_event(
        request.user, "export_xlsx", project=project, object_type="VoteJob", object_uuid=str(job.uuid), request=request
    )
    response = HttpResponse(raw, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="uik_{job.uuid}.xlsx"'
    return response


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def apply_saved(request, project_uuid, job_uuid):
    from .saved_models import load_model

    project = get_visible_project(request.user, project_uuid)
    source = get_job(request.user, project, job_uuid)
    ctx = dict(project=project, job=source, versions=project.vote_versions.defer("snapshot"), request_id=uuid4())
    try:
        ctx["model"] = load_model(source)
        ctx["election_title"] = KINDS[election(ctx["model"]["campaign"])]
        ctx["procedure_title"] = PROCEDURES[ctx["model"].get("procedure", ctx["model"]["campaign"].get("branch"))]
        ctx["composition"] = names_for(ctx["model"]["mask"], ctx["model"]["positions"])
        if request.method == "POST":
            if request.POST.get("confirm") != "yes":
                raise ValueError("Подтвердите совпадение смысла всех позиций.")
            target = get_object_or_404(ctx["versions"], uuid=UUID(request.POST.get("target", "")))
            job = submit(target, request.user, UUID(request.POST.get("request_id", "")), "apply", parent=source)
            return redirect("projects:vote_job", project.uuid, job.uuid)
    except ValueError as exc:
        ctx["problem"] = str(exc)
    return render(request, "datasets/apply.html", ctx, status=409 if "problem" in ctx else 200)


@login_required
@never_cache
@require_GET
def compare_jobs(request, project_uuid, job_uuid):
    from apps.reports.compare_votes import TITLES, compare, describe_job

    from .models import VoteJob

    project = get_visible_project(request.user, project_uuid)
    first = get_job(request.user, project, job_uuid)
    options = (
        VoteJob.objects.filter(version__project=project)
        .exclude(pk=first.pk)
        .select_related("version")
        .defer("version__snapshot")
    )
    options = sorted(
        options,
        key=lambda j: (
            j.version_id != first.version_id,
            j.version.input_sha != first.version.input_sha,
            j.request_data["operation"] != first.request_data["operation"],
            j.state != State.DONE,
        ),
    )
    ctx = dict(project=project, job=first, options=[(r, TITLES[r.request_data["operation"]]) for r in options])
    if request.GET.get("other"):
        try:
            other = get_job(request.user, project, UUID(request.GET["other"]))
            if first.pk == other.pk:
                raise ValueError
            ctx["columns"] = [describe_job(r) for r in (first, other)]
            for col in ctx["columns"]:
                col["branch"] = KINDS[election(col["campaign"])]
                if col.get("mask"):
                    col["composition"] = names_for(col["mask"], col["positions"])
                    if col.get("proposal") or col["job"].request_data["operation"] == "duma":
                        col["recommendation"] = names_for(col.get("proposal") or col["mask"], col["positions"])
            ctx.update(compare(*ctx["columns"]), other=other)
        except ValueError:
            return HttpResponse("Выберите два разных запуска с проверяемыми данными.", status=409)
    return render(request, "datasets/compare.html", ctx)


@login_required
@never_cache
@require_GET
def engineering(request, project_uuid, job_uuid):
    """Only verified, completed phases. Keep large payloads off the overview."""
    project = get_visible_project(request.user, project_uuid)
    job = get_job(request.user, project, job_uuid)
    if job.state != State.DONE:
        return HttpResponse("Запуск не завершён.", status=409)
    try:
        view = VoteResults(job)
    except ValueError:
        return HttpResponse("Нарушена целостность результата.", status=409)
    data = dict(
        job=job.uuid,
        version=job.version.uuid,
        filename=job.version.filename,
        request=job.request_data,
        request_id=job.request_id,
        started=job.started,
        ended=job.ended,
        snapshot=view.data,
        phases=view.parts,
        checksums=dict(job.parts.values_list("phase", "sha")),
    )
    response = JsonResponse(data, json_dumps_params={"ensure_ascii": False})
    response["Content-Disposition"] = f'attachment; filename="uik_{job.uuid}.json"'
    log_event(
        request.user, "export_json", project=project, object_type="VoteJob", object_uuid=str(job.uuid), request=request
    )
    return response
