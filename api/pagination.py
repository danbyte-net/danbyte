"""DRF pagination for every list endpoint.

A list request without ``?page_size=`` answers one page of
``settings.API_PAGE_SIZE`` rows (100 unless the deployment sets
``API_PAGE_SIZE``), with ``count``, ``next`` and ``previous``. A caller that
wants more names it: ``?page_size=`` up to ``settings.API_MAX_PAGE_SIZE``
(2,000 unless the deployment sets ``API_MAX_PAGE_SIZE``), or walks ``next``.
The default used to be a 10,000 cap, which made an unparameterized list of a
large tenant hold a sync worker for seconds (#447); the cap itself was 10,000
until a few such pages held every worker (#452). Pages above
``API_LARGE_PAGE_THRESHOLD`` (1,000) are also limited per token or user
(``core.middleware.LargePageGuardMiddleware``).

Every page is cut from a total order: a list sorted by a column that can
repeat (a VLAN ID, a timestamp) gets the primary key as its last term, so
walking the pages returns each row exactly once (#529). And a page reads
its ids first, then those rows in full (#532, :func:`api.list_table.
page_by_ids`): a deep page or a sort on a joined column costs about what
page 1 does.

``?cursor=`` reads a list that changes under the reader (#579): pages cut by
"after this id" instead of by number, so rows added or deleted between two
requests never shift the rest. See :class:`_CursorPages`.
"""
import hashlib
import json

from django.conf import settings
from django.core import signing
from django.db.models import F, QuerySet
from django.db.models.expressions import OrderBy
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.utils.urls import replace_query_param


def _unique_term(model, term) -> bool:
    """Is ``term`` (an ORDER BY term) a column no two rows share?"""
    if isinstance(term, OrderBy):
        term = term.expression
    if isinstance(term, F):
        name = term.name
    elif isinstance(term, str):
        name = term.lstrip("-")
    else:
        return False
    if name in ("pk", "?"):
        return name == "pk"
    if "__" in name:
        return False
    try:
        field = model._meta.get_field(name)
    except Exception:  # noqa: BLE001 - an annotation, not a field
        return False
    return bool(getattr(field, "primary_key", False) or getattr(field, "unique", False))


def stable_order(queryset):
    """``queryset`` with a total order: the primary key appended when its
    ORDER BY can tie (#529). Unordered querysets get the key alone. Union
    and ``values()`` querysets are returned as they are: their ORDER BY may
    only name what they select."""
    if not isinstance(queryset, QuerySet):
        return queryset
    q = queryset.query
    if q.combinator or queryset._fields is not None or q.is_sliced or q.extra_order_by:
        return queryset
    if q.order_by:
        terms = list(q.order_by)
    elif q.default_ordering and queryset.model._meta.ordering:
        terms = list(queryset.model._meta.ordering)
    else:
        terms = []
    if terms and _unique_term(queryset.model, terms[-1]):
        return queryset
    return queryset.order_by(*terms, "pk")


def _pages_by_ids(queryset) -> bool:
    """Can ``queryset`` be paged by its ids first? Not a DISTINCT (its ORDER
    BY must be in its SELECT), a union, a ``values()`` list or a grouped
    aggregate: those are paged in one query as before."""
    if not isinstance(queryset, QuerySet):
        return False
    q = queryset.query
    return not (
        q.distinct or q.combinator or queryset._fields is not None or q.is_sliced
        or q.group_by is not None or q.extra or q.extra_order_by
    )


CURSOR = "cursor"
#: What may differ between two requests of one read: the place in it, how much
#: of it to answer, and nothing that says which rows it is about.
_NOT_THE_QUESTION = frozenset({CURSOR, "page_size", "count", "format", "strict", "_"})
_SALT = "danbyte.list-cursor"


def by_cursor(request) -> bool:
    """Whether this request reads its list with ``?cursor=`` (empty for the
    first page)."""
    return request is not None and CURSOR in request.query_params


def refuse_ordering(request) -> None:
    """A cursor read is in order of id, the one thing about a row that never
    changes: a row renamed while it is read by name could be met twice, or
    not at all."""
    if (request.query_params.get("ordering") or "").strip() not in ("", "id"):
        raise ValidationError({"ordering": (
            "A cursor reads in order of id, because other values can change while "
            "you read. Leave ordering out, or page with page=.")})


def _no_cursor() -> ValidationError:
    return ValidationError({CURSOR: "This list can't be read with a cursor. Page with page=."})


