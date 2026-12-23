"""Importing rows: one batch at a time, for the request and the run alike.

:class:`RowImporter` holds what a person may import into one type and saves
rows the way the API does. A batch is short (:data:`BATCH_ROWS`,
:data:`BATCH_SECONDS`) because object numbers stay locked until it commits: a
long one would keep colleagues from creating anything of that type. Each row
has a savepoint, so a refused row undoes only itself.
"""
from __future__ import annotations

import contextlib
import copy
import csv
import time
import zipfile
from dataclasses import dataclass, field

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db import DatabaseError, connection, transaction
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from auth_api import prove, rbac
from auth_api.prove import wants_proof
from core import batch_memo, numbers
from core.errors import public_error
from core.secret_routes import ASKING_TYPES
from jobs.runs import LOCK_WAIT_MS, is_lock_conflict

from . import search_index
from .bulk_import import plain_db_error
from .io import _as_method, _flat

BATCH_ROWS = 50
#: About the longest a colleague creating the same type waits for a number.
BATCH_SECONDS = 0.3
#: Pauses between tries when a colleague's save holds a lock a row needs.
_BUSY_WAITS = (0.1, 0.2, 0.4, 0.8, 1.5, 2, 2, 2)

#: A spreadsheet or CSV that does not read: a bad value, a damaged zip,
#: malformed CSV. Anything else is a bug, logged and not echoed.
UNREADABLE_FILE = (ValueError, csv.Error, zipfile.BadZipFile)


class Refused(Exception):
    """This person may not import this type; carries the API's answer."""

    def __init__(self, response: Response):
        super().__init__(" ".join(_flat(response.data)))
        self.response = response


class PermissionRow(Exception):
    """A per-row RBAC rejection (rolled back, reported, batch continues)."""


@dataclass
class Batch:
    """What became of the rows from ``start`` up to ``end``, counted from 0."""

    end: int
    created: int = 0
    updated: int = 0
    #: ``{"row": <counted from 1>, "error": …}``
    errors: list = field(default_factory=list)
    preview: list = field(default_factory=list)

    def add(self, other: Batch) -> None:
        self.end = other.end
        self.created += other.created
        self.updated += other.updated
        self.errors += other.errors
        self.preview += other.preview


