"""The ready-made rules as a page shows them, and switching them on and off."""
from __future__ import annotations

import re
from datetime import date

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from api.serializers import TagSerializer
from auth_api import rbac
from core.models import Tag
from core.tags import find_visible_tag

from . import auto_tags, eol, not_allowed
from .fields import REF_MODELS
from .installed import SUBJECTS, found, subjects_of
from .models import ComplianceRule, Severity, TagRule
from .places import CHOSEN, GUESS, Place, Places
from .ready_made import BY_KEY, KEEP_VERSIONS, USES, Options, Program, Use, _older, _one_of

#: Hosts named in an opened row, and when all are asked for.
SHOWN, ALL = 5, 500

PLACES = {p.key: p for p in (
    Place("servers", "Servers", "The roles of your servers.", "devicerole",
          ("server", "servers", "hypervisor"), "No server role", ask=True, apart=("pcs",)),
    Place("pcs", "PCs", "The roles of the computers people work at.", "devicerole",
          ("pc", "pcs", "workstation", "workstations", "laptop", "laptops", "desktop",
           "desktops", "client", "clients"), "No PC role", ask=True, apart=("servers",)),
    Place("scada", "SCADA machines", "The roles of machines that run a plant.", "devicerole",
          ("scada", "hmi", "ot"), "No SCADA role", ask=True),
)}