class _CursorPages:
    """The rows of a list in order of id, each page those after the last id of
    the one before.

    The cursor carries that id and a fingerprint of the question - the list,
    the tenant, the site worked in and every filter - and is signed. It says
    where to go on, never what may be read: the list's own query, with the
    caller's tenant, sites and grants, is run anew for each page.
    """

    def __init__(self, queryset, request, page_size):
        if not isinstance(queryset, QuerySet):
            raise _no_cursor()
        q = queryset.query
        if (q.combinator or queryset._fields is not None or q.is_sliced
                or q.distinct_fields or q.extra_order_by):
            raise _no_cursor()
        if (request.query_params.get("page") or "") != "":
            raise ValidationError({"page": "Send page or cursor, not both."})
        refuse_ordering(request)
        self.queryset = queryset.order_by()
        self.request = request
        self.page_size = page_size
        self.question = _question(request, queryset.model)
        self.after = self._read(request.query_params.get(CURSOR) or "")
        self.last = None

    def _read(self, raw: str):
        if not raw:
            return None
        try:
            got = signing.loads(raw, salt=_SALT)
            question, after = got["q"], got["a"]
        except (signing.BadSignature, KeyError, TypeError, ValueError):
            raise ValidationError({CURSOR: (
                "Not a cursor this list gave out. Start again with an empty one.")}) from None
        if question != self.question:
            raise ValidationError({CURSOR: (
                "This cursor is from a read with other filters, or of another list or "
                "tenant. Send the filters it was made with, or start again with an "
                "empty one.")})
        return after

    def rows(self) -> list:
        from .list_table import fans_out

        qs = self.queryset
        if self.after is not None:
            qs = qs.filter(pk__gt=self.after)
        ids = qs.values_list("pk", flat=True).prefetch_related(None).order_by("pk")
        if fans_out(qs):
            # A filter over a to-many link gives a row once per match.
            ids = ids.distinct()
        ids = list(ids[: self.page_size + 1])
        if len(ids) > self.page_size:
            ids.pop()
            self.last = ids[-1]
        # A row deleted since the line above is left out; the place in the
        # read is the id's, so nothing else moves.
        found = {row.pk: row for row in self.queryset.filter(pk__in=ids)} if ids else {}
        return [found[pk] for pk in ids if pk in found]

    def next_link(self) -> str | None:
        if self.last is None:
            return None
        token = signing.dumps({"q": self.question, "a": str(self.last)}, salt=_SALT)
        return replace_query_param(self.request.build_absolute_uri(), CURSOR, token)

    def total(self) -> int | None:
        if (self.request.query_params.get("count") or "").strip().lower() not in ("true", "1"):
            return None
        from .list_table import row_count

        return row_count(self.queryset)


def _question(request, model) -> str:
    """A short digest of what a read is about. The names are taken without
    marking them as read (core.query_params), so an unknown one is still
    refused."""
    from auth_api.working_site import session_site

    from .views import _get_active_tenant

    params = getattr(request, "_request", request).GET
    tenant = _get_active_tenant(request)
    site = session_site(request, tenant)
    asked = sorted(
        (name, sorted(values)) for name, values in params.lists()
        if name not in _NOT_THE_QUESTION
    )
    what = [request.path, model._meta.label_lower, str(getattr(tenant, "pk", "")),
            str(getattr(site, "pk", "")), asked]
    return hashlib.sha256(json.dumps(what).encode()).hexdigest()[:24]


class StablePagination(PageNumberPagination):
    """Pages cut from a total order (#529), by ids first (#532), or read with
    a cursor (#579)."""

    cursor_pages = None

    def paginate_queryset(self, queryset, request, view=None):
        if by_cursor(request):
            self.display_page_controls = False
            self.cursor_pages = _CursorPages(queryset, request, self.get_page_size(request))
            return self.cursor_pages.rows()
        queryset = stable_order(queryset)
        if not _pages_by_ids(queryset):
            return super().paginate_queryset(queryset, request, view)
        from .list_table import page_by_ids

        parent = super()
        rows = page_by_ids(queryset, lambda ids: parent.paginate_queryset(ids, request, view))
        if rows is not None:
            self.page.object_list = rows
        return rows

    def get_paginated_response(self, data):
        pages = self.cursor_pages
        if pages is None:
            return super().get_paginated_response(data)
        total = pages.total()
        return Response({
            **({} if total is None else {"count": total}),
            "next": pages.next_link(), "previous": None, "results": data,
        })

    def get_schema_operation_parameters(self, view):
        return [*super().get_schema_operation_parameters(view), {
            "name": CURSOR, "required": False, "in": "query",
            "description": (
                "Read the list in order of id, unmoved by rows added or deleted "
                "meanwhile. Empty for the first page, then follow `next`."),
            "schema": {"type": "string"},
        }, {
            "name": "count", "required": False, "in": "query",
            "description": "With `cursor`: `true` also counts every matching row.",
            "schema": {"type": "boolean"},
        }]


class StandardResultsSetPagination(StablePagination):
    page_size_query_param = "page_size"

    # Read per request rather than frozen at import, so the setting (and a
    # test's override_settings) always applies.
    @property
    def page_size(self) -> int:
        return settings.API_PAGE_SIZE

    @property
    def max_page_size(self) -> int:
        # Bounded so ?page_size=100000 can't force serialization of an
        # amplified, memory-heavy response (DoS).
        return settings.API_MAX_PAGE_SIZE
