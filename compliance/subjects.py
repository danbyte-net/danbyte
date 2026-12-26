"""All a condition can ask of a host, behind one door: what is installed on it
(:mod:`compliance.installed`), its interfaces (:mod:`compliance.interfaces`) and the support
of its OS (:mod:`compliance.os_support`).

The rules, the tag rules and the form ask here, so none of them needs to know which of
them a condition is about.
"""
from __future__ import annotations

from collections.abc import Callable

from core.expressions import FieldDef, leaves

from . import installed, interfaces, os_support

SUBJECTS = {**installed.SUBJECTS, interfaces.FIELD: interfaces.SUBJECT}
#: The rights on the interfaces of a virtual machine are their own.
_VM_SLUG = {"interface": "vminterface"}


def fields(tenant, object_type: str) -> list[FieldDef]:
    """The fields of a device or a virtual machine that ask one of these."""
    return [
        FieldDef(key=s.key, label=s.label, kind="has", text=False, clean=s.clean,
                 sets=lambda match, s=s: s.sets(tenant, object_type, match))
        for s in installed.SUBJECTS.values()
    ] + [FieldDef(
        key=interfaces.FIELD, label=interfaces.SUBJECT.label, kind="has", text=False,
        clean=interfaces.SUBJECT.clean,
        truth=lambda match: interfaces.truth(tenant, object_type, match))]


def slugs(node: dict, types=()) -> set[str]:
    """What one has to be allowed to view to ask ``node`` of hosts of ``types``."""
    if node["field"] in os_support.KEYS:
        return set()   # the platform shows on the host itself
    if node["field"] != interfaces.FIELD:
        # Without a slug it is part of the host.
        return {s for s in [SUBJECTS[node["field"]].slug] if s}
    out = set()
    for slug in interfaces.slugs(node["match"]):
        for t in types or ("device",):
            out.add(_VM_SLUG.get(slug, slug) if t == "virtualmachine" else slug)
    return out


def may_ask(node: dict, may_view: Callable[[str], bool], types=()) -> bool:
    return all(may_view(slug) for slug in slugs(node, types))


def offered(key: str, may_view: Callable[[str], bool], types) -> bool:
    """Whether the form offers the field for ``types``."""
    return may_ask({"field": key, "match": {}}, may_view, types)


def not_seen(ast, may_view: Callable[[str], bool], types=()) -> list[dict]:
    """The conditions on what somebody may not view: the answer would tell them.
    ``[{path, detail}]``."""
    out = []
    for path, node in leaves(ast):
        if node.get("kind") != "has" or may_ask(node, may_view, types):
            continue
        what = f"{SUBJECTS[node['field']].label.lower()}s"
        if node["field"] == interfaces.FIELD and all(
                may_view(s) for s in slugs({**node, "match": {}}, types)):
            what = "IP addresses"
        out.append({"path": path, "detail": f"You can't view {what} on hosts, so you can't "
                                            "make a rule on them."})
    return out


def not_on(ast, types) -> list[dict]:
    """The parts that one of ``types`` does not have. ``[{path, detail}]``."""
    return [{"path": path, "detail": problem} for path, node in leaves(ast)
            if node.get("kind") == "has" and node["field"] == interfaces.FIELD
            and (problem := interfaces.not_on(node["match"], types))]


def _each(name: str, tenant, object_type: str, nodes, hosts, now, **more) -> dict:
    """``installed.<name>`` and ``interfaces.<name>`` of the nodes, joined per host."""
    hosts, out = list(hosts), {}
    support = [n for n in nodes if n["field"] in os_support.KEYS]
    programs = [n for n in nodes if n["field"] != interfaces.FIELD and n not in support]
    answers = [getattr(installed, name)(
        tenant, object_type, programs, hosts, now, **more)] \
        if programs else []
    answers += [getattr(interfaces, name)(tenant, object_type, n, hosts, now)
                for n in nodes if n["field"] == interfaces.FIELD]
    if support:
        answers.append(getattr(os_support, name)(tenant, object_type, support, hosts))
    for answer in answers:
        for pk, text in answer.items():
            out.setdefault(pk, []).append(text)
    return {pk: "; ".join(dict.fromkeys(lines)) for pk, lines in out.items()}


def found(tenant, object_type: str, nodes, hosts, now=None, hits=False) -> dict:
    """``{host id: what decided it}``; ``hits`` as in :func:`compliance.installed.found`."""
    return _each("found", tenant, object_type, nodes, hosts, now, hits=hits)


def why_not(tenant, object_type: str, nodes, hosts, now=None) -> dict:
    """``{host id: why nobody can tell}``."""
    return _each("why_not", tenant, object_type, nodes, hosts, now)


def notes(tenant, object_type: str, asts, base) -> list[str]:
    """What the preview says about ``base``, the hosts its reader may see. The reader
    may ask ``asts``."""
    from django.db import DatabaseError

    from .engine import statement_timeout

    asked = [n for ast in asts for _p, n in leaves(ast)]
    nodes = [n for n in asked if n.get("kind") == "has" and n["field"] == interfaces.FIELD]
    support = [n for n in asked if n.get("field") in os_support.KEYS]
    if object_type not in ("device", "virtualmachine") or not (nodes or support):
        return []
    try:
        with statement_timeout():
            return list(dict.fromkeys(line for n in nodes for line in interfaces.notes(
                tenant, object_type, n, base))) + (
                os_support.notes(tenant, object_type, support, base) if support else [])
    except DatabaseError:
        return []


def link(object_type: str, pk, nodes) -> str:
    route = {"device": "devices", "virtualmachine": "virtual-machines"}[object_type]
    tab = next((SUBJECTS[n["field"]].tab for n in nodes if n["field"] in SUBJECTS), "")
    return f"/{route}/{pk}" + (f"?tab={tab}" if tab else "")


def there(tenant, hosts: dict, field: str, match: dict, search: str | None = None) -> list[dict]:
    """What the form offers to pick from (:func:`compliance.installed.there`)."""
    if field == interfaces.FIELD:
        return interfaces.there(tenant, hosts, match, search or "")
    return installed.there(tenant, hosts, field, match, search)
