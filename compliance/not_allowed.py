"""*Also not allowed* on a tag rule (#616): a compliance rule of its own that fails on
the hosts the tag rule tags.

A tag rule says what a host has, a compliance rule what it must be. So what a host has
is turned round and must match, and the rest - its role, its site - says which hosts
the rule is about: "TeamViewer is installed and the role is Server" becomes *only
objects where* the role is Server, *must match* TeamViewer is not installed. A host
nobody read is not checked in both.
"""
from __future__ import annotations

import copy

from core.expressions import is_unsure, leaves

from .models import ComplianceRule

NOT_POSSIBLE = ("This needs a program, software, service, port, interface or OS support in the "
                "conditions, not mixed with other fields in one group that asks for any of them.")


def _asks_host(ast) -> bool:
    return any(is_unsure(n) for _p, n in leaves(ast))


def _only_host(ast) -> bool:
    return all(is_unsure(n) for _p, n in leaves(ast))


def _group(op: str, terms: list) -> dict:
    return terms[0] if len(terms) == 1 else {"kind": "group", "op": op, "terms": terms}


def _turned(ast, versions) -> dict:
    """The opposite of ``ast``, which asks only what a host has."""
    if ast["kind"] == "group":
        return _group("or" if ast["op"] == "and" else "and",
                      [_turned(t, versions) for t in ast["terms"]])
    if ast["kind"] == "cmp":
        turn = {"in": "not_in", "not_in": "in", "=": "!=", "!=": "="}
        return {**copy.deepcopy(ast), "cmp": turn[ast["cmp"]]}
    leaf = {**copy.deepcopy(ast), "negated": not ast["negated"]}
    if versions and not ast["negated"] and ast["field"] in ("package", "software"):
        # Not allowed are the versions that get a tag.
        return _group("and", [
            {**leaf, "match": {**leaf["match"], "version": v}} for v in versions])
    return leaf


def parts(condition, versions=()) -> tuple[dict | None, dict] | None:
    """``(scope, condition)`` of the compliance rule, or None when there is none."""
    terms = condition["terms"] if condition["kind"] == "group" and condition["op"] == "and" \
        else [condition]
    host = [t for t in terms if _asks_host(t)]
    rest = [t for t in terms if not _asks_host(t)]
    if not host or not all(_only_host(t) for t in host):
        return None
    return (_group("and", rest) if rest else None,
            _group("or", [_turned(t, versions) for t in host]))


def of(rule) -> ComplianceRule | None:
    """The compliance rule made from a tag rule."""
    return ComplianceRule.objects.filter(tag_rule=rule).first()


def follow(rule, severity: str | None, switch: bool = False) -> ComplianceRule | None:
    """Make, change or delete it, after ``rule`` was saved. ``severity`` None: none.
    ``switch``: also on or off with it. Somebody may have only one of the two on."""
    have = of(rule)
    if severity is None:
        if have is not None:
            have.delete()
        return None
    scope, condition = parts(rule.condition, [
        s.version for s in rule.steps.all() if s.version])
    row = have or ComplianceRule(
        tenant=rule.tenant, tag_rule=rule, name=f"{rule.name[:106]} not allowed",
        check_type="expression")
    row.object_types, row.object_type = list(rule.object_types), rule.object_types[0]
    row.scope, row.condition, row.severity = scope, condition, severity
    if have is None or switch:
        row.enabled = rule.enabled
    row.save()
    return row
