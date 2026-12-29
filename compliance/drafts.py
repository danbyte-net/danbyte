"""Drafts of a compliance rule or a tag rule, for whoever writes one in words (#616).

An assistant knows names, a rule holds ids. :func:`read` takes a rule with names, finds
each among what its writer may view, checks it with the same serializer that saves it and
tries it on the hosts. Nothing is saved. A tag it should set that is not there yet is left
out and named in ``new_tags``: a person makes it, and the form puts it where it belongs. The form and the chat both use it, through
``POST …/draft/`` on the rules and the tag rules.

:func:`guide` is the other half: the fields, operators and values there are, for the
writer's own rights. :func:`with_names` turns a rule back into names.
"""
from __future__ import annotations

import copy
import re
import uuid

from rest_framework import serializers

from auth_api import rbac
from core.config_secrets import mask_text
from core.expressions import LIST_CMPS, MAX_DEPTH, leaves

#: What the serializers say of a rule that asks nothing.
NO_CONDITION = "Add a condition."
#: Rows offered when a name fits several, or none.
OFFERED = 6
#: Names of a kind in the guide: what a rule names most, as long as there are few. The
#: tags are the ones it can't do without.
LISTED = {"tag": 150, "status": 40, "devicerole": 60, "platform": 60, "site": 60}
#: Refs whose rows are told apart by where they are.
_SITED = ("vlan", "location", "rack", "cluster", "vlangroup", "device")

#: What somebody pastes from a device.
CONFIG_TEXTS = ("config_has", "config_has_not", "config_block", "config_block_if")

COMPLIANCE, TAG = "compliancerule", "tagrule"
KINDS = (COMPLIANCE, TAG)
#: What a draft may say. The rest of a rule is for a person.
KEYS = {
    COMPLIANCE: (
        "name", "description", "remediation", "severity", "object_types", "scope", "condition",
        "check_type", "eol_fail_on", "coverage_fail_on", "fail_on_unknown", "include_software",
        "vuln_fail_on", "cvss_min", "vuln_version_only", "min_count", "uplink_roles",
        "count_members", "config_has", "config_has_not", "config_block", "config_block_if",
        "config_regex", "blocks", "enabled", "fail_tag_ids", "pass_tag_ids"),
    TAG: ("name", "description", "object_types", "condition", "steps", "keep", "take_over",
          "not_allowed_severity", "enabled"),
}


def keys_of(kind: str) -> tuple[str, ...]:
    """:data:`KEYS`, without those of a check nobody can choose yet."""
    from . import models

    if "config" in models.NOT_OFFERED:
        return tuple(k for k in KEYS[kind] if k not in models.CONFIG_FIELDS)
    return KEYS[kind]


# ─── names ───────────────────────────────────────────────────────────────────


