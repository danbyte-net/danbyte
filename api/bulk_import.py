"""Generic bulk import - create rows of any registered, tenant-scoped object
type from CSV or JSON.

Works directly off the Django model (no per-type wiring): scalar columns are
coerced to the field type, foreign keys are resolved by pk / slug / name within
the active tenant, and each row is validated with ``full_clean`` before saving.
Per-row errors are collected so one bad row doesn't sink the batch. A dry run
validates without writing.

Trade-off (documented): this bypasses DRF serializer logic (e.g. gateway
autospawn, IP-in-prefix checks). It's a bulk-load tool, not the per-object API.
The round-trip import in :mod:`api.io` adds the type's serializer validation on
top; the field helpers here are shared by both.
"""
from __future__ import annotations

import csv
import io
import json
import uuid

from django.core.exceptions import FieldError, ValidationError
from django.db import DatabaseError, transaction
from django.db.models import UniqueConstraint

from core import batch_memo
from core.errors import public_error

# Field names never set from import input (managed by the system).
_SKIP = {"id", "created_at", "updated_at", "tenant"}
# Natural keys tried, in order, when resolving a FK by value. Includes the
# human-readable keys the round-trip exporter writes (cidr, vlan number, IP,
# rd…) so an edited spreadsheet resolves back to the right object.
_FK_LOOKUPS = [
    "pk", "slug", "name", "model", "cidr", "rd", "vlan_id", "ip_address",
    "address", "asn", "contract_number",
]
# Cell values that mean "no link" on a nullable foreign key (a VRF cell left
# empty is the global table).
NONE_WORDS = ("", "global", "none", "-")
# Related models never used to narrow a reference to the row's scope: they
# describe an object rather than contain it, so sharing one says nothing about
# which same-named object a cell means.
_NON_SCOPE_MODELS = {"api.status", "auth.user", "auth.group", "contenttypes.contenttype"}
# Where a row's secret lives in the secret store (a PSK, a CSR's private key,
# an ACME account key). Danbyte derives these and the API never shows them; a
# file that set one could point a row at another row's key, and the reveal
# would read that one (#365, #383).
_SECRET_REF_FIELDS = {
    "psk_secret_path", "psk_secret_provider", "ppk_secret_path", "ppk_secret_provider",
    "key_ref", "account_ref",
}


def _exportable_fields(model):
    """Concrete fields a round-trip file carries: everything but the system
    columns, secrets and a model's ``IO_SKIP_FIELDS``. Includes read-only
    columns such as ``numid``."""
    from core.secret_fields import is_secret_field

    out = []
    skip = getattr(model, "IO_SKIP_FIELDS", ())
    for f in model._meta.concrete_fields:
        if f.name in _SKIP or f.name in skip or f.auto_created:
            continue
        # Credentials never round-trip through spreadsheets: no export
        # column (EncryptedJSONField decrypts on read!) and no import
        # column (set secrets through their own endpoints).
        if is_secret_field(model, f) or f.name in _SECRET_REF_FIELDS:
            continue
        out.append(f)
    return out


def _importable_fields(model):
    """The exportable fields an import may set. A column the model marks
    ``editable=False`` (``numid``) is export-only, as it is read-only in the
    API (#349). So is a stored file: a cell could otherwise point the object
    at any file in media storage."""
    from django.db.models import FileField

    return [
        f for f in _exportable_fields(model)
        if f.editable and not isinstance(f, FileField)
    ]


def importable_field_names(model) -> list[dict]:
    info = []
    for f in _importable_fields(model):
        info.append({
            "name": f.name,
            "kind": "fk" if f.is_relation else f.get_internal_type(),
            "required": not (f.blank or f.null or f.has_default()),
        })
    return info


