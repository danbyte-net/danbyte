"""Imports and exports as background runs (``jobs.runs``): what they keep,
how one batch goes, and what they tell the person who started them."""
from __future__ import annotations

import json
import tempfile

from django.db import transaction

from auth_api import prove, working_site
from auth_api.object_types import model_for, registry_payload
from jobs import run_files
from jobs.models import RunIssue
from jobs.runs import Handler, Stop, create, register, stopped_at

from .io import io_for
from .io_files import RowStore, Source, TooManyRows

#: Failed rows an Excel file is made for; a sheet is built in memory.
MAX_FAILED_SHEET = 5000
#: The column a failed-rows file carries beside the file's own. An import
#: ignores it, so the corrected file can be sent as it is.
REASON = "import_error"


def type_label(slug: str) -> str:
    return next((e["label"] for e in registry_payload() if e["slug"] == slug), slug)


def _tally(counts: dict, words) -> str:
    """ "4,950 created, 50 failed" - the outcomes that happened."""
    return ", ".join(f"{counts[k]:,} {word}" for k, word in words if counts.get(k))


# ── import ───────────────────────────────────────────────────────────────────


def start_import(request, tenant, handler, source, rows, *, stop, done=0, filename="",
                 dry_run=False, only_if_valid=False, limit=None, allowed=""):
    """``rows`` is the read :class:`RowStore`, or ``None`` when the file was
    too large to read in the request: the run then keeps it as it came."""
    # What was sent, however far this request got with reading it.
    content = ([source.digest(), dry_run, only_if_valid, done, limit]
               if request.headers.get("Idempotency-Key") else None)
    params = {"dry_run": dry_run, "format": source.fmt}
    if allowed:
        params["allowed"] = allowed
    if only_if_valid and not dry_run:
        # Look at every row first; `start` is where the import then begins.
        params.update(only_if_valid=True, checking=True, start=done)
    if rows is None:
        source.fh.seek(0)
        chunks = iter(lambda: source.fh.read(1 << 20), b"")
        params["unread"] = True
        total = None
    else:
        # The columns in the file's own order, which the database would not keep.
        chunks, total = rows.chunks(stop), stop
        params["columns"] = list(rows.columns)
    return create(
        request, tenant, kind="import", title=type_label(handler.slug),
        object_type=handler.slug, params=params, total=total, done=done,
        input_name=filename or f"{handler.slug}.{source.fmt}", chunks=chunks,
        content=content,
    )


def import_finished(tenant_id, slug, run_id="", **outcome) -> None:
    """The one webhook message about a whole import. A small file imported
    directly has no run, so no id."""
    from integrations import webhooks

    webhooks.import_finished(tenant_id, slug, run_id, outcome)


def is_check(run) -> bool:
    """Whether the run writes nothing now: a check, or the check that comes
    before an import that wants every row to be fine."""
    return bool(run.params.get("dry_run") or run.params.get("checking"))