class Names:
    """Names to ids and back, for one person: only rows they may view."""

    def __init__(self, tenant, user):
        self.tenant, self.user = tenant, user
        self.problems: list[dict] = []

    def rows(self, ref: str):
        from django.db.models import Q

        from .fields import REF_MODELS, ref_model

        model = ref_model(ref)
        mine = Q(tenant=self.tenant)
        if REF_MODELS[ref].shared_null_tenant:
            mine |= Q(tenant__isnull=True)
        return rbac.restrict_queryset(
            model.objects.filter(mine), self.user, self.tenant, model._meta.model_name, "view")

    @staticmethod
    def label(ref: str, row) -> str:
        text = f"VLAN {row.vlan_id} {row.name}".strip() if ref == "vlan" else row.name
        site = getattr(row, "site", None) if ref in _SITED else None
        return f"{text} at {site.name}" if site else text

    def labels(self, ref: str, rows) -> dict:
        """``{id: label}``, told apart where two rows have one name: "Server (server-2)"."""
        from django.db.models import Count

        rows = list(rows)
        twice = set()
        if ref not in _SITED:
            twice = set(self.rows(ref).filter(name__in={r.name for r in rows}).order_by()
                        .values("name").annotate(n=Count("pk")).filter(n__gt=1)
                        .values_list("name", flat=True))
        return {r.pk: self.label(ref, r) + (
            f" ({_mark(r)})" if r.name in twice and _mark(r) else "") for r in rows}

    def _named(self, ref: str, text: str) -> list:
        from django.db.models import Q

        model_fields = {f.name for f in self.rows(ref).model._meta.concrete_fields}
        qs = self.rows(ref).order_by("name", "pk")
        if ref in _SITED:
            qs = qs.select_related("site")
        q = Q(name__iexact=text)
        for column in {"slug", "model"} & model_fields:
            q |= Q(**{f"{column}__iexact": text})
        number = text.lower().removeprefix("vlan").strip()
        if ref == "vlan" and number.isdigit() and int(number) < 5000:
            q |= Q(vlan_id=int(number))
        found = list(qs.filter(q)[:OFFERED + 1])
        if not found and text.endswith(")") and " (" in text:
            # As labels() tells them apart.
            name, _open, mark = text[:-1].rpartition(" (")
            found = [r for r in qs.filter(name__iexact=name)[:OFFERED + 1]
                     if _mark(r).lower() == mark.lower()]
        if not found and " at " in text and ref in _SITED:
            # As this offers them: "VLAN 10 Users at Aarhus".
            _name, _at, site = text.rpartition(" at ")
            found = [r for r in qs.filter(site__name__iexact=site.strip())[:2000]
                     if self.label(ref, r).lower() == text.lower()
                     or (ref == "vlan" and f"vlan {r.vlan_id} at {site}".lower() == text.lower())]
        return found

    def id_of(self, ref: str, value, path: str) -> str:
        """The id of the row called ``value``. An id stays. Otherwise notes a problem
        that names what there is."""
        from .engine import valid_pk
        from .fields import REF_MODELS

        text = str(value).strip()
        noun = REF_MODELS[ref].noun
        rows = self.rows(ref)
        if valid_pk(rows.model, text) and rows.filter(pk=text).exists():
            return text
        found = self._named(ref, text) if text else []
        if len(found) == 1:
            return str(found[0].pk)
        if found:
            detail = f"{len(found) if len(found) <= OFFERED else 'Several'} {noun}s are " \
                     f"called {text}. Which one?"
        else:
            detail = f"There is no {noun} called {text} that you can see."
            words = [w for w in text.split() if len(w) > 2] or [text]
            found = list(rows.filter(name__icontains=words[0]).order_by("name")[:OFFERED])
        self.problems.append({
            "path": path, "detail": detail, "ref": ref, "several": "Which one?" in detail,
            "options": sorted(({"id": str(pk), "label": label} for pk, label in self.labels(
                ref, found[:OFFERED]).items()), key=lambda o: o["label"])})
        return text

    def of_ids(self, wanted: set[tuple[str, str]]) -> dict:
        """``{(ref, id): name}`` of those the person may view."""
        from .engine import valid_pk

        by_ref: dict = {}
        for ref, pk in wanted:
            if valid_pk(self.rows(ref).model, pk):
                by_ref.setdefault(ref, set()).add(pk)
        out = {}
        for ref, ids in by_ref.items():
            qs = self.rows(ref).filter(pk__in=ids)
            for pk, label in self.labels(
                    ref, qs.select_related("site") if ref in _SITED else qs).items():
                out[ref, str(pk)] = label
        return out


def _mark(row) -> str:
    """What tells a row from another one of its name."""
    if row._meta.model_name == "tag" and row.tenant_id is None:
        return "global"
    return getattr(row, "slug", "") or ""