def fk_base_queryset(field, tenant, user=None):
    """The objects a foreign-key cell may name: the related model's rows in
    the tenant, narrowed to what ``user`` may view."""
    related = field.related_model
    qs = related._default_manager.all()
    if any(c.name == "tenant" for c in related._meta.concrete_fields):
        qs = qs.filter(tenant=tenant)
    else:
        # Rows tenant-scoped through a parent (an interface through its
        # device) resolve inside the tenant too, as their API fields do.
        from .serializers import _PARENT_TENANT_PATH

        path = _PARENT_TENANT_PATH.get(related.__name__)
        if path is not None:
            qs = qs.filter(**{path: tenant})
    # Site scope: a Site-A importer must not be able to link a row to a Site-B
    # object by naming it. When a user is supplied, resolve the FK only among
    # rows they may view (constraints AND ObjectPermission.sites), same as the
    # per-object API. Tenant-only when the related type isn't RBAC-registered.
    if user is not None and not getattr(user, "is_superuser", False):
        from auth_api import rbac
        from auth_api.object_types import is_registered, slug_for_model

        try:
            slug = slug_for_model(related)
        except Exception:  # noqa: BLE001
            slug = None
        if slug in ("user", "group") and not rbac.has_action(user, tenant, slug, "view"):
            # People and groups are not user administration here: a created_by
            # or assigned_group cell names someone in the tenant, the same
            # accounts the tenant's pickers offer (deactivated ones too, so an
            # old row still round-trips).
            from auth_api.people_api import tenant_groups, tenant_members

            members = (
                tenant_members(tenant, user, active_only=False)
                if slug == "user"
                else tenant_groups(tenant, user)
            )
            qs = qs.filter(pk__in=members.values("pk"))
        elif slug and is_registered(slug):
            qs = rbac.restrict_queryset(qs, user, tenant, slug, "view")
    return qs


def scope_fields(field) -> list:
    """Fields on ``field``'s related model that may narrow a reference to the
    row's scope - the containers (site, VRF, device, …), never descriptive
    catalogs such as status."""
    related = field.related_model
    out = []
    for g in related._meta.concrete_fields:
        if not g.is_relation or g.name == "tenant" or g.related_model is related:
            continue
        if g.related_model._meta.label_lower in _NON_SCOPE_MODELS:
            continue
        out.append(g)
    return out


def _candidates(field, value, tenant, user=None):
    """``(queryset, its first two rows)`` of the objects ``value`` names, by
    the first lookup that matches any; ``(None, [])`` when none does.
    Unordered: two are enough to tell one from many, and a model's
    natural-name order would sort every match first."""
    base = fk_base_queryset(field, tenant, user)
    for lookup in _FK_LOOKUPS:
        try:
            qs = base.filter(**{lookup: value})
            rows = list(qs.order_by()[:2])
            if rows:
                return qs, rows
        except (ValueError, TypeError, ValidationError, FieldError):
            continue
    return None, []


# More same-named objects than this are not ranked in Python; the reference
# must then match the row's scope exactly, or name the object by id.
_MAX_RANKED = 100


def _only_match(related, obj, value, tenant, scope) -> bool:
    """Whether the database's own constraints make ``obj`` the one row named
    ``value`` in ``scope``: an interface's name is unique on its device, so
    asking which one is meant would be a query per row of an export."""
    names = {f.name for f in related._meta.concrete_fields}
    if "name" not in names or "slug" in names or obj.name != value:
        return False  # another lookup may come first (_FK_LOOKUPS)
    try:
        uuid.UUID(value)
        return False  # read as an id
    except ValueError:
        pass
    if "tenant" in names:
        if str(obj.tenant_id) != str(getattr(tenant, "pk", tenant)):
            return False
    else:
        from .serializers import _PARENT_TENANT_PATH

        if _PARENT_TENANT_PATH.get(related.__name__, "").split("__")[0] not in scope:
            return False
    for name, val in scope.items():
        have = getattr(obj, related._meta.get_field(name).attname)
        if have is None or have != getattr(val, "pk", val):
            return False
    fixed = {"name", "tenant", *scope}
    return any(s and set(s) <= fixed for s in _unique_sets(related))


def _unique_sets(model) -> list[tuple[str, ...]]:
    """The model's unconditional unique field sets."""
    sets = [tuple(ut) for ut in model._meta.unique_together or ()]
    sets += [
        tuple(c.fields) for c in model._meta.constraints
        if isinstance(c, UniqueConstraint) and c.fields and c.condition is None
    ]
    return sets