class Page:
    """What one request asks again and again."""

    def __init__(self, request, tenant):
        self.request, self.tenant, self.user = request, tenant, request.user
        self.now = timezone.now()
        self.places = Places(tenant)
        self.eol = eol.config_for(request)
        self._may: dict = {}
        self._hosts: dict = {}
        self.rules: dict = {}
        for r in TagRule.objects.filter(tenant=tenant, ready_made__in=BY_KEY).select_related(
                "tenant", "runs_as", "not_allowed").prefetch_related("steps__tags"):
            self.rules.setdefault(r.ready_made, r)
        # The ones beside a tag rule are shown with it.
        for r in ComplianceRule.objects.filter(
                tenant=tenant, ready_made__in=[u.key for u in USES if u.kind == "eol"],
                ).prefetch_related(
                "fail_tags", "pass_tags"):
            self.rules.setdefault(r.ready_made, r)

    def may(self, slug: str, action: str) -> bool:
        if (slug, action) not in self._may:
            self._may[slug, action] = rbac.has_action(self.user, self.tenant, slug, action)
        return self._may[slug, action]

    def may_view(self, slug: str) -> bool:
        return self.may(slug, "view")

    def may_enable(self, use: Use) -> bool:
        return self.may("tag", "change") and (
            use.kind != "eol" or self.may("compliancerule", "add"))

    def hosts(self, object_type: str) -> set:
        """The hosts the rule would reach: the ones the reader may change, or see when
        they can't make rules anyway."""
        if object_type not in self._hosts:
            verb = "change" if self.may("tag", "change") and self.may(
                object_type, "change") else "view"
            self._hosts[object_type] = set(rbac.restrict_queryset(
                auto_tags._model(object_type).objects.filter(tenant=self.tenant), self.user,
                self.tenant, object_type, verb).order_by().values_list("pk", flat=True))
        return self._hosts[object_type]

    # ── what a use proposes ──

    def proposed(self, program: Program) -> tuple[str, str]:
        """``(version, why)``: the oldest one still supported, by Danbyte's own
        end-of-life data, or the one in the list while it is new enough."""
        if program.eol and self.eol.enabled:
            product = eol.find_product("endoflife_date", program.eol, self.tenant.pk)
            version = _oldest_supported(product, program)
            if version:
                return version, "supported"
        if program.version and (timezone.localdate() - program.looked_up).days <= KEEP_VERSIONS:
            return program.version, "faults"
        return "", ""

    def defaults(self, use: Use) -> Options:
        roles = tuple(self.places.state(PLACES[use.place])[1]) if use.place else ()
        if use.kind == "versions":
            versions = {p.key: v for p in use.programs if (v := self.proposed(p)[0])}
            return Options(tuple(versions), tuple(versions.items()), roles)
        return Options(tuple(p.key for p in use.programs if p.ticked), roles=roles,
                       days=use.days)

    def options(self, use: Use, raw) -> Options:
        """The options somebody sent, over the ones that are proposed."""
        given = self.defaults(use)
        if raw is None:
            return given
        if not isinstance(raw, dict):
            raise ValidationError({"options": ["Not a set of choices."]})

        def texts(key, now):
            value = raw.get(key, list(now))
            if not isinstance(value, list) or len(value) > 200 or not all(
                    isinstance(v, str) and 0 < len(v) <= 128 for v in value):
                raise ValidationError({"options": [f"{key} is not a list of texts."]})
            return tuple(dict.fromkeys(value))

        versions = raw.get("versions", dict(given.versions))
        if not isinstance(versions, dict) or not all(
                isinstance(v, str) and len(v) <= 64 for v in versions.values()):
            raise ValidationError({"options": ["versions is not a set of versions."]})
        programs = texts("programs", given.programs)
        known = {p.key for p in use.programs}
        if {*programs, *versions} - known:
            raise ValidationError({"options": ["There is no such program in this rule."]})
        days = raw.get("days", given.days)
        if use.days and (
                not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= 365):
            raise ValidationError({"options": ["From 1 to 365 days."]})
        for p in use.programs:
            if p.key in programs and p.years and versions.get(p.key, "").strip() and not \
                    re.fullmatch(r"(19|20)\d\d", versions[p.key].strip()):
                raise ValidationError({"options": [f"{p.label}: enter a year, such as 2017."]})
        return Options(programs, tuple((k, v.strip()) for k, v in versions.items() if v.strip()),
                       texts("roles", given.roles), texts("names", given.names), days)

    def needs(self, use: Use, chosen: Options) -> str:
        """What the use waits for before it can be switched on."""
        if use.kind == "eol":
            return "" if self.eol.enabled else "eol"
        if use.kind == "missing" and not chosen.names:
            return "names"
        if use.place and not chosen.roles:
            return "roles"
        if use.condition(chosen) is None:
            return "versions" if use.kind == "versions" else "programs"
        return ""

    # ── its rule ──

    def changed(self, use: Use, rule) -> bool:
        """Did somebody edit it since? Its tags and switches are theirs anyway."""
        if not re.fullmatch(re.escape(use.name) + r"( \d+)?", rule.name):
            return True
        if use.kind == "eol":
            return (rule.check_type, rule.eol_fail_on, rule.scope) != ("eol_status", "eol", None)
        return len(rule.steps.all()) != 1 or any(s.version for s in rule.steps.all()) or \
            rule.condition != use.condition(use.chosen_in(rule.condition))

    def rule(self, use: Use) -> dict | None:
        rule = self.rules.get(use.key)
        if rule is None:
            return None
        is_tag = isinstance(rule, TagRule)
        beside = getattr(rule, "not_allowed", None) if is_tag else rule
        tags = {t.pk: t for s in rule.steps.all() for t in s.tags.all()} if is_tag else {
            t.pk: t for t in rule.fail_tags.all()}
        return {
            "id": str(rule.pk), "kind": "tag" if is_tag else "compliance", "name": rule.name,
            "enabled": rule.enabled, "changed": self.changed(use, rule),
            "keep": is_tag and rule.keep,
            "tags": TagSerializer(list(tags.values()), many=True).data,
            "tagged": auto_tags.tagged_hosts(self.request, rule),
            "not_allowed": beside.severity if beside is not None and self.may_view(
                "compliancerule") else None}

    # ── the hosts ──

    def judged(self, use: Use, condition) -> tuple[dict, int, str, bool]:
        """``({object type: hosts it hits}, not checked, error, whether it could tell of
        any host at all)``."""
        rule = self.rules.get(use.key)
        types = list(auto_tags.HOSTS) if rule is None else rule.object_types if isinstance(
            rule, TagRule) else rule.types
        hits, unsure, error, any_known = {}, 0, "", False
        for t in types:
            if use.kind == "eol":
                got = _eol_hits(self, rule, t)
            elif isinstance(rule, TagRule):
                got = auto_tags.judge(rule, t, auto_tags.steps_of(rule), among=self.hosts(t))
            else:
                got = auto_tags.judge(
                    TagRule(tenant=self.tenant, name=use.name, object_types=[t],
                            condition=condition), t, [(None, ())], among=self.hosts(t))
            error = error or got.error
            hits[t] = set(got.wanted)
            unsure += len(got.unknown)
            any_known |= bool(got.wanted or got.without)
        return hits, unsure, error, any_known

    def sees(self, condition) -> bool:
        return all(SUBJECTS[s].visible(self.may_view) for s in subjects_of(condition))