def _tag_lists(kind: str, body: dict):
    """``(field, step or None, list)`` of the tags a rule sets."""
    if kind == COMPLIANCE:
        lists = [(k, None, body.get(k)) for k in ("fail_tag_ids", "pass_tag_ids")]
    else:
        lists = [("tag_ids", n, s.get("tag_ids"))
                 for n, s in enumerate(body.get("steps") or ()) if isinstance(s, dict)]
    return [row for row in lists if isinstance(row[2], list)]


def _nearly(one: str, other: str) -> bool:
    """``Old OS``, ``old-os`` and ``Old_OSs`` are one name to a person."""
    a, b = sorted((re.sub(r"[\W_]+", "", n.casefold()) for n in (one, other)), key=len)
    return a != "" and (a == b or (len(a) > 2 and a + "s" == b))


def _find_tags(kind: str, body: dict, names: Names) -> tuple[list, list]:
    """``(new, used)``. ``new`` are the tags to set that are not there, taken out of
    ``body``: ``{name, field, step}``. ``used``: ``{asked, tag}`` of a name written in
    another way than the tag that is there."""
    from .engine import valid_pk

    new, used = [], []
    rows = names.rows("tag")
    longest = rows.model._meta.get_field("name").max_length
    every = None
    for field, step, values in _tag_lists(kind, body):
        keep = []
        for value in values:
            text = " ".join(str(value).split())
            if not text or not isinstance(value, str) or len(text) > longest \
                    or valid_pk(rows.model, text) or (found := names._named("tag", text)):
                keep.append(value)
                if isinstance(value, str) and text and not valid_pk(rows.model, text) \
                        and len(text) <= longest and len(found) == 1 and found[0].name != text:
                    used.append({"asked": text, "tag": found[0].name})
                continue
            if every is None:
                every = list(rows.order_by("name", "pk").values_list("pk", "name"))
            near = [(pk, name) for pk, name in every if _nearly(name, text)]
            if len(near) == 1:
                keep.append(str(near[0][0]))
                used.append({"asked": text, "tag": near[0][1]})
            elif near:   # several of nearly that name
                names.problems.append({
                    "path": field, "ref": "tag", "several": True,
                    "detail": f"Several tags are nearly called {text}. Which one?",
                    "options": [{"id": str(pk), "label": n} for pk, n in near[:OFFERED]]})
            elif not any(t["name"].casefold() == text.casefold() and (
                    t["field"], t["step"]) == (field, step) for t in new):
                new.append({"name": text, "field": field, "step": step})
        values[:] = keep
    return new, used


def _slots(kind: str, body: dict, field_for):
    """``(ref, holder, key, path)`` of each value in ``body`` that names a row:
    ``holder[key]`` is it."""
    for tree in ("scope", "condition"):
        for path, node in leaves(body.get(tree)):
            at = f"{tree}.{path}" if path else tree
            field = field_for(node.get("field"))
            if field is None:
                continue
            if node.get("kind") == "has":
                match = node.get("match")
                sides = [(match, "match")]
                if isinstance(match, dict) and isinstance(match.get("must"), dict):
                    sides.append((match["must"], "match.must"))
                for side, where in sides:
                    for part in _ref_parts(field.key):
                        values = side.get(part.key) if isinstance(side, dict) else None
                        if isinstance(values, list):
                            for i in range(len(values)):
                                yield part.ref, values, i, f"{at}.{where}.{part.key}"
            elif field.ref and node.get("cmp") in LIST_CMPS and isinstance(
                    node.get("values"), list):
                for i in range(len(node["values"])):
                    yield field.ref, node["values"], i, f"{at}.values.{i}"
    if kind == COMPLIANCE:
        lists = [("devicerole", body, "uplink_roles"), ("tag", body, "fail_tag_ids"),
                 ("tag", body, "pass_tag_ids")]
    else:
        lists = [("tag", s, "tag_ids") for s in body.get("steps") or () if isinstance(s, dict)]
    for ref, holder, key in lists:
        if isinstance(holder.get(key), list):
            for i in range(len(holder[key])):
                yield ref, holder[key], i, key