def _resolve_fk(field, value, tenant, user=None, scope=None, memo=None, known=None):
    """The related object a cell names, or a ``ValidationError`` in plain
    words.

    A cell can name more than one object - ``eth0`` on every device, rack
    ``R1`` in every site. ``scope`` is ``{related_field_name: value}`` taken
    from the row itself (its device, site, VRF); the object that agrees with
    the row on the most of them wins, and a nullable one left empty counts as
    a near match, so a global VLAN still fits a site's prefix. A tie is an
    error, never a guess (#330).

    ``memo`` is a dict kept over many calls that write nothing (an export):
    what a name matches before the scope is then looked up once, not once per
    device that has an ``eth0``. ``known`` is the object the caller expects,
    returned without a query when no other could match.
    """
    related = field.related_model
    noun = related._meta.verbose_name
    memo_key = (field, str(value), str(getattr(tenant, "pk", tenant)))
    if memo is not None and memo_key in memo:
        qs, rows = memo[memo_key]
    else:
        # Within a batch of an import, what a name matches is asked once; a
        # row that writes one of those objects makes it be asked again.
        qs, rows = batch_memo.remember(
            ("name", *memo_key, getattr(user, "pk", None)), [related],
            lambda: _candidates(field, value, tenant, user))
        if memo is not None:
            memo[memo_key] = (qs, rows)
    if qs is None:
        raise ValidationError(f"{field.name}: no {noun} matching '{value}'.")
    scope = scope or {}
    if len(rows) == 1:
        return rows[0]
    if known is not None and scope and _only_match(related, known, value, tenant, scope):
        return known
    if scope:
        found = batch_memo.remember(
            ("in scope", *memo_key, getattr(user, "pk", None),
             tuple(sorted((k, str(getattr(v, "pk", v))) for k, v in scope.items()))),
            [related], lambda: _in_scope(qs, related, scope))
        if found is not None:
            return found
    raise ValidationError(
        f"{field.name}: '{value}' matches more than one {noun} here; "
        "use its id to say which."
    )


def _in_scope(qs, related, scope):
    """The one of ``qs`` that fits ``scope``, else ``None``."""
    exact = {}
    for name, val in scope.items():
        exact[name if val is not None else f"{name}__isnull"] = (
            val if val is not None else True
        )
    rows = list(qs.filter(**exact).order_by()[:2])
    if len(rows) == 1:
        return rows[0]
    return None if rows else _rank(qs, related, scope)


def _rank(qs, related, scope):
    """The single best match for ``scope`` among ``qs``, else ``None``."""
    attnames = {n: related._meta.get_field(n).attname for n in scope}
    cands = list(qs.only("pk", *attnames.values())[: _MAX_RANKED + 1])
    if len(cands) > _MAX_RANKED:
        return None
    nullable = {n: related._meta.get_field(n).null for n in scope}

    def score(obj):
        total = 0
        for name, val in scope.items():
            have = getattr(obj, attnames[name])
            want = getattr(val, "pk", val)
            if have == want:
                continue
            total += 1 if (have is None and nullable[name]) else 2
        return total

    scored = sorted(((score(c), c) for c in cands), key=lambda t: t[0])
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return None
    return related._default_manager.get(pk=scored[0][1].pk)


def check_status_offered(field, value, instance=None) -> None:
    """Refuse a ``status`` the catalog doesn't offer the row's kind of object,
    as the API's single and bulk edits do (#292). A row that already wears it
    keeps it, so an exported sheet imports back unchanged."""
    from .models import Status
    from .status_registry import status_label, status_offered

    if field.name != "status" or not isinstance(value, Status):
        return
    if status_offered(value, field.model):
        return
    if instance is not None and getattr(instance, "status_id", None) == value.id:
        return
    raise ValidationError(f"“{value.name}” isn't a status for {status_label(field.model)}.")


def parse_json_cell(field, value):
    """A JSON column's cell as a Python value. An empty cell is the field's
    default (``[]`` / ``{}``), never an empty string (#354)."""
    if isinstance(value, (dict, list)):
        return value
    if value is None or (isinstance(value, str) and value.strip() == ""):
        if field.null:
            return None
        return field.get_default() if field.has_default() else {}
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        # A list of plain words may be written as a comma-separated cell
        # ("0.0.0.0/0, ::/0"); the model's clean() checks each entry.
        if (field.model._meta.label_lower, field.name) in _CSV_LIST_FIELDS:
            return [v.strip() for v in str(value).split(",") if v.strip()]
        raise ValidationError(f"{field.name}: not valid JSON.") from None


#: JSON list columns whose cell may also be written as ``a, b, c``.
_CSV_LIST_FIELDS = {
    ("api.tunneltermination", "allowed_ips"),
    ("api.ipsecprofile", "additional_key_exchanges"),
}


def _coerce(field, value, tenant, user=None, scope=None):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
    if field.get_internal_type() == "JSONField":
        return parse_json_cell(field, value)
    if value == "" and (field.null or field.blank):
        return None if field.null else ""
    if field.is_relation:
        return _resolve_fk(field, value, tenant, user, scope=scope)
    if isinstance(value, str) and field.get_internal_type() == "BooleanField":
        value = _BOOLEANS.get(value.lower(), value)
    return field.to_python(value)