class RowImporter:
    """Raises :class:`Refused` when the person may import nothing here."""

    def __init__(self, request, tenant, handler, model, slug, *, dry_run=False):
        self.request = _as_method(request, "POST")
        self.user = request.user
        self.tenant = tenant
        self.handler = handler
        self.dry_run = dry_run
        self.model_label = model._meta.label_lower
        self.what = f"import {model._meta.verbose_name_plural}"
        if not handler.importable():
            # Import writes only what the API can write (#364).
            raise Refused(Response({"detail": "This object type isn't importable."}, status=400))
        self._gate(slug)

        # Row scope for update-target / create-target enforcement.
        def scope(action):
            return handler.visible_rows(rbac.restrict_queryset(
                handler.own_rows(tenant), self.user, tenant, slug, action,
            ), self.user)

        self.change_qs, self.add_qs = scope("change"), scope("add")

    def _gate(self, slug) -> None:
        def can(action):
            return self.user.is_superuser or rbac.has_action(
                self.user, self.tenant, slug, action)

        can_add, can_change = can("add"), can("change")
        if not (can_add or can_change):
            raise Refused(Response({"detail": f"You can't import {slug}."}, status=403))
        # The API's own gates, before any row is read (#388): what it refuses
        # for a create or an update - an integration switched off, an
        # admin-only permission class, a method it does not take - import
        # refuses too. One refused action leaves its rows to the per-row
        # permission error.
        refusals = {}
        for action, allowed in (("create", can_add), ("update", can_change)):
            if allowed:
                refused = api_refusal(self.handler, self.request,
                                      "create" if action == "create" else "partial_update")
                if refused is not None:
                    refusals[action] = refused
        self.can_add = can_add and "create" not in refusals
        self.can_change = can_change and "update" not in refusals
        if not (self.can_add or self.can_change):
            raise Refused(next(iter(refusals.values())))
        self.reasons = {a: " ".join(_flat(r.data)) for a, r in refusals.items()}

    def batch(self, rows, start: int, *, stop: int | None = None, limit: int = BATCH_ROWS,
              seconds: float | None = None) -> Batch:
        """Save the rows from ``start`` up to ``stop`` until ``limit`` rows or ``seconds`` are used,
        at least one. A row that hits a lock someone else holds raises the
        database's error, for the caller to roll back and try again.

        A dry run saves each row too and undoes it, so it refuses what the
        import would."""
        out = Batch(end=start)
        stop = len(rows) if stop is None else stop
        until = time.monotonic() + (BATCH_SECONDS if seconds is None else seconds)
        counting = numbers.previewed() if self.dry_run else contextlib.nullcontext()
        with counting, batch_memo.batch_memo():
            with search_index.deferred(flush=False) as pending:
                while out.end < stop and out.end - start < limit:
                    self._row(out.end + 1, rows[out.end], out)
                    out.end += 1
                    if time.monotonic() > until:
                        break
            if not self.dry_run:
                search_index.write_deferred(pending)
        return out

    def run(self, rows, start: int, stop: int, deadline: float | None) -> Batch:
        """Batches in transactions of their own, up to row ``stop`` or until
        ``deadline`` (monotonic) passes."""
        out = Batch(end=start)
        tries = 0
        while out.end < stop:
            left = None if deadline is None else deadline - time.monotonic()
            if left is not None and left <= 0:
                break
            try:
                done = self._own_transaction(
                    rows, out.end, stop, 1 if tries else BATCH_ROWS, left)
            except DatabaseError as exc:
                if not is_lock_conflict(exc) or tries >= len(_BUSY_WAITS):
                    raise
                time.sleep(_BUSY_WAITS[tries])
                tries += 1
                continue
            tries = 0
            out.add(done)
        return out

    def looking(self) -> RowImporter:
        """The same, saving nothing."""
        out = copy.copy(self)
        out.dry_run = True
        return out

    def ask_first(self, rows, start: int, stop: int, deadline: float | None) -> None:
        """One question for the whole file, before a row is saved: whether any
        row says where a kept secret goes is found by trying them (and undoing
        it), for the few types that can. A file too long to try asks. Raises what
        the API answers; once past it, the rest of this import doesn't ask."""
        if self.dry_run or self.model_label not in ASKING_TYPES \
                or not prove.in_browser(self.request):
            return  # a dry run saves nothing, so it can ask on the way
        if self.looking().run(rows, start, stop, deadline).end < stop:
            prove.require_proof(self.request, self.what)
        elif prove.seconds_left(self.request):
            pass  # nothing asked, or it was answered just now
        else:
            return
        prove.keep_for_this(self.request)

    def _own_transaction(self, rows, start, stop, limit, left) -> Batch:
        seconds = BATCH_SECONDS if left is None else min(BATCH_SECONDS, left)
        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute(f"SET LOCAL lock_timeout = {int(LOCK_WAIT_MS)}")
            return self.batch(rows, start, stop=stop, limit=limit, seconds=seconds)

    def _row(self, number: int, row: dict, out: Batch) -> None:
        handler, tenant = self.handler, self.tenant
        try:
            with transaction.atomic():
                existing = handler.lookup(row, tenant, self.user)
                if existing is not None and not self.change_qs.filter(
                    pk=existing.pk
                ).exists():
                    raise PermissionRow("not permitted to update this row")
                obj, action, changes, tag_names = handler.apply(
                    existing, row, tenant, self.user, request=self.request
                )
                if action == "create" and not self.can_add:
                    raise PermissionRow(self.reasons.get(
                        "create", "creating new rows needs 'add' permission"))
                if action == "update" and not self.can_change:
                    raise PermissionRow(self.reasons.get(
                        "update", "updating rows needs 'change' permission"))

                # Saved through the type's API hooks in a dry run too, then
                # rolled back, so the preview refuses what the commit would.
                obj = handler.commit(obj, tag_names)
                # Site-scope guard: the saved row must be in the user's
                # add/change scope (mirrors the viewset's create/update guard),
                # so an edit cannot move a row out of the sites they may edit.
                scope_qs = self.add_qs if action == "create" else self.change_qs
                if not scope_qs.filter(pk=obj.pk).exists():
                    raise PermissionRow(
                        "the row falls outside the sites you may edit"
                    )
                if transaction.get_rollback():
                    # Something swallowed a database error: the row would be
                    # undone without a word, and counted.
                    raise DatabaseError("row rolled back")
                if self.dry_run:
                    transaction.set_rollback(True)
        except PermissionDenied as exc:
            if wants_proof(exc):
                raise  # a question, not an error of this row
            out.errors.append({"row": number, "error": row_error(exc), "action": "permission"})
        except (PermissionRow, DjangoPermissionDenied) as exc:
            out.errors.append({"row": number, "error": str(exc), "action": "permission"})
        except DatabaseError as exc:
            if is_lock_conflict(exc):
                raise
            # Validation catches what it can; the database's own refusal is
            # worded plainly, never its text with constraint names and ids.
            out.errors.append({"row": number, "error": plain_db_error(exc)})
        except Exception as exc:  # noqa: BLE001
            out.errors.append({"row": number, "error": row_error(exc)})
        else:
            if action == "create":
                out.created += 1
            else:
                out.updated += 1
            if self.dry_run:
                out.preview.append({
                    "row": number, "action": action,
                    "key": row_key(handler, row), "changes": changes,
                })
                return
            # Rows a create makes in bulk (a device's ports) send no signal.
            batch_memo.forget(handler.model)
            return
        # Undone: nothing remembered since may name what is no longer there.
        batch_memo.forget()