def _ref_parts(key: str) -> list:
    from .subjects import SUBJECTS

    return [p for p in SUBJECTS[key].parts if p.ref] if key in SUBJECTS else []


def _misshapen(body: dict) -> list[dict]:
    """What stands where something of another shape belongs. Everything after this reads
    the body as if its lists were lists and its names text."""
    out = []

    def say(path, detail):
        out.append({"path": path, "detail": detail})

    def walk(node, path, depth=1):
        if not isinstance(node, dict):
            say(path, "Not a condition.")
            return
        for key in ("kind", "field", "cmp", "op"):
            if node.get(key) is not None and not isinstance(node[key], str):
                say(f"{path}.{key}", "Must be text.")
        if node.get("kind") != "group":
            return
        if not isinstance(node.get("terms"), list):
            say(f"{path}.terms", "Must be a list of conditions.")
        elif depth >= MAX_DEPTH:
            say(path, f"Groups nest at most {MAX_DEPTH - 1} deep.")
        else:
            for i, term in enumerate(node["terms"]):
                walk(term, f"{path}.terms.{i}", depth + 1)

    types = body.get("object_types")
    if types is not None and not (
            isinstance(types, list) and all(isinstance(t, str) for t in types)):
        say("object_types", "Must be a list of object types.")
    steps = body.get("steps")
    if steps is not None and not (
            isinstance(steps, list) and all(isinstance(s, dict) for s in steps)):
        say("steps", "Must be a list of steps.")
    for tree in ("scope", "condition"):
        if body.get(tree):
            walk(body[tree], tree)
    return out


def _as_typed(body: dict) -> dict:
    """What a model gets wrong without meaning anything by it: a number or a yes where
    the API wants text, one value where it wants a list."""
    from .subjects import SUBJECTS

    def text(v):
        return ("true" if v else "false") if isinstance(v, bool) \
            else str(v) if isinstance(v, int | float) else v

    for tree in ("scope", "condition"):
        for _path, node in leaves(body.get(tree)):
            if node.get("kind") == "cmp":
                if node.get("cmp") in LIST_CMPS:
                    values = node.get("values", node.pop("value", None))
                    node["values"] = [text(v) for v in (
                        values if isinstance(values, list) else [values])]
                elif "value" in node:
                    node["value"] = text(node["value"])
            elif node.get("kind") == "has" and isinstance(node.get("match"), dict):
                many = {p.key for p in getattr(SUBJECTS.get(node.get("field")), "parts", ())
                        if p.ref}
                for side in (node["match"], node["match"].get("must")):
                    for key in many & set(side if isinstance(side, dict) else ()):
                        if not isinstance(side[key], list):
                            side[key] = [side[key]]
    return body


def _field_for(tenant, body: dict):
    from .fields import Registry
    from .models import OBJECT_TYPES

    types = [t for t in body.get("object_types") or () if t in OBJECT_TYPES]
    return Registry(tenant).field_for(types or list(OBJECT_TYPES))


def with_names(kind: str, body: dict, tenant, user, may_name=lambda _ref: True) -> dict:
    """``body`` with the name of each row it holds the id of. One its reader may not
    view stays an id, and so does one of a kind that ``may_name`` leaves out."""
    body = copy.deepcopy({k: v for k, v in body.items() if k in keys_of(kind)})
    slots = list(_slots(kind, body, _field_for(tenant, body)))
    names = Names(tenant, user).of_ids(
        {(ref, str(h[k])) for ref, h, k, _p in slots if may_name(ref)})
    for ref, holder, key, _path in slots:
        holder[key] = names.get((ref, str(holder[key])), holder[key])
    # Also of a form somebody is still writing in: this is read by a model.
    return masked(body)


def masked(body: dict) -> dict:
    """``body`` without the passwords and keys in its lines of a configuration."""
    return body | {k: mask_text(v) for k, v in body.items()
                   if k in CONFIG_TEXTS and isinstance(v, str)}