#: How people and spreadsheets write a yes or a no, any case.
_BOOLEANS = {"true": True, "yes": True, "1": True, "false": False, "no": False, "0": False}


def plain_db_error(exc: BaseException) -> str:
    """A database error as a sentence for the row's error column - never the
    driver's text, which names constraints and internal ids (#353)."""
    from .exception_handler import (
        _CHECK_VIOLATION,
        _FOREIGN_KEY_VIOLATION,
        _NOT_NULL_VIOLATION,
        _UNIQUE_VIOLATION,
        _column,
        _sqlstate,
    )

    code = _sqlstate(exc)
    col = _column(exc)
    where = f" ({col})" if col else ""
    if code == _UNIQUE_VIOLATION:
        return "This row conflicts with existing data (a duplicate value for a unique field)."
    if code == _NOT_NULL_VIOLATION:
        return f"A required field was left empty{where}."
    if code == _FOREIGN_KEY_VIOLATION:
        return f"A referenced object doesn't exist or can't be used{where}."
    if code == _CHECK_VIOLATION:
        return "A value isn't allowed by a database rule."
    return "The database refused this row."


def _build(model, tenant, row, fields, user=None):
    obj = model()
    if any(c.name == "tenant" for c in model._meta.concrete_fields):
        obj.tenant = tenant
    fk_set = {}
    for col, raw in row.items():
        key = (col or "").strip()
        if not key or key in _SKIP:
            continue
        field = fields.get(key)
        if field is None:
            continue  # unknown column - ignored
        val = _coerce(field, raw, tenant, user)
        if field.is_relation:
            check_status_offered(field, val)
            fk_set[field.name] = val
        else:
            setattr(obj, field.attname, val)
    for name, val in fk_set.items():
        setattr(obj, name, val)
    # A software version a file sets is the import's (#451).
    if getattr(obj, "software_version", "") and hasattr(obj, "software_version_source"):
        obj.software_version_source = "import"
    return obj


def _check_local(obj, tenant, user) -> None:
    """A new row names no entry local to another site (api.local_use)."""
    from . import local_use

    uses = local_use.uses_of(type(obj))
    if uses is None:
        return
    errors = local_use.check_row(
        type(obj), {f.name: getattr(obj, f.name) for f in obj._meta.concrete_fields},
        None, user, tenant)
    if errors:
        raise ValidationError(list(errors.values()))


def import_rows(model, tenant, rows, *, dry_run=False, user=None) -> dict:
    fields = {f.name: f for f in _importable_fields(model)}
    created, errors = 0, []
    for i, row in enumerate(rows):
        try:
            with transaction.atomic():
                obj = _build(model, tenant, row, fields, user)
                # The tenant is set, so uniqueness that includes it is checked
                # here rather than surfacing as a database error (#353).
                obj.full_clean()
                _check_local(obj, tenant, user)
                if not dry_run:
                    obj.save()
                created += 1
        except ValidationError as exc:
            msgs = exc.messages if hasattr(exc, "messages") else [str(exc)]
            errors.append({"row": i + 1, "error": "; ".join(msgs)})
        except DatabaseError as exc:
            errors.append({"row": i + 1, "error": plain_db_error(exc)})
        except Exception as exc:  # noqa: BLE001
            errors.append({"row": i + 1, "error": public_error(
                exc, "This row could not be read. The details are in the server log.",
                expected=ValueError)})
    return {"total": len(rows), "created": created, "errors": errors,
            "dry_run": dry_run}


def sniff_delimiter(head: str) -> str:
    """What separates the cells of a CSV file, by its header line."""
    try:
        return csv.Sniffer().sniff(head, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def parse_rows(content: str, fmt: str) -> list[dict]:
    """Parse uploaded text into a list of row dicts."""
    content = content or ""
    if fmt == "json":
        data = json.loads(content or "[]")
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            raise ValueError("JSON must be a list of objects.")
        return [d for d in data if isinstance(d, dict)]
    # CSV - Excel writes ";" in half of Europe, so take the delimiter from
    # the header line rather than assuming a comma.
    delimiter = sniff_delimiter(content.lstrip("\ufeff").split("\n", 1)[0])
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")), delimiter=delimiter)
    from .spreadsheet import csv_unescape

    # Our own exports mark text that looks like a formula; take that off again.
    return [{k: csv_unescape(v) for k, v in row.items()} for row in reader]