def _oldest_supported(product, program: Program) -> str:
    today, out = timezone.localdate(), []
    for r in (product.releases or []) if product is not None else ():
        name = r.get("name") or ""
        if program.years:
            # The releases have a number of their own, the label begins with the year.
            name = (re.match(r"20\d\d", r.get("label") or "") or [""])[0]
        end, begin = r.get("eol_date"), r.get("release_date")
        over = date.fromisoformat(end) <= today if end else r.get("eol") is not False
        if over or name in program.eol_not or not re.fullmatch(r"\d+(\.\d+)*", name) or (
                begin and date.fromisoformat(begin) > today):
            continue
        out.append(name)
    return min(out, key=lambda v: [int(n) for n in v.split(".")], default="")


def _eol_rule(tenant) -> ComplianceRule:
    return ComplianceRule(tenant=tenant, name="x", check_type="eol_status", eol_fail_on="eol",
                          object_type="device", object_types=list(auto_tags.HOSTS))


def _eol_hits(page: Page, rule, object_type) -> auto_tags.Found:
    from .engine import Plan, _judge

    rule = rule or _eol_rule(page.tenant)
    model = auto_tags._model(object_type)
    base = model.objects.filter(tenant=page.tenant)
    results, _judged, _unknown, errors = _judge(
        page.tenant, Plan(page.tenant, [rule]), [rule],
        lambda t: base if t == object_type else auto_tags._model(t).objects.none())
    hits = set(results.get(rule.id, {}).get(object_type, ())) & page.hosts(object_type)
    return auto_tags.Found(
        wanted=dict.fromkeys(hits, frozenset()), error=errors[rule.id] or "",
        without=page.hosts(object_type) - hits if rule.id in results else set())


# ─── the list ────────────────────────────────────────────────────────────────


def _waits(use: Use, condition) -> str:
    """What was not collected of any host: ``read``, ``scan`` or ``platform``."""
    if use.kind == "eol":
        return "platform"
    return "scan" if "port" in subjects_of(condition) else "read"


def listing(request, tenant) -> dict:
    page = Page(request, tenant)
    uses = []
    for use in USES:
        rule = page.rules.get(use.key)
        chosen = page.defaults(use)
        needs = "" if rule is not None else page.needs(use, chosen)
        condition = use.condition(chosen) if not isinstance(rule, TagRule) else rule.condition
        hosts, error, waits = None, "", ""
        if not needs and (use.kind == "eol" or page.sees(condition)):
            hits, _unsure, error, any_known = page.judged(use, condition)
            hosts = sum(map(len, hits.values()))
            waits = "" if any_known or error else _waits(use, condition)
        tag = find_visible_tag(use.tag, tenant)
        uses.append({
            "key": use.key, "kind": use.kind, "name": use.name, "about": use.about, "info": use.info,
            "days_of": use.of,
            "needs": needs, "waits": waits,
            # None: the reader may not see it, or nobody knows yet.
            "hosts": None if waits or error else hosts, "error": error,
            "tag": TagSerializer(tag).data if tag else {"name": use.tag, "color": use.color},
            "rule": page.rule(use), "may": page.may_enable(use)})
    return {"uses": uses, "may_ban": page.may("compliancerule", "add")}


# ─── one of them ─────────────────────────────────────────────────────────────


