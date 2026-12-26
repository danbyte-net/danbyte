"""``/api/background-runs/``: a person's background runs in the active tenant.

A run belongs to whoever started it. A tenant administrator sees the others'
too and may cancel them; nobody else learns they exist.
"""
from __future__ import annotations

from django.db.models import Q
from django.http import FileResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from auth_api.people_scope import current as people_now
from auth_api.prove import require_reader

from . import run_files, runs
from .models import BackgroundRun

LIST_DEFAULT = 25
LIST_MAX = 200
#: Failed rows one run's page shows; the download holds them all.
ISSUES_SHOWN = 200

_RUN = OpenApiResponse(response=OpenApiTypes.OBJECT, description="The run.")
_TYPES = {"csv": "text/csv; charset=utf-8", "json": "application/json"}


def _tenant(request):
    from api.views import _get_active_tenant

    return _get_active_tenant(request)


def _is_admin(request, tenant) -> bool:
    from auth_api.permissions import can_manage_admin

    return can_manage_admin(request.user, tenant)


def visible(request):
    """The runs this person may see: those of the active tenant, and of the
    deployment's own (no tenant) theirs, or all for a deployment admin. An API
    token sees of the latter only what it started itself."""
    from auth_api.permissions import can_manage_deployment

    tenant = _tenant(request)
    own = Q(tenant=None)
    if request.auth is not None:
        own &= Q(user=request.user, token_id=request.auth.pk)
    elif not can_manage_deployment(request.user):
        own &= Q(user=request.user)
    if tenant is None:
        return BackgroundRun.objects.filter(own)
    here = Q(tenant=tenant)
    if not _is_admin(request, tenant):
        here &= Q(user=request.user)
    return BackgroundRun.objects.filter(here | own)


def _get(request, run_id):
    return visible(request).filter(pk=run_id).first()


def _gone():
    return Response({"detail": "Not found."}, status=404)


def waiting_for(run) -> str:
    """Why a queued run has not started."""
    if run.state != BackgroundRun.QUEUED:
        return ""
    running = BackgroundRun.objects.filter(state=BackgroundRun.RUNNING)
    if running.filter(tenant_id=run.tenant_id, kind=run.kind).exists():
        return f"Waiting for another {run.kind.replace('_', ' ')} to finish"
    if running.count() >= runs.MAX_RUNNING:
        return "Waiting for other work to finish"
    return "Waiting to start"


def run_json(run, request=None) -> dict:
    files = run.files_until is None or run.files_until > timezone.now()
    mine = request is None or run.user_id == request.user.pk
    failed = any(run.counts.get(k) for k in ("failed", "skipped", "needs_choice"))
    return {
        "id": str(run.pk),
        "url": f"/api/background-runs/{run.pk}/",
        "kind": run.kind,
        "title": run.title,
        "object_type": run.object_type,
        #: The one object it works on, when it is about one.
        "object_id": run.params.get("object_id") or "",
        "dry_run": bool(run.params.get("dry_run")),
        #: An import that first looks at every row is doing that now.
        "checking": bool(run.params.get("checking")),
        "format": run.params.get("format") or "",
        "state": run.state,
        "waiting": waiting_for(run),
        "total": run.total,
        "done": run.done,
        "counts": run.counts,
        "stopped_at": runs.stopped_at(run) if run.state == BackgroundRun.FAILED else "",
        "detail": run.detail,
        "cancelling": run.cancel_requested,
        "input_name": run.input_name,
        "output_name": run.output_name,
        "output_size": run.output_size,
        "started_by": people_now().stored(run.user_name, run.user_id),
        "started_by_id": people_now().id(run.user_id),
        "mine": mine,
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "files_until": run.files_until,
        "can_download": bool(run.state == BackgroundRun.DONE and run.output_name and files),
        "can_download_failed": bool(failed and files and not run.active),
        "can_continue": mine and runs.can_continue(run),
        "starts_over": runs.starts_over(run),
    }