# ─── one draft ───────────────────────────────────────────────────────────────


def _errors(detail, path="") -> list[dict]:
    """A serializer's errors as ``[{path, detail}]``."""
    if isinstance(detail, dict):
        if "detail" in detail and "path" in detail:
            at = ".".join(filter(None, [path, str(detail["path"])]))
            return [{"path": at, "detail": str(detail["detail"])}]
        return [e for k, v in detail.items()
                for e in _errors(v, ".".join(filter(None, [path, str(k)])))]
    if isinstance(detail, list):
        return [e for v in detail for e in _errors(v, path)]
    return [{"path": path, "detail": str(detail)}]


def read(viewset, kind: str, data: dict, preview) -> dict:
    """``{ok, body, refs, problems, preview, new_tags, may_add_tags, used_tags, open}`` of
    a draft: its body with ids, ready for the form or to be saved. ``preview(serializer)``
    tries it. ``open`` is what a rule still needs: the rest of the body is right, and fit
    for the form."""
    request, tenant = viewset.request, viewset._tenant_or_403()
    raw = data.get("rule")
    old = None
    if data.get("id"):
        old = viewset.get_queryset().filter(pk=_uuid(data["id"])).first()
        if old is None:
            raise serializers.ValidationError({"id": ["There is no such rule."]})
    if not may_write(request.user, tenant, kind, bool(old)):
        raise serializers.ValidationError(
            {"detail": f"You can't {'change' if old else 'add'} these rules."})
    if not isinstance(raw, dict):
        raise serializers.ValidationError({"rule": ["The rule as an object."]})
    unknown = sorted(set(raw) - set(keys_of(kind)))
    body = copy.deepcopy({k: v for k, v in raw.items() if k in keys_of(kind)})
    if wrong := _misshapen(body):
        return {"ok": False, "body": body, "refs": {}, "problems": wrong, "preview": None}
    body = _as_typed(body)
    names = Names(tenant, request.user)
    names.problems += [{"path": k, "detail": "A rule has no such value."} for k in unknown]
    new, used = _find_tags(kind, body, names)
    for ref, holder, key, path in list(_slots(kind, body, _field_for(tenant, body))):
        holder[key] = names.id_of(ref, holder[key], path)
    out = {"ok": False, "body": body, "refs": {}, "problems": names.problems, "preview": None,
           "new_tags": new, "used_tags": used, "open": [],
           "may_add_tags": bool(new) and may_add_tags(request.user, tenant)}
    if names.problems:
        return out
    data = {**body, "name": body.get("name") or "Draft"}
    if kind == TAG:
        if not any(values for _f, _s, values in _tag_lists(kind, body)) and not new:
            out["open"].append("Which tag it sets")
        data["steps"] = body.get("steps") or [{"tag_ids": []}]
    if not body.get("condition") and body.get("check_type") in (None, "", "expression"):
        data["condition"] = {"kind": "group", "op": "and", "terms": []}
    ser = viewset.get_serializer(old, data=data, partial=False, context={
        **viewset.get_serializer_context(), "tags_to_come": bool(new or out["open"])})
    if not ser.is_valid():
        out["problems"] = _errors(ser.errors)
        if out["problems"] == [{"path": "condition", "detail": NO_CONDITION}]:
            out["open"].append("What it looks for")
            out |= {"problems": [], "refs": _refs(kind, body, tenant, request.user)}
        else:
            out["open"] = []
        return out
    v = ser.validated_data
    for key in ("scope", "condition"):
        if key in body and key in v:
            body[key] = v[key]   # as it is understood: "10 Gbps" is 10G
    out["refs"] = _refs(kind, body, tenant, request.user)
    if not out["open"]:
        out |= {"ok": True, "preview": preview(ser, old)}
    return out