def one(request, tenant, use: Use, raw=None, every=False) -> dict:
    """An opened row: what can be chosen, and the hosts it hits with that choice. A use
    that has its rule already shows the rule's own."""
    from .api import ref_rows

    page = Page(request, tenant)
    rule = page.rules.get(use.key)
    ours = isinstance(rule, TagRule)
    chosen = use.chosen_in(rule.condition) if ours else page.options(use, raw)
    condition = rule.condition if ours else use.condition(chosen)
    seen = {t: page.hosts(t) for t in auto_tags.HOSTS}
    needs = "" if rule is not None else page.needs(use, chosen)
    out = {
        "key": use.key, "kind": use.kind, "needs": needs, "condition": condition,
        "options": {"programs": list(chosen.programs), "versions": dict(chosen.versions),
                    "roles": list(chosen.roles), "names": list(chosen.names),
                    "days": chosen.days},
        "programs": [_line(page, use, p, dict(chosen.versions)) for p in use.programs],
        "place": None, "hosts": [], "total": None, "not_checked": 0, "error": ""}
    if use.place:
        place, ref = PLACES[use.place], REF_MODELS["devicerole"]
        out["place"] = {
            "ref": {"model": place.kind, "api": ref.api, "badge": ref.badge, "noun": ref.noun},
            "name": place.name, "about": place.about,
            "guessed": page.places.state(place)[0] == GUESS and not ours,
            "refs": ref_rows(place.kind, chosen.roles, tenant, request.user)}
    if needs or (use.kind != "eol" and not page.sees(condition)):
        return out
    hits, out["not_checked"], out["error"], _any = page.judged(use, condition)
    out["total"] = sum(map(len, hits.values()))
    for t, ids in hits.items():
        room = (ALL if every else SHOWN) - len(out["hosts"])
        rows = list(auto_tags._model(t).objects.filter(pk__in=ids & seen[t]).order_by(
            "name", "pk")[:room]) if room > 0 else []
        out["hosts"] += [{"object_type": t, "id": str(o.pk), "name": str(o), "found": text}
                         for o, text in zip(rows, _found(page, use, condition, t, rows),
                                            strict=True)]
    return out


def _found(page: Page, use: Use, condition, object_type, rows) -> list[str]:
    from core.expressions import leaves

    if use.kind == "eol":
        return [str(o.platform) if getattr(o, "platform", None) else "" for o in rows]
    nodes = [n for _p, n in leaves(condition) if n.get("kind") == "has"]
    text = found(page.tenant, object_type, nodes, [o.pk for o in rows], page.now, hits=True)
    return ["; ".join(re.sub(r", first seen \S+$", "", line)
                      for line in text.get(o.pk, "").split("; ")) for o in rows]


def _line(page: Page, use: Use, program: Program, versions: dict) -> dict:
    version, why = page.proposed(program) if use.kind == "versions" else ("", "")
    if use.kind == "versions":
        wanted = versions.get(program.key) or version
        terms = [t for t in [_older(program, wanted)] if t] if wanted else []
    else:
        terms = _one_of([program])
    hosts = None
    if terms and all(SUBJECTS[t["field"]].visible(page.may_view) for t in terms):
        hosts = 0
        for object_type in auto_tags.HOSTS:
            ids: set = set()
            for t in terms:
                have, known, unsure = ({next(iter(row.values())) for row in rows} for rows in SUBJECTS[
                    t["field"]].sets(page.tenant, object_type, t["match"], page.now))
                ids |= known - have - unsure if t["negated"] else have
            hosts += len(ids & page.hosts(object_type))
    return {"key": program.key, "label": program.label, "looks_for": program.looks_for(),
            "one_user": program.one_user, "proposed": version, "why": why,
            "year": bool(program.years), "hosts": hosts}


# ─── switching ───────────────────────────────────────────────────────────────


def _items(data) -> list[tuple]:
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or not 0 < len(items) <= len(USES):
        raise ValidationError({"items": ["Choose at least one."]})
    out: dict = {}
    for item in items:
        use = BY_KEY.get(str(item.get("key"))) if isinstance(item, dict) else None
        if use is None or not isinstance(item.get("enabled"), bool):
            raise ValidationError({"items": ["There is no such rule."]})
        if item.get("not_allowed") not in (None, *Severity.values):
            raise ValidationError({"items": ["Choose a severity."]})
        out[use.key] = (use, item)
    return list(out.values())


def _tag(page: Page, use: Use, pk):
    if pk is not None:
        tag = Tag.objects.filter(
            Q(tenant=page.tenant) | Q(tenant__isnull=True), pk=pk,
        ).first() if str(pk).isdigit() else None
        if tag is None:
            raise ValidationError({"items": [f"{use.name}: choose a tag."]})
        return tag
    tag = find_visible_tag(use.tag, page.tenant)
    if tag is None:
        if not page.may("tag", "add"):
            raise PermissionDenied(f"There is no tag {use.tag}, and you can't add tags.")
        tag = Tag.objects.create(tenant=page.tenant, name=use.tag, slug=use.tag, color=use.color)
    return tag


def _free_name(model, tenant, name: str) -> str:
    taken = {n.lower() for n in model.objects.filter(
        tenant=tenant, name__istartswith=name).values_list("name", flat=True)}
    return next(n for n in (name, *(f"{name} {i}" for i in range(2, len(taken) + 3)))
                if n.lower() not in taken)