@extend_schema(
    summary="List background runs: imports and exports",
    description="Your own, newest first; a tenant administrator sees everyone's.",
    tags=["background-runs"], request=None,
    parameters=[
        OpenApiParameter("kind", OpenApiTypes.STR, description="Only this kind, e.g. 'import'."),
        OpenApiParameter("object_type", OpenApiTypes.STR, description="Only this object type."),
        OpenApiParameter("active", OpenApiTypes.BOOL, description="Only waiting and running."),
        OpenApiParameter("mine", OpenApiTypes.BOOL, description="Only your own."),
        OpenApiParameter("limit", OpenApiTypes.INT,
                         description=f"Runs to return (default {LIST_DEFAULT}, max {LIST_MAX})."),
    ],
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description="``results``."),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def run_list(request):
    qs = visible(request)
    p = request.query_params
    if p.get("kind"):
        qs = qs.filter(kind=p["kind"])
    if p.get("object_type"):
        qs = qs.filter(object_type=p["object_type"])
    if p.get("active", "").lower() in ("1", "true", "yes"):
        qs = qs.filter(state__in=BackgroundRun.ACTIVE)
    if p.get("mine", "").lower() in ("1", "true", "yes"):
        qs = qs.filter(user=request.user)
    try:
        limit = min(max(int(p.get("limit") or LIST_DEFAULT), 1), LIST_MAX)
    except ValueError:
        limit = LIST_DEFAULT
    return Response({"results": [run_json(r, request) for r in qs[:limit]]})


@extend_schema(summary="One background run, with its first failed rows",
               tags=["background-runs"], request=None, responses=_RUN)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def run_detail(request, run_id):
    run = _get(request, run_id)
    if run is None:
        return _gone()
    named = run.kind != "import"
    issues = [{"row": i.number, "error": i.message,
               "name": str(i.data.get("name", "")) if named else "",
               "id": str(i.data.get("id", "")) if named else ""}
              for i in run.issues.all()[:ISSUES_SHOWN]]
    return Response({**run_json(run, request), "issues": issues})


@extend_schema(summary="Cancel a background run",
               description="It stops after its current batch. What was done stays.",
               tags=["background-runs"], request=None, responses=_RUN)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def run_cancel(request, run_id):
    if _get(request, run_id) is None:
        return _gone()
    run = runs.cancel(run_id)
    if run is None:
        return Response({"detail": "This run has already finished."}, status=400)
    return Response(run_json(run, request))


@extend_schema(summary="Continue a stopped or cancelled background run",
               description="From the first row that was not done. Only for whoever started it, who "
                           "proves it's them again when the run may send stored logins on.",
               tags=["background-runs"], request=None, responses=_RUN)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def run_continue(request, run_id):
    run = _get(request, run_id)
    if run is None:
        return _gone()
    if run.user_id != request.user.pk:
        return Response({"detail": "Only the person who started it can continue it."}, status=403)
    if (run.params or {}).get("allowed"):
        # It was allowed to send stored logins on (api.io_views.ask_for_a_run).
        # That was for then: whoever goes on with it answers for it again.
        require_reader(request, f"continue {run.title}")
    try:
        run = runs.resume(run_id)
    except runs.QueueDown:
        return Response({"detail": "The job queue can't be reached. Try again in a minute."},
                        status=503)
    except runs.Stop as exc:
        return Response({"detail": str(exc)}, status=409)
    if run is None:
        return Response({"detail": "There is nothing left to continue."}, status=400)
    return Response(run_json(run, request))


def _attachment(fh, name, fmt):
    resp = FileResponse(fh, as_attachment=True, filename=name, content_type=_TYPES.get(
        fmt, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@extend_schema(summary="Download the file a background run made", tags=["background-runs"],
               request=None, responses=OpenApiResponse(response=OpenApiTypes.BINARY))
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def run_download(request, run_id):
    run = _get(request, run_id)
    if run is None or not run_json(run, request)["can_download"]:
        return _gone()
    try:
        fh = open(run_files.output_path(run), "rb")  # noqa: SIM115 - the response closes it
    except FileNotFoundError:
        return _gone()
    return _attachment(fh, run.output_name, run.params.get("format"))


@extend_schema(summary="Download the rows a run could not do, with the reason",
               tags=["background-runs"], request=None,
               responses=OpenApiResponse(response=OpenApiTypes.BINARY))
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def run_failed_rows(request, run_id):
    run = _get(request, run_id)
    if run is None or not run_json(run, request)["can_download_failed"]:
        return _gone()
    fh, fmt = runs.HANDLERS[run.kind].issues_file(run)
    fh.seek(0)
    stem = run.input_name.rsplit(".", 1)[0] or f"{run.object_type}-{run.kind}"
    return _attachment(fh, f"{stem}-failed.{fmt}", fmt)
