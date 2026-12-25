"""Drafts of a compliance rule or a tag rule, for whoever writes one in words (#616).

An assistant knows names, a rule holds ids. :func:`read` takes a rule with names, finds
each among what its writer may view, checks it with the same serializer that saves it and
tries it on the hosts. Nothing is saved. The form and the chat both use it, through
``POST …/draft/`` on the rules and the tag rules.

:func:`guide` is the other half: the fields, operators and values there are, for the
writer's own rights. :func:`with_names` turns a rule back into names.
"""
from __future__ import annotations

import copy
import uuid

from rest_framework import serializers

from auth_api import rbac
from core.expressions import LIST_CMPS, MAX_DEPTH, leaves

#: Rows offered when a name fits several, or none.
OFFERED = 6
#: Refs whose rows are told apart by where they are.
_SITED = ("vlan", "location", "rack", "cluster", "vlangroup", "device")

COMPLIANCE, TAG = "compliancerule", "tagrule"
KINDS = (COMPLIANCE, TAG)
#: What a draft may say. The rest of a rule is for a person.
KEYS = {
    COMPLIANCE: (
        "name", "description", "remediation", "severity", "object_types", "scope", "condition",
        "check_type", "eol_fail_on", "coverage_fail_on", "fail_on_unknown", "include_software",
        "vuln_fail_on", "cvss_min", "vuln_version_only", "min_count", "uplink_roles",
        "count_members", "blocks", "enabled", "fail_tag_ids", "pass_tag_ids"),
    TAG: ("name", "description", "object_types", "condition", "steps", "keep", "take_over",
          "not_allowed_severity", "enabled"),
}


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
            "options": sorted(({"id": str(r.pk), "label": self.label(ref, r)}
                               for r in found[:OFFERED]), key=lambda o: o["label"])})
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
            for row in qs.select_related("site") if ref in _SITED else qs:
                out[ref, str(row.pk)] = self.label(ref, row)
        return out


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
    body = copy.deepcopy({k: v for k, v in body.items() if k in KEYS[kind]})
    slots = list(_slots(kind, body, _field_for(tenant, body)))
    names = Names(tenant, user).of_ids(
        {(ref, str(h[k])) for ref, h, k, _p in slots if may_name(ref)})
    for ref, holder, key, _path in slots:
        holder[key] = names.get((ref, str(holder[key])), holder[key])
    return body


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
    """``{ok, body, refs, problems, preview}`` of a draft: its body with ids, ready for
    the form or to be saved. ``preview(serializer)`` tries it."""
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
    unknown = sorted(set(raw) - set(KEYS[kind]))
    body = copy.deepcopy({k: v for k, v in raw.items() if k in KEYS[kind]})
    if wrong := _misshapen(body):
        return {"ok": False, "body": body, "refs": {}, "problems": wrong, "preview": None}
    body = _as_typed(body)
    names = Names(tenant, request.user)
    names.problems += [{"path": k, "detail": "A rule has no such value."} for k in unknown]
    for ref, holder, key, path in list(_slots(kind, body, _field_for(tenant, body))):
        holder[key] = names.id_of(ref, holder[key], path)
    out = {"ok": False, "body": body, "refs": {}, "problems": names.problems, "preview": None}
    if names.problems:
        return out
    ser = viewset.get_serializer(old, data={**body, "name": body.get("name") or "Draft"},
                                 partial=False)
    if not ser.is_valid():
        out["problems"] = _errors(ser.errors)
        return out
    v = ser.validated_data
    for key in ("scope", "condition"):
        if key in body and key in v:
            body[key] = v[key]   # as it is understood: "10 Gbps" is 10G
    out |= {"ok": True, "refs": _refs(kind, body, tenant, request.user),
            "preview": preview(ser, old)}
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
           'none. All parts are about the same one',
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


def guide(kind: str, tenant, user, types=()) -> dict:
    """What a rule of ``kind`` takes, for one person. Shapes and choices, no records."""
    from .fields import Registry, payload
    from .models import OBJECT_TYPES
    from .subjects import offered

    allowed = ("device", "virtualmachine") if kind == TAG else tuple(OBJECT_TYPES)
    types = [t for t in types or () if t in allowed] or \
        (list(allowed) if kind == TAG else ["device"])

    def seen(slug):
        return rbac.has_action(user, tenant, slug, "view")

    fields = []
    for f in payload(Registry(tenant), types):
        if f["kind"] == "has" and not offered(f["key"], seen, f["types"]):
            continue
        row = {"field": f["key"], "label": f["label"], "ops": f["ops"]}
        if set(f["types"]) != set(types):
            row["only_for"] = f["types"]
        if f["ref"]:
            row["values"] = f"names of a {f['ref']['noun']}"
        elif f["choices"]:
            row["values"] = [c["value"] for c in f["choices"]]
        elif f["kind"] in ("bool", "number", "date"):
            row["values"] = f["kind"]
        if f["kind"] == "has":
            row["parts"] = {p["key"]: _part(p) for p in f["parts"]}
        fields.append(row)
    out = {
        "object_types": list(allowed), "types": types, "conditions": _HOW,
        "interface": _INTERFACE, "fields": fields,
        "names": "Give the names of records, never ids you did not get here.",
    }
    if kind == COMPLIANCE:
        out["rule"] = {
            "object_types": "list", "name": "short", "description": "", "severity": [
                "critical", "warning", "info"],
            "check_type": "expression for a rule on conditions. Others: eol_status, coverage, "
                          "software_target, vulnerabilities, uplinks, power_feeds, single_point",
            "scope": "conditions: only objects where. Leave out for all",
            "condition": "conditions: what an object must match to pass",
            "uplinks": "min_count, uplink_roles (names of device roles), count_members",
            "eol_status": "eol_fail_on: eol, ending or unknown; include_software",
            "coverage": "coverage_fail_on: expired, expiring or lapsed",
            "vulnerabilities": "vuln_fail_on: kev, fix_first, high or cvss; cvss_min",
            "fail_tag_ids": "names of tags while an object fails",
            "pass_tag_ids": "names of tags while it passes",
        }
    else:
        out["rule"] = {
            "object_types": "list", "name": "short", "description": "",
            "condition": "conditions: which hosts get the tags",
            "steps": 'list of {"tag_ids": [names of tags]}. By version: several, each with '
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