class ImportRun(Handler):
    kind = "import"

    def open(self, run, beat):
        path = run_files.input_path(run)
        try:
            if run.params.get("unread"):
                self._read(run, path, beat)
            return RowStore.open(path)
        except FileNotFoundError:
            raise Stop("The uploaded file is no longer there.") from None

    @staticmethod
    def _read(run, path, beat) -> None:
        """Turn the file as it came into rows, once."""
        from .io_import import UNREADABLE_FILE

        rows = RowStore()
        try:
            with open(path, "rb") as fh:
                source = Source.of_file(fh, f"x.{run.params['format']}", path.stat().st_size)
                source.read_into(rows, beat=beat)
        except FileNotFoundError:
            raise
        except TooManyRows as exc:
            raise Stop(str(exc)) from None
        except UNREADABLE_FILE as exc:
            raise Stop(f"Couldn't parse file: {exc}") from None
        if run.done >= len(rows):
            raise Stop(f"The file has {len(rows)} rows.")
        run_files.write(path, rows.chunks())
        run.total = len(rows)
        run.params = {**run.params, "columns": list(rows.columns), "unread": False}

    def cause(self, run) -> str:
        return f"Import: {run.input_name}"

    def step(self, run, opened, request, tenant, limit):
        from .io_import import BATCH_ROWS, Refused, RowImporter

        handler, model = io_for(run.object_type), model_for(run.object_type)
        if handler is None or model is None:
            raise Stop("This object type isn't importable.")
        # What was asked when it was started holds for all of it, however long it
        # waited. A token's switch is looked at again.
        allowed = run.params.get("allowed")
        if allowed == "person" or (allowed == "token" and request.auth is not None
                                   and prove.token_reads_secrets(request.auth)):
            prove.keep_for_this(request)
        try:
            importer = RowImporter(request, tenant, handler, model, run.object_type,
                                   dry_run=is_check(run))
        except Refused as exc:
            raise Stop(str(exc)) from None
        out = importer.batch(opened, run.done, limit=limit or BATCH_ROWS)
        run.done = out.end
        for name, n in (("created", out.created), ("updated", out.updated),
                        ("failed", len(out.errors))):
            run.counts[name] = run.counts.get(name, 0) + n
        RunIssue.objects.bulk_create(
            RunIssue(run=run, number=e["row"], message=e["error"], data=opened[e["row"] - 1])
            for e in out.errors)
        last = run.done >= len(opened)
        if last and run.params.get("checking") and not run.counts["failed"]:
            run.params["checking"] = False
            run.done = run.params["start"]
            run.counts = {}
            return False
        if last and not is_check(run) and (
                run.counts.get("created") or run.counts.get("updated")):
            # The rules about connections judge the rows that came in.
            from compliance.runs import request_run

            transaction.on_commit(lambda: request_run(tenant.pk))
        return last

    def verdict(self, run):
        if run.params.get("checking"):
            failed = run.counts["failed"]
            run.counts = {"failed": failed}  # what the check found new is not there
            return run.FAILED, (
                f"Nothing was imported: {failed:,} of {run.total - run.params['start']:,} rows "
                f"{'has an error' if failed == 1 else 'have errors'}.")
        return run.DONE, ""

    def ended(self, run):
        if run.params.get("dry_run") or (run.state == run.CANCELLED and not run.counts):
            return
        nothing = is_check(run)
        import_finished(
            run.tenant_id, run.object_type, run.pk, state=run.state, file=run.input_name,
            total=run.total, created=0 if nothing else run.counts.get("created", 0),
            updated=0 if nothing else run.counts.get("updated", 0),
            failed=run.counts.get("failed", 0), detail=run.detail, started_by=run.user_name)

    def notice(self, run):
        if run.state == run.FAILED and run.done >= (run.total or 0):
            return f"{run.title}: nothing imported", run.detail
        dry = is_check(run)
        words = (("created", "new" if dry else "created"),
                 ("updated", "to update" if dry else "updated"), ("failed", "failed"))
        tally = _tally(run.counts, words) or "no rows"
        if run.state == run.FAILED:
            return f"{run.title}: {stopped_at(run).lower()}", f"{tally}. {run.detail}"
        return f"{run.title}{' checked' if dry else ''}: {tally}", run.input_name

    def issues_file(self, run):
        """The rows that failed, as they came plus the reason, in the format
        they came in - CSV when they are too many for a sheet."""
        fmt = run.params.get("format") or "csv"
        if fmt == "xlsx" and run.counts.get("failed", 0) > MAX_FAILED_SHEET:
            fmt = "csv"
        rows = ({**i.data, REASON: i.message}
                for i in run.issues.order_by("number").iterator(chunk_size=500))
        cols = [c for c in run.params.get("columns") or [] if c != REASON] + [REASON]
        from .io_views import write_rows

        buf = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)  # noqa: SIM115
        write_rows(buf, rows, cols, fmt, run.object_type)
        return buf, fmt


# ── export ───────────────────────────────────────────────────────────────────


def start_export(request, tenant, handler, plan, *, params, ids, site):
    keep = {k: v for k, v in params.items() if k not in ("ids", "background")}
    chunks = None if ids is None else [json.dumps([str(i) for i in ids]).encode()]
    return create(
        request, tenant, kind="export", title=type_label(handler.slug),
        object_type=handler.slug,
        params={"query": keep, "selected": ids is not None, "format": plan.fmt,
                "site": str(site.pk) if site is not None else None},
        total=plan.count(), chunks=chunks,
    )


class ExportRun(Handler):
    kind = "export"
    batched = False

    def open(self, run, beat):
        if not run.params.get("selected"):
            return None
        try:
            return json.loads(run_files.input_path(run).read_bytes())
        except FileNotFoundError:
            raise Stop("The list of selected rows is no longer there.") from None

    def whole(self, run, opened, request, tenant, beat):
        from . import io_views as v
        from .io_import import api_refusal

        slug = run.object_type
        handler, model = io_for(slug), model_for(slug)
        if handler is None or model is None or not v._can(request, tenant, slug, "view"):
            raise Stop(f"You can't view {slug}.")
        refused = api_refusal(handler, request, "list")
        if refused is not None:
            raise Stop("This object type is not available now.")
        site = None
        if run.params.get("site"):
            site = working_site.pick(request.user, tenant, run.params["site"])
            if site is None:
                raise Stop("The site this export was for is no longer yours to view.")
        try:
            plan = v.ExportPlan(request, tenant, handler, model,
                                run.params.get("query") or {}, opened, site)
            plan.check_size()
        except (v.ExportRefused, v.ExportTooLarge) as exc:
            raise Stop(str(exc)) from None
        run.total = plan.count()
        run.done = 0

        def paced(objs, to_row):
            for obj in objs:
                yield to_row(obj)
                run.done += 1
                beat(run.done)

        def write(path):
            with open(path, "wb") as fh:
                rows = paced(plan.qs.iterator(chunk_size=500), plan.to_row)
                v.write_rows(fh, rows, plan.cols, plan.fmt, slug)

        run.output_size = run_files.write_with(run_files.output_path(run), write)
        run.output_name = plan.fname
        run.total = run.done
        run.counts = {"exported": run.done}

    def notice(self, run):
        if run.state == run.FAILED:
            return f"{run.title}: the export stopped", run.detail
        return f"{run.title}: export ready", f"{run.done:,} rows"


register(ImportRun())
register(ExportRun())