def switch(request, tenant, tag_rule_serializer, covers) -> dict:
    """All of them or none, through the same checks as rules made by hand. Switching off
    keeps the rule. ``covers(rule)`` refuses a rule that tags hosts out of reach."""
    page = Page(request, tenant)
    counts = {"on": 0, "off": 0}
    with transaction.atomic():
        for use, item in _items(request.data):
            rule, severity = page.rules.get(use.key), item.get("not_allowed")
            if rule is None:
                if item["enabled"]:
                    _add(page, use, item, severity, tag_rule_serializer)
                    counts["on"] += 1
                continue
            body = {}
            if rule.enabled != item["enabled"]:
                body["enabled"] = item["enabled"]
                counts["on" if item["enabled"] else "off"] += 1
            if isinstance(rule, TagRule):
                if severity and not_allowed.of(rule) is None:
                    body["not_allowed_severity"] = severity
                if body:
                    covers(rule)
                    _save(page, use, tag_rule_serializer(rule, data=body, partial=True), "tag",
                          "change")
                    ComplianceRule.objects.filter(tag_rule=rule).update(ready_made=use.key)
            elif body:
                _save(page, use, _compliance(page, body, rule), "compliancerule", "change")
    return counts


def _compliance(page: Page, body, rule=None):
    from .api import ComplianceRuleSerializer

    return ComplianceRuleSerializer(rule, data=body, partial=rule is not None,
                                    context={"request": page.request})


def _add(page: Page, use: Use, item, severity, tag_rule_serializer) -> None:
    chosen = page.options(use, item.get("options"))
    needs = page.needs(use, chosen)
    if needs:
        raise ValidationError({"items": [f"{use.name}: " + {
            "eol": "switch on end-of-life data first.", "names": "choose the program first.",
            "roles": "choose the roles first.", "versions": "enter a version first.",
            "programs": "tick at least one line."}[needs]]})
    if not page.may("tag", "change"):
        raise PermissionDenied("You need change on tags.")
    tag = _tag(page, use, item.get("tag_id"))
    types = [t for t in auto_tags.HOSTS if page.may(t, "change")]
    if use.kind == "eol":
        rule = _save(page, use, _compliance(page, {
            "name": _free_name(ComplianceRule, page.tenant, use.name),
            "object_types": types, "check_type": "eol_status", "eol_fail_on": "eol",
            "severity": severity or "warning", "fail_tag_ids": [tag.pk]}),
            "compliancerule", "add")
        ComplianceRule.objects.filter(pk=rule.pk).update(ready_made=use.key)
        return
    body = {"name": _free_name(TagRule, page.tenant, use.name), "object_types": types,
            "condition": use.condition(chosen), "steps": [{"tag_ids": [tag.pk]}]}
    if severity:
        body["not_allowed_severity"] = severity
    rule = _save(page, use, tag_rule_serializer(data=body), "tag", "change")
    TagRule.objects.filter(pk=rule.pk).update(ready_made=use.key)
    ComplianceRule.objects.filter(tag_rule=rule).update(ready_made=use.key)
    if use.place:
        _remember(page, use, chosen)


def _remember(page: Page, use: Use, chosen: Options) -> None:
    """The roles are asked for once: the next rule about servers has them filled in."""
    from .models import CompliancePlace

    if page.places.state(PLACES[use.place]) != (CHOSEN, list(chosen.roles)) and any(
            page.may("compliancerule", a) for a in ("add", "change")):
        CompliancePlace.objects.update_or_create(
            tenant=page.tenant, place=use.place,
            defaults={"chosen": list(chosen.roles), "none": False})


def _save(page: Page, use: Use, serializer, slug: str, verb: str):
    if not page.may(slug, verb):
        raise PermissionDenied(
            f"You need {verb} on {'tags' if slug == 'tag' else 'compliance rules'}.")
    if not serializer.is_valid():
        raise ValidationError({"items": [f"{use.name}: {_first(serializer.errors)}"]})
    return serializer.save() if serializer.instance is not None else serializer.save(
        tenant=page.tenant)


def _first(errors) -> str:
    while isinstance(errors, dict | list) and errors:
        errors = errors.get("detail") or next(iter(errors.values())) if isinstance(
            errors, dict) else errors[0]
    return str(errors)
