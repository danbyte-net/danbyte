"""ServiceNow columns as device custom fields.

The operator ticks columns in the setup's Fields step; each one goes into an
existing custom field or a new one. Fields are made and changed only through
the customization app's own serializer and validation. Nothing is removed or
narrowed: a choice list only grows, and a field only gains devices.

A value is ServiceNow's shown text for text, choice and reference columns -
for a choice that is its label - and the stored value for the others.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from dataclasses import field as dc_field

from rest_framework import serializers

from customization.cf_validation import coerce_value
from customization.models import CustomField

from .servicenow_fields import CF_PREFIX as PREFIX
from .servicenow_fields import FIELDS, cf_text, clean

MODEL = "device"
#: Types a new field can have, in the order the step offers them.
TYPES = ("text", "integer", "decimal", "boolean", "date", "url", "select")
#: Types an existing field may have to take a column.
TARGET_TYPES = (*TYPES, "textarea")
MAX_COLUMNS = 50
MAX_CHOICES = 200
#: Values remembered per column that are no choice yet.
MAX_NEW_CHOICES = 50
_TEXT_LIMIT = 2000

#: Read into device fields already, or what names the record.
TAKEN = frozenset({c for _label, c in FIELDS.values()} | {"sys_id", "sys_class_name"})

#: ServiceNow's internal type → Danbyte's. Anything else is text.
_SN_TYPES = {
    "integer": "integer", "longint": "integer",
    "decimal": "decimal", "float": "decimal", "currency": "decimal", "currency2": "decimal",
    "price": "decimal", "percent_complete": "decimal",
    "boolean": "boolean",
    "glide_date": "date", "glide_date_time": "date", "due_date": "date", "date": "date",
    "url": "url",
    "choice": "select",
}
_INTEGER = re.compile(r"-?\d{1,15}")
_DECIMAL = re.compile(r"-?\d{1,15}(?:[.,]\d+)?")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[ T].*)?")
_WEB = re.compile(r"https?://\S+", re.IGNORECASE)


# ─── Suggestions for the Fields step ─────────────────────────────────────────


def guess_type(column: dict) -> str:
    """The Danbyte type a column most likely is. Without ServiceNow's
    definition it is read off the sample values."""
    kind = column.get("type") or ""
    if column.get("choices") and kind in ("choice", "string", "integer", ""):
        return "select"
    if kind:
        return _SN_TYPES.get(kind, "text")
    samples = [s.strip() for s in column.get("samples") or [] if s.strip()]
    if not samples:
        return "text"
    for kind, test in (
        ("boolean", lambda s: s.lower() in ("true", "false")),
        ("integer", _INTEGER.fullmatch),
        ("decimal", _DECIMAL.fullmatch),
        ("date", _DATE.fullmatch),
        ("url", _WEB.fullmatch),
    ):
        if all(test(s) for s in samples):
            return kind
    return "text"


def proposed_key(name: str) -> str:
    base = name[2:] if name.startswith("u_") else name
    return re.sub(r"[^a-z0-9_]+", "_", base.lower()).strip("_")[:64] or "servicenow"


def _free_key(key: str, taken: set[str]) -> str:
    n = 2
    out = key
    while out in taken:
        tail = f"_{n}"
        out = f"{key[:64 - len(tail)]}{tail}"
        n += 1
    return out


def field_row(cf: CustomField) -> dict:
    return {"id": str(cf.pk), "key": cf.key, "label": cf.label, "type": cf.type,
            "choices": list(cf.choices or []), "device": MODEL in (cf.applies_to or [])}


def suggestions(reads: list[dict], fields: list[CustomField], maps: dict) -> list[dict]:
    """The columns of the chosen tables, merged by name, each with a guessed
    type, a proposed key and the custom field it most likely goes into.

    ``reads`` are :func:`servicenow_client.list_columns` answers; ``fields``
    the custom fields the reader may see; ``maps`` the stored
    ``ServiceNowColumnMap`` rows by column."""
    merged: dict[str, dict] = {}
    for read in reads:
        for col in read["columns"]:
            name = col["name"]
            if name in TAKEN or col["type"].startswith("password"):
                continue
            seen = merged.get(name)
            if seen is None:
                merged[name] = {**col, "tables": [read["table"]]}
                continue
            seen["tables"].append(read["table"])
            if not seen["type"] and col["type"]:
                seen.update(label=col["label"], type=col["type"], reference=col["reference"])
            if not seen["choices"]:
                seen["choices"] = col["choices"]
            seen["samples"] = list(dict.fromkeys(seen["samples"] + col["samples"]))[:3]

    by_key = {cf.key: cf for cf in fields}
    by_label = {}
    for cf in fields:
        by_label.setdefault(cf.label.casefold(), cf)
    taken = set(by_key)
    out = []
    for name, col in merged.items():
        guess = guess_type(col)
        key = proposed_key(name)
        stored = maps.get(name)
        match = stored.custom_field if stored is not None else None
        if match is None:
            for cf in (by_key.get(key), by_label.get(col["label"].casefold())):
                if cf is not None and cf.type in TARGET_TYPES:
                    match = cf
                    break
        if match is None:
            key = _free_key(key, taken)
        choices = [c["label"] or c["value"] for c in col["choices"]]
        if not choices and guess == "select":
            choices = list(col["samples"])
        if stored is not None:
            choices += [c for c in stored.new_choices if c not in choices]
        out.append({
            "name": name, "label": col["label"], "type": col["type"],
            "reference": col["reference"], "tables": col["tables"],
            "samples": col["samples"], "choices": choices[:MAX_CHOICES],
            "guess": guess, "key": key,
            "match": str(match.pk) if match is not None else None,
        })
    # The instance's own columns first: those are why anyone opens this step.
    out.sort(key=lambda c: (not c["name"].startswith(("u_", "x_")), c["label"].casefold()))
    return out


# ─── One ticked column ───────────────────────────────────────────────────────


@dataclass
class ColumnSpec:
    """A column as a run uses it. ``field`` is the custom field - unsaved
    while the setup is a draft that creates it, and with the choices and
    devices the setup would add."""

    column: str
    label: str
    rule: str
    field: CustomField
    creating: bool = False
    #: Choices saving would add to an existing field.
    new_choices: list[str] = dc_field(default_factory=list)
    #: Saving would make an existing field apply to devices.
    adds_device: bool = False

    @property
    def key(self) -> str:
        return f"{PREFIX}{self.field.key}"


def stored_specs(conn) -> list[ColumnSpec]:
    return [
        ColumnSpec(m.column, m.label, m.rule, m.custom_field)
        for m in conn.column_maps.select_related("custom_field")
    ]


def draft_spec(tenant, data: dict) -> ColumnSpec:
    """A spec from the setup's validated ``columns`` entry."""
    proposed = [clean(c, 255) for c in data.get("choices") or []]
    proposed = [c for c in dict.fromkeys(proposed) if c]
    made = data.get("create")
    if made:
        cf = CustomField(
            tenant=tenant, key=made["key"], label=made["label"], type=made["type"],
            choices=proposed if made["type"] == "select" else [], applies_to=[MODEL])
        return ColumnSpec(data["column"], data.get("label") or "", data["rule"], cf,
                          creating=True)
    cf = data["custom_field"]
    spec = ColumnSpec(data["column"], data.get("label") or "", data["rule"], cf)
    if cf.type == "select":
        spec.new_choices = [c for c in proposed if c not in (cf.choices or [])]
    spec.adds_device = MODEL not in (cf.applies_to or [])
    if spec.new_choices or spec.adds_device:
        # A copy: the preview reads it as saving would leave it.
        cf = CustomField(**{f.attname: getattr(cf, f.attname) for f in cf._meta.concrete_fields})
        cf.choices = [*(cf.choices or []), *spec.new_choices]
        cf.applies_to = [*(cf.applies_to or []), MODEL] if spec.adds_device else cf.applies_to
        spec.field = cf
    return spec