def api_refusal(handler, request, action):
    """The API's refusal of ``action`` on this type as a ``Response`` - an
    integration or plugin switched off, a permission class, a method the
    viewset does not take - or ``None`` when the API would serve it (#388)."""
    from rest_framework.exceptions import APIException

    try:
        handler.api_gate(request, action)
    except APIException as exc:
        detail = exc.detail if isinstance(exc.detail, (dict, list)) else {"detail": exc.detail}
        return Response(detail, status=exc.status_code)
    return None


def row_error(exc: Exception) -> str:
    """One row's refusal for the import report. Validation and API errors
    are written for the user; anything else is logged and not echoed."""
    from rest_framework.exceptions import APIException

    # Name the field: "name: This field cannot be blank." beats a bare
    # "This field cannot be blank." with five columns to guess from.
    md = getattr(exc, "message_dict", None)
    msgs = (
        [f"{k}: {' '.join(v)}" if k != "__all__" else " ".join(v) for k, v in md.items()]
        if md else getattr(exc, "messages", None)
    )
    if msgs:
        return "; ".join(msgs)
    if isinstance(exc, APIException):
        detail = exc.detail
        if isinstance(detail, dict) and "code" in detail and "detail" in detail:
            msgs = _flat(detail["detail"])
        elif isinstance(detail, dict):
            msgs = [
                " ".join(_flat(v)) if k in ("non_field_errors", "detail")
                else f"{k}: {' '.join(_flat(v))}"
                for k, v in detail.items()
            ]
        else:
            msgs = _flat(detail)
        if msgs:
            return "; ".join(msgs)
    return public_error(
        exc, "This row could not be imported. The details are in the server log.",
        expected=(ValueError, LookupError),
    )


def row_key(handler, row) -> str:
    if handler.natural_key:
        return " / ".join(str(row.get(k, "")) for k in handler.natural_key)
    return str(row.get("id", ""))
