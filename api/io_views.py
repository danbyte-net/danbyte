"""Round-trip export/import API - generic over any IO-capable object type.

* ``GET  /api/io/types/``            - types the user may export/import.
* ``GET  /api/io/<slug>/fields/``    - columns + field metadata for a type.
* ``GET  /api/io/<slug>/export/``    - the (RBAC-scoped) rows as CSV/JSON/XLSX.
* ``POST /api/io/<slug>/export/``    - the same, with the ids in the body.
* ``POST /api/io/<slug>/import/``    - upsert rows (dry-run preview + commit).

RBAC is enforced per row: creating needs ``add``, updating needs ``change``, and
the target of an update/create must fall inside the user's row scope
(``restrict_queryset`` - constraints **and** site scope). The pretty client-side
export is unrelated; this is the editable data round-trip.
"""
from __future__ import annotations

import csv
import io as _io
import json
import os
import re
import tempfile
import time
import zipfile

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import FileResponse, HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from auth_api import rbac, working_site
from auth_api.object_types import is_registered, model_for
from core.errors import public_error

from .io import io_for, io_types
from .io_import import UNREADABLE_FILE, Refused, RowImporter, api_refusal
from .views import _get_active_tenant

MAX_IMPORT_ROWS = 5000
#: An import file larger than this is refused before it is opened. XLSX is
#: zipped XML, so a small file can hold a very large sheet; the row cap below
#: is what really bounds the work, this only stops the obviously absurd.
MAX_IMPORT_BYTES = 25 * 1024 * 1024
#: Rows scanned, blank ones included, before giving up. Spreadsheets often
#: carry thousands of formatted-but-empty rows, so blank rows do not count
#: against MAX_IMPORT_ROWS - but they cannot run forever either.
MAX_IMPORT_SCANNED_ROWS = MAX_IMPORT_ROWS * 4
#: Cells one sheet row may hold. Wider rows are refused before openpyxl
#: builds them: its reader materialises a whole row at once.
MAX_IMPORT_COLUMNS = 500
#: XLSX limits checked on the zip itself, before openpyxl opens it (#374).
#: The upload cap bounds the compressed file only; XML compresses a
#: thousandfold, so the unpacked size and the shared-strings table (which
#: openpyxl loads whole, even in read-only mode) are capped as well.
MAX_XLSX_UNPACKED_BYTES = 50 * 1024 * 1024
MAX_XLSX_SHARED_STRINGS = 250_000
MAX_XLSX_MEMBERS = 1000


class TooManyRows(ValueError):
    """The import has more rows than the cap; raised while reading."""


class FileTooLarge(TooManyRows):
    """The workbook would unpack past a limit; raised before it is opened."""
MAX_XLSX_EXPORT_ROWS = 50000
#: An export larger than this is built on disk instead of in memory.
EXPORT_IN_MEMORY = 8 * 1024 * 1024
#: Ids one export may name. A long selection is POSTed: in a GET's query
#: string ~200 UUIDs already pass the proxy's and gunicorn's 8 KB line limit.
MAX_EXPORT_IDS = MAX_XLSX_EXPORT_ROWS


def _resolve(request, slug):
    """``(tenant, handler, model)`` or a ``Response`` error."""
    if not is_registered(slug):
        return Response({"detail": "Unknown object type."}, status=400)
    handler = io_for(slug)
    if handler is None:
        return Response({"detail": "This object type isn't importable."}, status=400)
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    return tenant, handler, model_for(slug)


def _can(request, tenant, slug, action) -> bool:
    return request.user.is_superuser or rbac.has_action(
        request.user, tenant, slug, action
    )


def _refused_filters(handler, model, visibility, tenant) -> set[str]:
    """Model fields an export may not filter on: the ones it never writes
    (secrets and their store paths), the ones the API hides from this user
    (#387) and the ones it may show this user masked (a generated flow's
    name, #453). Filtering on any would answer a yes/no question about a
    value the user is not shown."""
    from core.secret_fields import is_secret_field

    from .bulk_import import _SECRET_REF_FIELDS

    out = handler.hidden_columns(visibility, tenant)
    if visibility is not None:
        out |= visibility.masked_columns()
    for f in model._meta.concrete_fields:
        if is_secret_field(model, f) or f.name in _SECRET_REF_FIELDS:
            out.add(f.name)
    return out