def plan_rows(specs: list[ColumnSpec]) -> list[dict]:
    """What saving does to custom fields, for the preview."""
    return [
        {"column": s.column, "key": s.field.key, "label": s.field.label, "type": s.field.type,
         "action": "create" if s.creating else (
             "extend" if s.new_choices or s.adds_device else "use"),
         "choices": list(s.field.choices or []) if s.creating else s.new_choices,
         "adds_device": s.adds_device}
        for s in specs
    ]


# ─── Values ──────────────────────────────────────────────────────────────────


def convert(cf: CustomField, value: str, shown: str, tenant) -> tuple[str, str, str]:
    """``(text, note, new choice)`` of one ServiceNow value for ``cf``.

    ``text`` is "" when there is nothing to bring over: the column is blank,
    or ``note`` says why the value does not fit. ``new choice`` is a choice
    value the field lacks."""
    kind = cf.type
    if kind in ("select", "text", "textarea"):
        limit = 255 if kind == "select" else _TEXT_LIMIT
        raw = clean(shown or value, limit, lines=kind == "textarea")
    elif kind == "date":
        raw = (value or "").strip()[:10]
    else:
        raw = (value or "").strip()
    if not raw:
        return "", "", ""
    if kind == "url":
        if not _WEB.fullmatch(raw) or len(raw) > _TEXT_LIMIT:
            return "", "not a web address", ""
        raw = clean(raw, _TEXT_LIMIT)
    if kind == "select" and raw not in (cf.choices or []):
        return "", f"{raw} is no choice yet", raw
    ok, coerced, message = coerce_value(cf, raw, tenant)
    if not ok:
        return "", message.rstrip(".").lower(), ""
    return cf_text(coerced), "", ""


