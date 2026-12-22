from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from apps.accounts.models import User
from apps.analytics.models import VoteJob
from apps.common.access import get_visible_project, project_membership, require_project_role
from apps.projects.forms import MembershipForm, ProjectForm
from apps.projects.models import ProjectMembership
from apps.projects.services import add_member, create_project, remove_member
from apps.reports.compare_votes import TITLES


@login_required
@require_http_methods(["GET"])
def dashboard(request: HttpRequest) -> HttpResponse:
    projects = request.user.visible_projects().order_by("-created_at")
    section = request.GET.get("section", "home")
    if section == "help":
        return render(request, "projects/help.html")
    if section != "projects" and projects.count() == 1:
        return project_detail(request, projects.first().uuid)
    return render(request, "projects/dashboard.html", {"projects": projects, "section": section})


@login_required
@require_http_methods(["GET", "POST"])
def project_create(request: HttpRequest) -> HttpResponse:
    if request.user.role == User.Role.VIEWER and not request.user.is_system_admin:
        return render(request, "errors/403.html", status=403)
    form = ProjectForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        project = create_project(
            user=request.user,
            name=form.cleaned_data["name"],
            description=form.cleaned_data["description"],
            request=request,
        )
        return redirect("projects:detail", project_uuid=project.uuid)
    return render(request, "projects/form.html", {"form": form})


@login_required
@require_http_methods(["GET"])
def project_detail(request: HttpRequest, project_uuid) -> HttpResponse:
    project = get_visible_project(request.user, project_uuid)
    member = project_membership(request.user, project)
    analyst = request.user.is_system_admin or member.role == ProjectMembership.Role.ANALYST
    archive = project.analysis_runs.order_by("-created_at")
    ctx = {"project": project, "analyst": analyst}
    if analyst:
        ctx["versions"] = project.vote_versions.annotate(run_count=Count("jobs")).defer("snapshot").order_by("-pk")[:5]
        from django.core.paginator import Paginator

        from apps.reports.interface import result_card

        section = request.GET.get("section")
        if section == "new":
            return redirect("projects:votes", project.uuid)
        jobs = VoteJob.objects.filter(version__project=project).select_related("version")
        if section == "history":
            page = Paginator(jobs.defer("version__snapshot"), 25).get_page(request.GET.get("page"))
            for job in page:
                job.title = TITLES.get(job.request_data.get("operation"), "Расчёт")
            return render(request, "projects/history.html", dict(ctx, page=page))
        ctx["recent_jobs"] = [result_card(j) for j in jobs[:2]]
        ctx["datasets"] = project.datasets.order_by("-version")
    else:
        archive = archive.filter(published_at__isnull=False)
    ctx["archive"] = archive
    return render(request, "projects/detail.html", ctx)


@login_required
@require_http_methods(["GET", "POST"])
def project_members(request: HttpRequest, project_uuid) -> HttpResponse:
    project = get_visible_project(request.user, project_uuid)
    require_project_role(request.user, project, ProjectMembership.Role.ANALYST)
    form = MembershipForm(request.POST or None)
    form.fields["user"].queryset = User.objects.order_by("username")
    if request.method == "POST" and form.is_valid():
        add_member(
            actor=request.user,
            project=project,
            user=form.cleaned_data["user"],
            role=form.cleaned_data["role"],
            request=request,
        )
        return redirect("projects:members", project_uuid=project.uuid)
    memberships = project.memberships.select_related("user")
    return render(
        request,
        "projects/members.html",
        {"project": project, "form": form, "memberships": memberships},
    )


@login_required
@require_http_methods(["POST"])
def membership_delete(request: HttpRequest, project_uuid, membership_id: int) -> HttpResponse:
    project = get_visible_project(request.user, project_uuid)
    require_project_role(request.user, project, ProjectMembership.Role.ANALYST)
    membership = get_object_or_404(ProjectMembership, pk=membership_id, project=project)
    remove_member(actor=request.user, membership=membership, request=request)
    return redirect("projects:members", project_uuid=project.uuid)