def _refs(kind: str, body: dict, tenant, user) -> dict:
    """How the form draws what ``body`` names."""
    from .api import ref_rows

    by_ref: dict = {}
    for ref, holder, key, _path in _slots(kind, body, _field_for(tenant, body)):
        by_ref.setdefault(ref, set()).add(str(holder[key]))
    out: dict = {}
    for ref, ids in by_ref.items():
        out |= ref_rows(ref, ids, tenant, user)
    return out


def may_write(user, tenant, kind: str, exists: bool) -> bool:
    """Whether somebody may save a rule: a new one, or one that ``exists``. The rights
    on a tag rule are those on tags."""
    if kind == TAG:
        return rbac.has_action(user, tenant, "tag", "change")
    return rbac.has_action(user, tenant, kind, "change" if exists else "add")


def may_add_tags(user, tenant) -> bool:
    """Whether somebody can make a tag for a rule to set."""
    return all(rbac.has_action(user, tenant, "tag", verb) for verb in ("add", "change"))


def may_view(user, tenant, kind: str) -> bool:
    return rbac.has_action(user, tenant, "tag" if kind == TAG else kind, "view")


def _uuid(value):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


# ─── what there is to ask ────────────────────────────────────────────────────

_HOW = {
    "cmp": '{"kind":"cmp","field":F,"cmp":"=","value":"text"} for = != ~ (contains) !~ > < '
           '>= <= matches not_matches',
    "list": '{"kind":"cmp","field":F,"cmp":"in","values":["name"]} for in and not_in',
    "empty": '{"kind":"empty","field":F,"negated":false}, negated true: has a value',
    "has": '{"kind":"has","field":F,"negated":false,"match":{part:value}}, negated true: has '
           'none. All parts are about the same one. antivirus with an empty match: any of them',
    "group": '{"kind":"group","op":"and","terms":[…]} with "and" or "or", at most three deep',
}
_INTERFACE = (
    'Interface: also "at_least": 2 for how many, or "must": {parts} for "every interface that '
    'is … must be …". Example, every interface Gi1/0/* must have its link up: '
    '{"names":["Gi1/0/*"],"must":{"link":"up"}}. "vlans" are numbers and mean untagged and '
    'tagged both. A link that SNMP did not read lately, or an address nobody checks, is '
    "neither up nor down: those hosts are not checked.")
_PART = {
    "names": "list of names, * for any text", "text": "text", "bool": "true or false",
    "days": "a number of days", "ports": "list of ports", "vlans": "list of VLAN numbers",
    "networks": "list of addresses or prefixes", "speeds": 'list such as "10G"',
    "version": '{"cmp": …, "value": "8.0"}, and "to" with between',
}


def _records(tenant, user, refs, may_name) -> dict:
    """``{noun: names}`` of the small catalogs a rule names most, as far as the person may
    view them and the assistant may name them."""
    from .fields import REF_MODELS

    names, out = Names(tenant, user), {}
    for ref, limit in LISTED.items():
        if ref not in refs or not may_name(ref):
            continue
        rows = names.rows(ref).order_by("name", "pk")
        listed = list(dict.fromkeys(names.labels(ref, rows[:limit + 1]).values()))
        if len(listed) > limit:
            listed = listed[:limit] + [f"… and more, {rows.count()} in all"]
        out[REF_MODELS[ref].noun] = listed
    return out