# ─── Saving ──────────────────────────────────────────────────────────────────


def _first_error(detail) -> str:
    while isinstance(detail, (dict, list)) and detail:
        detail = next(iter(detail.values())) if isinstance(detail, dict) else detail[0]
    return str(detail or "Danbyte refused this field.")


def save_fields(conn, specs: list[ColumnSpec], request) -> None:
    """Create and extend the custom fields, then store which column goes
    where. Runs inside the setup's transaction; a refusal undoes all of it."""
    from api.serializers import CustomFieldSerializer

    tenant = conn.tenant
    context = {"request": request}
    for spec in specs:
        if spec.creating:
            cf = spec.field
            if CustomField.objects.filter(tenant=tenant, key=cf.key).exists():
                raise serializers.ValidationError(
                    {"columns": f"{cf.label}: a custom field with the key {cf.key} exists."})
            ser = CustomFieldSerializer(data={
                "key": cf.key, "label": cf.label, "type": cf.type, "choices": cf.choices,
                "applies_to": [MODEL], "description": f"ServiceNow column {spec.column}",
            }, context=context)
        elif spec.new_choices or spec.adds_device:
            current = CustomField.objects.select_for_update().get(pk=spec.field.pk)
            changes = {}
            if spec.new_choices and current.type == "select":
                changes["choices"] = [*(current.choices or []), *(
                    c for c in spec.new_choices if c not in (current.choices or []))]
            if MODEL not in (current.applies_to or []):
                changes["applies_to"] = [*(current.applies_to or []), MODEL]
            if not changes:
                continue
            ser = CustomFieldSerializer(current, data=changes, partial=True, context=context)
        else:
            continue
        if not ser.is_valid():
            raise serializers.ValidationError(
                {"columns": f"{spec.field.label}: {_first_error(ser.errors)}"})
        spec.field = ser.save(**({"tenant": tenant} if spec.creating else {}))

    from .models import ServiceNowColumnMap

    old = {m.column: m for m in conn.column_maps.all()}
    wanted = {s.column for s in specs}
    for m in old.values():
        if m.column not in wanted:
            m.delete()
    for spec in specs:
        m = old.get(spec.column) or ServiceNowColumnMap(
            connection=conn, tenant_id=conn.tenant_id, column=spec.column)
        choices = spec.field.choices or []
        left = [c for c in (m.new_choices or []) if c not in choices]
        now = (spec.label, spec.field.pk, spec.rule, left)
        if m._state.adding or (m.label, m.custom_field_id, m.rule, m.new_choices) != now:
            m.label, m.custom_field_id, m.rule, m.new_choices = now
            m.save()


def remember_new_choices(conn, found: dict[str, set]) -> None:
    """Keep the values a run met that are no choice of their field yet. A
    queryset update: a run is not an edit."""
    from .models import ServiceNowColumnMap

    if not found:
        return
    for m in ServiceNowColumnMap.objects.filter(
        connection=conn, column__in=list(found)
    ).select_related("custom_field"):
        choices = set(m.custom_field.choices or [])
        merged = [c for c in dict.fromkeys([*m.new_choices, *sorted(found[m.column])])
                  if c not in choices][:MAX_NEW_CHOICES]
        if merged != m.new_choices:
            ServiceNowColumnMap.objects.filter(pk=m.pk).update(new_choices=merged)