@extend_schema(
    summary="List object types the user may export and/or import",
    tags=["import-export"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "An ``object_types`` array; each entry is the type metadata plus "
            "``can_export`` and ``can_import`` booleans for the current user."
        ),
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def io_types_view(request):
    """Types this user may export or import in the active tenant. The answer
    is cached per user and tenant for ``IO_TYPES_TTL`` seconds (#488): the
    table toolbars ask on every page and it took ~65 queries. It only decides
    which controls show; every export and import re-checks access itself. A
    token request is never cached (its scopes vary per token)."""
    from django.core.cache import cache

    tenant = _get_active_tenant(request)
    key = None
    if IO_TYPES_TTL and getattr(request, "auth", None) is None:
        key = f"io-types:{request.user.pk}:{getattr(tenant, 'pk', None)}"
        try:
            hit = cache.get(key)
        except Exception:  # noqa: BLE001 - the cache is a shortcut here
            hit = None
        if hit is not None:
            return Response({"object_types": hit})
    out = _io_types_for(request, tenant)
    if key is not None:
        try:
            cache.set(key, out, IO_TYPES_TTL)
        except Exception:  # noqa: BLE001
            pass
    return Response({"object_types": out})


#: Seconds a user's import/export type list is reused. Short, because a role
#: or integration change should show up without a sign-out.
IO_TYPES_TTL = 60


def _io_types_for(request, tenant) -> list[dict]:
    out = []
    for t in io_types():
        slug = t["slug"]
        can_export = _can(request, tenant, slug, "view")
        can_import = t["importable"] and (
            _can(request, tenant, slug, "add") or _can(request, tenant, slug, "change")
        )
        if tenant is not None and (can_export or can_import):
            # A type the API refuses (an integration switched off) is not
            # offered either (#388).
            handler = io_for(slug)
            can_export = can_export and api_refusal(handler, request, "list") is None
            can_import = can_import and any(
                api_refusal(handler, request, a) is None
                for a in ("create", "partial_update")
            )
        if can_export or can_import:
            out.append({**t, "can_export": can_export, "can_import": can_import})
    return out


@extend_schema(
    summary="Columns, field metadata, and natural key for an object type",
    tags=["import-export"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "``fields`` (per-field metadata), ``columns`` (ordered column "
            "names), and ``natural_key`` for the requested object type."
        ),
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def io_fields_view(request, slug):
    res = _resolve(request, slug)
    if isinstance(res, Response):
        return res
    tenant, handler, _model = res
    # The columns serve an export or an import: refused only when the API
    # refuses both (an integration switched off, #388).
    refusals = [api_refusal(handler, request, a) for a in ("list", "create", "partial_update")]
    if all(r is not None for r in refusals):
        return refusals[0]
    # Columns the API hides from this user are not offered (#387).
    hidden = handler.hidden_columns(handler.field_visibility(request), tenant)
    return Response({
        "fields": [f for f in handler.field_info() if f["name"] not in hidden],
        "columns": [c for c in handler.column_names() if c not in hidden],
        "natural_key": handler.natural_key,
    })


def _scoped_qs(request, tenant, handler, model, action):
    qs = handler.tenant_rows(tenant)
    qs = rbac.restrict_queryset(qs, request.user, tenant, handler.slug, action)
    qs = handler.visible_rows(qs, request.user)
    return handler.export_queryset(qs)


@extend_schema(
    summary="Export RBAC-scoped rows of an object type as CSV, JSON, or XLSX",
    tags=["import-export"],
    request=None,
    parameters=[
        OpenApiParameter(
            name="fmt",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Export format: 'csv' (default), 'json', or 'xlsx'.",
        ),
        OpenApiParameter(
            name="ids",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Comma-separated primary keys to restrict the export to.",
        ),
        OpenApiParameter(
            name="<field>",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description=(
                "Any concrete model field name may be passed as an exact-match "
                "filter to further narrow the RBAC-scoped rows."
            ),
        ),
    ],
    responses={
        200: OpenApiResponse(
            response=OpenApiTypes.BINARY,
            description="An attachment file download (CSV, JSON, or XLSX), with every row.",
        ),
        413: OpenApiResponse(description="Too large to export whole; no file is sent."),
    },
    methods=["GET"],
)
@extend_schema(
    summary="Export the rows with the given ids (a long selection)",
    description=(
        "The GET export with its parameters in a JSON body, for an id list too "
        f"long for a URL. At most {MAX_EXPORT_IDS} ids."
    ),
    tags=["import-export"],
    request=inline_serializer(
        name="IoExportRequest",
        fields={
            "fmt": serializers.ChoiceField(
                choices=["csv", "json", "xlsx"], required=False,
                help_text="Export format (default 'csv').",
            ),
            "ids": serializers.ListField(
                child=serializers.CharField(),
                help_text="Primary keys to restrict the export to.",
            ),
        },
    ),
    responses={
        200: OpenApiResponse(
            response=OpenApiTypes.BINARY,
            description="An attachment file download (CSV, JSON, or XLSX), with every row.",
        ),
        413: OpenApiResponse(description="Too large to export whole; no file is sent."),
    },
    methods=["POST"],
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def io_export_view(request, slug):
    res = _resolve(request, slug)
    if isinstance(res, Response):
        return res
    tenant, handler, model = res
    if not _can(request, tenant, slug, "view"):
        return Response({"detail": f"You can't view {slug}."}, status=403)
    refused = api_refusal(handler, request, "list")
    if refused is not None:
        return refused

    # A POST carries the same parameters as the GET, in its body - a bulk
    # bar's selection runs to more ids than a URL can hold.
    if request.method == "POST":
        data = request.data if isinstance(request.data, dict) else {}
        params = {k: v for k, v in data.items() if k != "ids" and isinstance(v, str)}
        raw_ids = data.get("ids")
        background = truthy(data.get("background"))
    else:
        params = request.query_params.dict()
        raw_ids = request.query_params.get("ids")
        background = truthy(params.get("background"))
    try:
        ids = _export_ids(raw_ids, model)
    except ValueError as e:
        return Response({"ids": str(e)}, status=400)
    # "Export all" is the list the caller is looking at.
    site = working_site.active_site(request) if ids is None else None
    try:
        plan = ExportPlan(request, tenant, handler, model, params, ids, site)
        plan.check_size()
        if background and plan.count() > RUN_EXPORT_ROWS:
            return _start_export(request, tenant, handler, plan, params, ids, site)
        try:
            return _export_response(plan, _within_time)
        except ExportOutOfTime:
            if not background:
                raise
            return _start_export(request, tenant, handler, plan, params, ids, site)
    except ExportRefused as e:
        return Response({"detail": str(e)}, status=400)
    except ExportTooLarge as e:
        return Response({"detail": str(e)}, status=413)


def truthy(value) -> bool:
    return value is True or str(value or "").strip().lower() in ("1", "true", "yes")


#: Rows an export may hold and still be made while the browser waits, when the
#: caller takes a background run (``background=true``).
RUN_EXPORT_ROWS = 5000


class ExportRefused(Exception):
    """The export asks for something this person may not have."""


class ExportPlan:
    """The rows and columns of one export, for the person of ``request``. The
    download and the background run both build their file from it."""

    def __init__(self, request, tenant, handler, model, params, ids=None, site=None):
        slug = self.slug = handler.slug
        # NB: not ``format`` - that's DRF's reserved content-negotiation param.
        self.fmt = (params.get("fmt") or "csv").lower()
        self.handler = handler
        qs = _scoped_qs(request, tenant, handler, model, "view")
        if ids is not None:
            qs = qs.filter(pk__in=ids)
        else:
            qs = working_site.narrow_to(qs, site, slug)
        # Optional field filters (e.g. ipaddress export scoped to ?prefix=<id>).
        # Only narrows the already RBAC-scoped queryset - a concrete model field →
        # exact match; unknown params ignored. Can't widen access, only restrict.
        # A field the file leaves out for this user is refused, not ignored (#387).
        self.visibility = handler.field_visibility(request)
        field_names = {f.name for f in model._meta.concrete_fields}
        refused_filters = _refused_filters(handler, model, self.visibility, tenant)
        reserved = {"fmt", "ids", "format", "background"}
        for key, val in params.items():
            if key in reserved or key not in field_names or not val:
                continue
            if key in refused_filters:
                raise ExportRefused(f"You can't filter on {key}.")
            try:
                qs = qs.filter(**{key: val})
            except (ValueError, TypeError, DjangoValidationError):
                continue
        # Not every type has a created_at (tags don't, #355).
        has_created = any(f.name == "created_at" for f in model._meta.concrete_fields)
        qs = qs.order_by("created_at" if has_created else "pk")
        # The columns the API shows this user; a field it hides on one object
        # only stays empty on that row (#387).
        hidden = handler.hidden_columns(self.visibility, tenant)
        self.cols = [c for c in handler.column_names() if c not in hidden]
        self.qs = handler.with_references(qs, self.cols)
        # One reference cache per export: a site or VRF named on a thousand rows
        # is checked for ambiguity once.
        self.refs: dict = {}
        self.fname = f"{slug}.{self.fmt}"

    def count(self) -> int:
        if not hasattr(self, "_count"):
            self._count = self.qs.count()
        return self._count

    def check_size(self) -> None:
        if self.fmt == "xlsx" and self.count() > MAX_XLSX_EXPORT_ROWS:
            raise ExportTooLarge(
                f"An Excel file holds at most {MAX_XLSX_EXPORT_ROWS:,} rows here. "
                "Export as CSV, or select fewer rows."
            )

    def to_row(self, obj) -> dict:
        return self.handler.to_row(
            obj, refs=self.refs, columns=self.cols, visibility=self.visibility)


def _export_response(plan: ExportPlan, paced):
    rows = paced(plan.qs.iterator(chunk_size=500), plan.to_row)
    if plan.fmt == "xlsx":
        return _export_xlsx(rows, plan.cols, plan.slug)
    return _export_file(rows, plan.cols, plan.fmt, plan.fname)


def _start_export(request, tenant, handler, plan, params, ids, site):
    from .io_runs import start_export

    return _run_response(lambda: start_export(
        request, tenant, handler, plan, params=params, ids=ids, site=site))


def _run_response(start):
    """202 with the run, or 503 when there is no queue to put it on."""
    from jobs.runs import QueueDown
    from jobs.runs_api import run_json

    try:
        run = start()
    except QueueDown:
        return Response({"detail": NO_QUEUE}, status=503)
    return Response({"run": run_json(run)}, status=202)


NO_QUEUE = ("The job queue can't be reached, so a file this size can't be handled right now. "
            "Try again in a minute, or use a smaller one.")


class ExportTooLarge(Exception):
    """The export can't be made whole; nothing of it is sent."""


class ExportOutOfTime(ExportTooLarge):
    """It would take longer than a request may."""


def _export_seconds() -> float | None:
    """How long building an export, or importing rows, may take: well inside
    the time gunicorn gives a request, so a slow one ends in an answer and not
    a cut-off file. ``None`` = no limit."""
    try:
        limit = float(os.getenv("GUNICORN_TIMEOUT") or 60)
    except ValueError:
        limit = 60
    return limit * 0.7 if limit > 0 else None


def _within_time(objs, to_row):
    seconds = _export_seconds()
    end = None if seconds is None else time.monotonic() + seconds
    for n, obj in enumerate(objs):
        if end is not None and n % 50 == 0 and time.monotonic() > end:
            raise ExportOutOfTime(
                "This export takes too long to build in one go, so no file was made. "
                "Ask for it in the background (background=true), or select fewer rows."
            )
        yield to_row(obj)


def _export_file(rows, cols, fmt, fname):
    """The CSV or JSON download. The whole file is built before any of it is
    sent: once a 200 is on the wire, a failure can only cut it off (#575)."""
    raw = tempfile.SpooledTemporaryFile(max_size=EXPORT_IN_MEMORY)  # noqa: SIM115 - the response closes it
    try:
        write_rows(raw, rows, cols, fmt)
        size = raw.tell()
        raw.seek(0)
    except BaseException:
        raw.close()
        raise
    resp = FileResponse(raw, content_type=CONTENT_TYPES.get(fmt, CONTENT_TYPES["csv"]))
    resp["Content-Length"] = str(size)
    resp["Content-Disposition"] = f'attachment; filename="{fname}"'
    return resp


CONTENT_TYPES = {
    "csv": "text/csv; charset=utf-8",
    "json": "application/json",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def write_rows(raw, rows, cols, fmt, sheet="") -> None:
    """``rows`` as a file of ``fmt`` into the binary file ``raw``."""
    from .spreadsheet import csv_cell

    if fmt == "xlsx":
        _write_xlsx(raw, rows, cols, sheet)
        return
    out = _io.TextIOWrapper(raw, encoding="utf-8", newline="", write_through=True)
    if fmt == "json":
        out.write("[")
        for n, row in enumerate(rows):
            out.write(("," if n else "") + json.dumps(row))
        out.write("]")
    else:
        writer = csv.DictWriter(out, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: csv_cell(v) for k, v in row.items()})
    out.detach()


def _export_ids(raw, model):
    """The ids an export is restricted to - a comma-separated string (GET) or
    a list (POST) - or ``None`` when none were given. Raises ``ValueError``
    with a message for a malformed id or too long a list."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, str):
        items = raw.split(",")
    elif isinstance(raw, list):
        items = raw
    else:
        raise ValueError("Give a list of ids.")
    ids = [str(i).strip() for i in items if str(i).strip()]
    if len(ids) > MAX_EXPORT_IDS:
        raise ValueError(f"At most {MAX_EXPORT_IDS} ids per export.")
    pk = model._meta.pk
    try:
        return [pk.to_python(i) for i in ids]
    except DjangoValidationError:
        raise ValueError("One of the ids is not valid.") from None


def _export_xlsx(rows, cols, slug):
    buf = _io.BytesIO()
    write_rows(buf, rows, cols, "xlsx", slug)
    resp = HttpResponse(buf.getvalue(), content_type=CONTENT_TYPES["xlsx"])
    resp["Content-Disposition"] = f'attachment; filename="{slug}.xlsx"'
    return resp


def _write_xlsx(raw, rows, cols, title):
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter

    from .spreadsheet import xlsx_text_row

    wb = Workbook()
    ws = wb.active
    ws.title = (title or "Sheet")[:31]
    ws.append(cols)
    for cell in ws[1]:
        cell.font = cell.font.copy(bold=True)
    for row in rows:
        ws.append([row.get(c, "") for c in cols])
        xlsx_text_row(ws)
    for i in range(1, len(cols) + 1):
        ws.column_dimensions[get_column_letter(i)].width = 20
    ws.freeze_panes = "A2"
    wb.save(raw)


def _parse_upload(request):
    """Rows from a multipart xlsx ``file``, a pre-parsed JSON ``rows`` array, or
    raw ``content`` + ``format`` (csv/json)."""
    upload = request.FILES.get("file")
    if upload is not None:
        from openpyxl import load_workbook

        if upload.size and upload.size > MAX_IMPORT_BYTES:
            raise TooManyRows(
                f"The file is larger than {MAX_IMPORT_BYTES // (1024 * 1024)} MB."
            )
        _check_xlsx(upload)
        upload.seek(0)
        wb = load_workbook(upload, read_only=True, data_only=True)
        ws = wb.active
        # Stream the sheet and stop at the cap. It used to be list()-ed whole
        # before the cap was checked, so a few MB of compressed rows held a
        # web worker for most of a minute only to be refused (#225).
        rows = ws.iter_rows(values_only=True, max_col=MAX_IMPORT_COLUMNS)
        first = next(rows, None)
        if first is None:
            return []
        headers = [(str(h).strip() if h is not None else "") for h in first]
        out = []
        for scanned, r in enumerate(rows, start=1):
            if scanned > MAX_IMPORT_SCANNED_ROWS:
                raise TooManyRows(f"Too many rows (max {MAX_IMPORT_ROWS}).")
            d = {h: ("" if v is None else str(v)) for h, v in zip(headers, r)}
            if any(v != "" for v in d.values()):
                out.append(d)
                if len(out) > MAX_IMPORT_ROWS:
                    raise TooManyRows(f"Too many rows (max {MAX_IMPORT_ROWS}).")
        return out

    data = request.data or {}
    if isinstance(data.get("rows"), list):
        return [r for r in data["rows"] if isinstance(r, dict)]
    from .bulk_import import parse_rows

    return parse_rows(data.get("content", ""), data.get("format", "csv"))


_XLSX_TAG = re.compile(rb"<(?:\w{1,16}:)?(si|row|c)[\s>/]")


def _check_xlsx(upload) -> None:
    """Refuse a workbook that would unpack past the limits, reading only the
    zip directory and streaming the XML through a tag counter (#374).

    Every member counts towards the unpacked size; a zip entry is never
    read past its declared size, so the directory is a safe upper bound.
    Shared strings (``<si>``) are counted wherever they are, as is the
    widest row, because openpyxl loads the string table whole and builds a
    row at a time."""

    upload.seek(0)
    with zipfile.ZipFile(upload) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_XLSX_MEMBERS:
            raise FileTooLarge("The workbook has too many parts.")
        mb = MAX_XLSX_UNPACKED_BYTES // (1024 * 1024)
        if sum(i.file_size for i in infos) > MAX_XLSX_UNPACKED_BYTES:
            raise FileTooLarge(f"The workbook is too large once unpacked (max {mb} MB).")
        strings = 0
        for info in infos:
            if info.is_dir():
                continue
            cells = 0
            with zf.open(info) as f:
                tail = b""
                while True:
                    chunk = f.read(1024 * 1024)
                    buf = tail + chunk
                    cut = len(buf) if not chunk else max(len(buf) - 32, 0)
                    for m in _XLSX_TAG.finditer(buf, 0, len(buf)):
                        if m.start() >= cut:
                            break
                        tag = m.group(1)
                        if tag == b"si":
                            strings += 1
                            if strings > MAX_XLSX_SHARED_STRINGS:
                                raise FileTooLarge(
                                    "The workbook holds too many distinct texts "
                                    f"(max {MAX_XLSX_SHARED_STRINGS})."
                                )
                        elif tag == b"row":
                            cells = 0
                        else:
                            cells += 1
                            if cells > MAX_IMPORT_COLUMNS:
                                raise FileTooLarge(
                                    f"A row has too many columns (max {MAX_IMPORT_COLUMNS})."
                                )
                    if not chunk:
                        break
                    tail = buf[cut:]


#: More rows than this can be handed to a background run.
DIRECT_ROWS = 200


@extend_schema(
    summary="Upsert rows for an object type (dry-run preview or commit)",
    description=(
        "Saves the rows and answers with the outcome. A file that would take "
        "longer than a request may is not cut off: the answer then says how "
        "many rows were ``not_processed`` and which to ``continue_from`` "
        "(send the same file with ``start_row``). With ``background`` a file "
        f"of more than {DIRECT_ROWS} rows is handed to a background run and "
        "the answer is 202 with that ``run``; follow it at its ``url``."
    ),
    tags=["import-export"],
    request=inline_serializer(
        name="IoImportRequest",
        fields={
            "file": serializers.FileField(
                required=False,
                help_text="Multipart XLSX upload of rows to import.",
            ),
            "rows": serializers.ListField(
                child=serializers.DictField(),
                required=False,
                help_text="Pre-parsed array of row objects.",
            ),
            "content": serializers.CharField(
                required=False,
                help_text="Raw CSV or JSON body (paired with 'format').",
            ),
            "format": serializers.CharField(
                required=False,
                help_text="Format of 'content': 'csv' (default) or 'json'.",
            ),
            "filename": serializers.CharField(
                required=False,
                help_text="Name of the file 'content' came from, for the change log.",
            ),
            "dry_run": serializers.BooleanField(
                required=False,
                help_text="When true, validate and preview without committing.",
            ),
            "background": serializers.BooleanField(
                required=False,
                help_text=f"Hand more than {DIRECT_ROWS} rows to a background run.",
            ),
            "start_row": serializers.IntegerField(
                required=False,
                help_text="First row to import, counted from 1 (default 1).",
            ),
            "limit": serializers.IntegerField(
                required=False,
                help_text="Stop after this many rows.",
            ),
        },
    ),
    responses={
        200: OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=(
                "Import outcome: ``total``, ``created``, ``updated``, ``errors`` "
                "(per-row), ``dry_run``, ``preview`` (per-row when dry-run), "
                "``not_processed`` and ``continue_from`` (null when every row was done)."
            ),
        ),
        202: OpenApiResponse(
            response=OpenApiTypes.OBJECT, description="Handed to the background ``run``."),
        503: OpenApiResponse(description="No job queue for a background run; nothing was saved."),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def io_import_view(request, slug):
    seconds = _export_seconds()
    deadline = None if seconds is None else time.monotonic() + seconds
    res = _resolve(request, slug)
    if isinstance(res, Response):
        return res
    tenant, handler, model = res
    dry_run = truthy(request.data.get("dry_run"))
    try:
        importer = RowImporter(request, tenant, handler, model, slug, dry_run=dry_run)
    except Refused as exc:
        return exc.response

    try:
        start = _whole_number(request.data, "start_row", 1) - 1
        limit = _whole_number(request.data, "limit", None)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    try:
        rows = _parse_upload(request)
    except TooManyRows as exc:
        return Response({"detail": str(exc)}, status=400)
    except Exception as exc:  # noqa: BLE001
        reason = public_error(exc, "see the server log", expected=UNREADABLE_FILE)
        return Response({"detail": f"Couldn't parse file: {reason}"}, status=400)
    if not rows:
        return Response({"detail": "No rows found."}, status=400)
    if len(rows) > MAX_IMPORT_ROWS:
        return Response(
            {"detail": f"Too many rows (max {MAX_IMPORT_ROWS})."}, status=400
        )
    if start >= len(rows):
        return Response({"detail": f"The file has {len(rows)} rows."}, status=400)
    stop = len(rows) if limit is None else min(len(rows), start + limit)

    filename, fmt = _import_source(request)
    if truthy(request.data.get("background")) and stop - start > DIRECT_ROWS:
        from .io_runs import start_import

        return _run_response(lambda: start_import(
            request, tenant, handler, rows[:stop], done=start, filename=filename, fmt=fmt,
            dry_run=dry_run))

    from audit.context import cause

    with cause(import_cause(filename)):
        out = importer.run(rows, start, stop, deadline)
    if not dry_run and (out.created or out.updated):
        from compliance.runs import request_run

        request_run(tenant.pk)
    left = len(rows) - out.end
    return Response({
        "total": len(rows), "created": out.created, "updated": out.updated,
        "errors": out.errors, "dry_run": dry_run, "preview": out.preview,
        "not_processed": left, "continue_from": out.end + 1 if left else None,
    })


def _whole_number(data, name, default):
    raw = data.get(name)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = 0
    if value < 1:
        raise ValueError(f"{name}: give a whole number from 1.")
    return value


def _import_source(request) -> tuple[str, str]:
    """``(file name, csv | json | xlsx)`` of what is being imported."""
    upload = request.FILES.get("file")
    if upload is not None:
        return os.path.basename(upload.name or "")[:200], "xlsx"
    name = os.path.basename(str(request.data.get("filename") or ""))[:200]
    is_json = isinstance(request.data.get("rows"), list) or request.data.get("format") == "json"
    return name, "json" if is_json else "csv"


def import_cause(filename: str) -> str:
    """What the change log says about every change a file made."""
    return f"Import: {filename}" if filename else "Import"