def guide(kind: str, tenant, user, types=(), may_name=lambda _ref: False) -> dict:
    """What a rule of ``kind`` takes, for one person: shapes and choices, and the names of
    ``records`` that ``may_name`` lets through."""
    from .fields import Registry, payload
    from .models import OBJECT_TYPES
    from .subjects import offered

    allowed = ("device", "virtualmachine") if kind == TAG else tuple(OBJECT_TYPES)
    types = [t for t in types or () if t in allowed] or \
        (list(allowed) if kind == TAG else ["device"])

    def seen(slug):
        return rbac.has_action(user, tenant, slug, "view")

    fields, shown = [], []
    for f in payload(Registry(tenant), types):
        if f["kind"] == "has" and not offered(f["key"], seen, f["types"]):
            continue
        shown.append(f)
        row = {"field": f["key"], "label": f["label"], "ops": f["ops"]}
        if set(f["types"]) != set(types):
            row["only_for"] = f["types"]
        if f["ref"]:
            row["values"] = f"names of a {f['ref']['noun']}"
        elif f["choices"]:
            row["values"] = [c["value"] for c in f["choices"]]
        elif f["kind"] in ("bool", "number", "date"):
            row["values"] = f["kind"]
        if f["help"]:
            row["means"] = f["help"]
        if f["kind"] == "has":
            row["parts"] = {p["key"]: _part(p) for p in f["parts"]}
        fields.append(row)
    out = {
        "object_types": list(allowed), "types": types, "conditions": _HOW,
        "interface": _INTERFACE, "fields": fields,
        "names": "Give the names of records, never ids you did not get here.",
        "records": _records(tenant, user, {"tag"} | {
            f["ref"]["model"] for f in shown if f["ref"]}, may_name),
    }
    if kind == COMPLIANCE:
        out["rule"] = {
            "object_types": "list", "name": "short", "description": "", "severity": [
                "critical", "warning", "info"],
            "check_type": "expression for a rule on conditions. Others: eol_status, coverage, "
                          "software_target, vulnerabilities, uplinks, power_feeds, single_point"
                          + ("" if "config_has" not in keys_of(kind) else ", config"),
            "scope": "conditions: only objects where. Leave out for all",
            "condition": "conditions: what an object must match to pass",
            "uplinks": "min_count, uplink_roles (names of device roles), count_members",
            "eol_status": "eol_fail_on: eol, ending or unknown; include_software",
            "coverage": "coverage_fail_on: expired, expiring or lapsed",
            "vulnerabilities": "vuln_fail_on: kev, fix_first, high or cvss; cvss_min",
            **({} if "config_has" not in keys_of(kind) else {"config": {
                "for": "device and virtualmachine: lines in their configuration",
                "config_has": "lines it must have, one per line, as the device shows them. "
                              "An indented line is looked for under the one above it",
                "config_has_not": "lines it must not have",
                "wildcard": "* is any text. Always write * for a password, key or "
                            "community: a secret is refused, and never ask for one",
                "config_block": "only for a check of each block, such as interface *: what "
                                "its first line is. Else leave out",
                "config_block_if": "only blocks that have this line",
                "config_regex": "true: each line is a Python pattern for a whole line",
                "scope": "nearly always a platform, as commands differ"}}),
            "fail_tag_ids": "names of tags while an object fails. One may be new",
            "pass_tag_ids": "names of tags while it passes",
        }
    else:
        out["rule"] = {
            "object_types": "list", "name": "short", "description": "",
            "condition": "conditions: which hosts get the tags",
            "steps": 'list of {"tag_ids": [names of tags]}. A tag may be new. By version: several, each with '
                     '"version": {"cmp","value"}, and one package or software in the conditions',
            "keep": "true: the tag stays when it no longer matches",
            "take_over": "true: also takes away a tag set by hand",
            "not_allowed_severity": "critical, warning or info: also makes a compliance rule "
                                    "that fails on these hosts. null: none",
        }
    return out


def _part(p: dict):
    if p["ref"]:
        return f"list of names of a {p['ref']['noun']}"
    if p["kind"] == "version":
        return f"{_PART['version']}. cmp: {', '.join(c['value'] for c in p['choices'])}"
    if p["choices"]:
        values = [c["value"] for c in p["choices"]]
        listed = p["kind"] in ("choices",)
        # The interface types are many, and spelled as the API has them.
        return {"list of": values} if listed else values
    return _PART.get(p["kind"], p["kind"])
