"""Reads a device's configuration and keeps what the configuration rules say of it (#464).

``compliance.config_match`` judges a text; this module finds the text, stores the result
and knows when to look again. The configuration is held in memory while it is judged. It
is never in the database, a queue argument, a log line or the cache, and nor is the text
of an error, which may quote it.

One source for each device: Oxidized (a confirmed link), then what a runner reported, then
what somebody stored. A source without anything of the last :data:`KEEP_DAYS` days counts
as not there. An Oxidized that doesn't answer is not "nothing": nothing else is read in its
place, the old results stay with their day, and the device stays due.

Everything that happens only marks devices due (:class:`~compliance.models.ConfigRead`) and
asks for :func:`run_due`. Without an enabled rule nothing is marked and nothing is read.

A result is there only for a configuration that was read, for the rule as it is now
(``checked_spec``). An object in scope without one is *not known*, never passed.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from collections import defaultdict
from datetime import timedelta

from django.db import DatabaseError, transaction
from django.db.models import Case, F, Q, Value, When
from django.utils import timezone

from core.text_id import key_part, text_id

from . import config_match
from .config_match import FAILED, PASSED, UNKNOWN, Asked, Unread, shown
from .models import CONFIG_FIELDS, CONFIG_OBJECT_TYPES, ComplianceResult, ComplianceRule, ConfigRead

log = logging.getLogger("danbyte.compliance")

CHECK = "config"
OXIDIZED, REPORT, STORED = ConfigRead.Source.values

#: A configuration older than this counts as not there.
KEEP_DAYS = 30
#: Devices one job takes, and the seconds after which it leaves the rest to the next.
AT_ONCE = 200
BUDGET = 10 * 60
JOB_TIMEOUT = 25 * 60
#: Seconds all rules may take for one device.
DEVICE_LIMIT = 20.0
#: A device a job took and didn't finish is anybody's again after this.
TAKEN = timedelta(minutes=30)
#: So many devices in a row that don't come: Oxidized itself is down.
SILENT = 3
#: Raise it when the same rule and text can get another answer: everything is judged again.
VERSION = 1

#: Why there is no configuration to judge, beside what ``config_match`` can't read.
NONE, OLD, DOWN, NOT_WORKED, ERROR = "none", "old", "down", "not_worked", "error"


# ─── the rules ───────────────────────────────────────────────────────────────


def rules_of(tenant_id):
    return ComplianceRule.objects.filter(
        tenant=tenant_id, enabled=True, check_type=CHECK, tenant__is_active=True)


def spec_of(rule) -> str:
    """A hash of everything about ``rule`` its results depend on."""
    body = [VERSION, rule.check_type, sorted(rule.types), rule.scope,
            *(getattr(rule, name) for name in CONFIG_FIELDS)]
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:16]


def asked_of(rule) -> Asked:
    return Asked(has=rule.config_has, has_not=rule.config_has_not, block=rule.config_block,
                 block_if=rule.config_block_if, regex=rule.config_regex)


def _model(object_type: str):
    from .engine import _models

    return _models()[object_type]


class Rules:
    """The enabled rules of a tenant as they are now, and what each has in its scope."""

    def __init__(self, tenant_id):
        from core.models import Tenant

        from .engine import Plan

        self.tenant = Tenant.objects.filter(pk=tenant_id, is_active=True).first()
        self.rules = list(rules_of(tenant_id).order_by("pk")) if self.tenant else []
        self.spec = {rule.pk: spec_of(rule) for rule in self.rules}
        self.plan = Plan(self.tenant, self.rules) if self.rules else None
        self.rules = [rule for rule in self.rules if not self.plan.error(rule)]

    def __bool__(self) -> bool:
        return bool(self.rules)

    def scope(self, rule, object_type: str, base=None):
        """The rows of ``object_type`` that ``rule`` judges."""
        qs = _model(object_type).objects.filter(tenant=self.tenant) if base is None else base
        if object_type not in rule.types:
            return qs.none()
        q = self.plan.scope_q(rule, object_type)
        return qs if q is None else qs.filter(q)

    def over(self, object_type: str, pks=None) -> dict:
        """``{object id: [its rules]}``, of ``pks`` or of all. A rule whose scope can't be
        worked out is left alone, with what it said."""
        from .engine import statement_timeout
        from .installed import TooBroad

        out = defaultdict(list)
        for rule in list(self.rules):
            try:
                with statement_timeout():
                    rows = self.scope(rule, object_type)
                    if pks is not None:
                        rows = rows.filter(pk__in=pks)
                    for pk in list(rows.order_by().values_list("pk", flat=True)):
                        out[pk].append(rule)
            except (DatabaseError, TooBroad):
                self.rules.remove(rule)
                del self.spec[rule.pk]
        return out


# ─── due ─────────────────────────────────────────────────────────────────────


def mark_due(tenant_id, object_type: str, pks) -> None:
    now = timezone.now()
    ConfigRead.objects.bulk_create(
        [ConfigRead(tenant_id=tenant_id, object_type=object_type, object_id=pk, due_at=now)
         for pk in sorted(set(pks))],   # sorted: two of these never wait for each other
        batch_size=1000, update_conflicts=True,
        unique_fields=["tenant", "object_type", "object_id"],
        update_fields=["due_at", "taken_at"])


def _waiting(tenant_id) -> str:
    return f"config-rules-waiting:{tenant_id}"


def request(tenant_id) -> None:
    """Ask for a job once this is committed, unless one is waiting. Never raises: what is
    due stays due, and the night takes it."""
    tenant_id = str(tenant_id)
    transaction.on_commit(lambda: _enqueue(tenant_id), robust=True)


def _enqueue(tenant_id: str) -> None:
    import django_rq
    from django.core.cache import cache

    try:
        if cache.add(_waiting(tenant_id), 1, 120):
            django_rq.get_queue("low").enqueue(run_due, tenant_id, job_timeout=JOB_TIMEOUT)
    except Exception:  # noqa: BLE001
        log.exception("configuration rules: could not queue the check of %s", tenant_id)


def _free() -> Q:
    return Q(taken_at__isnull=True) | Q(taken_at__lt=timezone.now() - TAKEN)


def _take(tenant_id) -> list[ConfigRead]:
    with transaction.atomic():
        rows = list(ConfigRead.objects.select_for_update(skip_locked=True).filter(
            _free(), tenant_id=tenant_id, due_at__isnull=False).defer("marks").order_by(
                "due_at", "pk")[:AT_ONCE])
        ConfigRead.objects.filter(pk__in=[r.pk for r in rows]).update(taken_at=timezone.now())
    return rows


def settle(rule) -> None:
    """A rule was saved. If it asks something else now, what it said is gone and all in its
    scope are due."""
    was = ComplianceRule.objects.filter(pk=rule.pk).values_list("checked_spec", flat=True).first()
    mine = rule.check_type == CHECK
    if not mine:
        from .models import CONNECTION_CHECKS

        # It was one of ours. The connection checks replace what they find.
        if was and rule.check_type not in CONNECTION_CHECKS:
            _forget(rule, "")
        return
    spec = spec_of(rule) if rule.enabled else ""
    if spec == was:
        return
    with transaction.atomic():
        _forget(rule, spec)
        if not rule.enabled:
            return
        rules = Rules(rule.tenant_id)
        rules.rules = [r for r in rules.rules if r.pk == rule.pk]
        for object_type in CONFIG_OBJECT_TYPES:
            mark_due(rule.tenant_id, object_type, rules.over(object_type))
    request(rule.tenant_id)


def _forget(rule, spec: str) -> None:
    # By UPDATE and first: the row is locked until this is committed, and a job that has
    # judged the rule as it was finds another one there.
    ComplianceRule.objects.filter(pk=rule.pk).update(
        checked_spec=spec, checked_at=None, updated_at=F("updated_at"))
    rule.checked_spec, rule.checked_at = spec, None
    ComplianceResult.objects.filter(rule=rule).delete()


# ─── where the text is ───────────────────────────────────────────────────────


class _Nothing(Exception):
    """This source has nothing recent."""

    def __init__(self, why: str, at=None):
        super().__init__(why)
        self.why, self.at = why, at


class _Down(Exception):
    """Oxidized doesn't answer: nobody knows."""


class Found:
    """``text`` None: there is one, and it is too large to read."""

    def __init__(self, source: str, at, mark: str, text: str | None):
        self.source, self.at, self.mark, self.text = source, at, mark, text

    def __repr__(self) -> str:   # never the text
        return f"<Found {self.source} {self.at}>"


def _recent(at, now) -> bool:
    return at is not None and at >= now - timedelta(days=KEEP_DAYS)


def links_of(tenant, object_type: str, pks) -> dict:
    """``{object id: link}``: the Oxidized node of each, the one its Configuration tab
    opens. A proposed link is none."""
    from integrations.toggles import integration_enabled
    from oxidized.models import OxidizedNodeLink

    if not integration_enabled(tenant, "oxidized"):
        return {}
    column = "device" if object_type == "device" else "virtual_machine"
    out: dict = {}
    for link in OxidizedNodeLink.objects.filter(
            tenant=tenant, proposed=False, connection__tenant=tenant, connection__enabled=True,
            **{f"{column}__tenant": tenant, f"{column}__in": pks}).select_related(
            "connection").order_by("connection__name", "full_name"):
        out.setdefault(getattr(link, f"{column}_id"), link)
    return out


def _mark(link, at) -> str:
    return f"{link.pk}:{int(at.timestamp())}" if at else f"{link.pk}:"


class _Oxidized:
    """One connection during a job. Its list of nodes is read once."""

    def __init__(self, conn, timeout: int | None = None):
        from oxidized.client import OxidizedClient

        self.client = OxidizedClient.for_connection(conn)
        if timeout:
            self.client.timeout = timeout
        self.nodes: dict | None = None
        self.down = False
        self.silent = 0

    def _list(self) -> dict:
        from oxidized.client import OxidizedError
        from oxidized.versions import good_backup

        if self.nodes is None:
            try:
                self.nodes = {
                    str(n.get("full_name") or n.get("name") or "").strip(): good_backup(n)
                    for n in self.client.nodes()}
            except OxidizedError:
                self.down = True
                raise _Down from None
        return self.nodes

    def read(self, link, row, now) -> Found:
        from oxidized.client import (
            OxidizedError,
            OxidizedNotFound,
            OxidizedTooLarge,
            OxidizedUnreachable,
        )

        if self.down:
            raise _Down
        nodes = self._list()
        if link.full_name not in nodes:
            raise _Nothing(NONE)
        try:
            at = nodes[link.full_name] or self._before(link, row)
            if at is None:
                raise _Nothing(NOT_WORKED)
            if not _recent(at, now):
                raise _Nothing(OLD, at)
            text = self.client.fetch(link.node_name, link.node_group)
        except OxidizedNotFound:
            raise _Nothing(NONE) from None
        except OxidizedTooLarge:
            text = None
        except OxidizedUnreachable:
            self.silent += 1
            self.down = self.silent >= SILENT
            raise _Down from None
        except OxidizedError:
            raise _Down from None
        self.silent = 0
        return Found(OXIDIZED, min(at, now), _mark(link, at), text)

    def _before(self, link, row):
        """The day of the last backup that worked, when the last one didn't: the one that
        was read, or that of the last change."""
        from oxidized.client import OxidizedError, OxidizedUnreachable
        from oxidized.versions import _parse

        if row.source == OXIDIZED and row.config_at and row.mark.startswith(f"{link.pk}:"):
            return row.config_at
        try:
            versions = self.client.versions(link.node_name, link.node_group)[:1]
        except OxidizedUnreachable:
            raise
        except OxidizedError:   # it keeps no versions
            return None
        days = [_parse(v.get("time")) or _parse(v.get("date")) for v in versions]
        return days[0] if days else None


def _reported(row, now) -> Found:
    """What a runner posted. A state with the source ``manual`` is a stored one."""
    from integrations.models import DeviceConfigState

    state = DeviceConfigState.objects.filter(
        tenant=row.tenant_id, device=row.object_id, device__tenant=row.tenant_id).exclude(
        source="manual").only("actual_config", "reported_at").first()
    if state is None or not state.actual_config.strip():
        raise _Nothing(NONE)
    if not _recent(state.reported_at, now):
        raise _Nothing(OLD, state.reported_at)
    return Found(REPORT, min(state.reported_at, now), "", state.actual_config)


def _stored(row, now) -> Found:
    from integrations.models import DeviceConfigVersion

    version = DeviceConfigVersion.objects.filter(
        tenant=row.tenant_id, device=row.object_id, device__tenant=row.tenant_id).only(
        "config", "created_at", "sha256").first()
    if version is None:
        raise _Nothing(NONE)
    if not _recent(version.created_at, now):
        raise _Nothing(OLD, version.created_at)
    return Found(STORED, version.created_at, version.sha256, version.config)


def find(row, link, connections: dict, now) -> Found:
    """The configuration of one object, from the first source that has a recent one."""
    ways = []
    if link is not None:
        if link.connection_id not in connections:
            connections[link.connection_id] = _Oxidized(link.connection)
        ways.append(lambda: connections[link.connection_id].read(link, row, now))
    if row.object_type == "device":
        ways += [lambda: _reported(row, now), lambda: _stored(row, now)]
    whys: list[_Nothing] = []
    for way in ways:
        try:
            return way()
        except _Nothing as exc:
            whys.append(exc)
    # The newest of what is too old, or what Oxidized says.
    old = [w for w in whys if w.why == OLD and w.at is not None]
    if old:
        raise max(old, key=lambda w: w.at)
    raise next((w for w in whys if w.why != NONE), _Nothing(NONE))


# ─── judging one ─────────────────────────────────────────────────────────────


def _clean(value: str) -> str:
    """Fit for a JSON column."""
    return value.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")


def _shown_line(s) -> dict:
    return {"in": [_clean(above) for above in s.within], "line": _clean(s.line)} | (
        {"n": s.number} if s.number is not None else {}) | (
        {"now": _clean(s.now)} if s.now else {})


def facts_of(answer) -> dict:
    """An answer as it is stored. Its lines have their secrets hidden already."""
    def lines_of(lines):
        return [_shown_line(s) for s in lines]

    out: dict = {}
    if answer.why:
        out["why"] = answer.why
    for name in ("missing", "extra"):
        if count := getattr(answer, f"{name}_count"):
            out[name], out[f"{name}_count"] = lines_of(getattr(answer, name)), count
    if answer.absent:
        out["absent"] = lines_of(answer.absent)
    if answer.blocks:
        out["blocks"] = {"of": answer.blocks, "failed": answer.failed_blocks}
    return out


def marks_of(answer) -> dict:
    """Where a rule fails, as it is stored. Empty when it doesn't."""
    m = answer.marks
    out = {"extra": m.extra, "under": [[n, of] for n, of in m.under.items()],
           "other": [[n, of] for n, of in m.other.items()], "top": m.top,
           "texts": [_shown_line(s) for s in m.texts], "more": m.more}
    return {k: v for k, v in out.items() if v}


def _answers(text: str, rules) -> dict:
    """``{rule id: (state, facts, marks)}``. :class:`Unread` when it is no configuration."""
    config, end, out = config_match.read(text), time.monotonic() + DEVICE_LIMIT, {}
    for rule in rules:
        left = end - time.monotonic()
        answer = config_match.judge_read(
            config, asked_of(rule), limit=min(config_match.LIMIT, left)) if left > 0 \
            else config_match.Answer(UNKNOWN, config_match.SLOW)
        out[rule.pk] = (answer.state, facts_of(answer), marks_of(answer))
    return out


def judge(row, found: Found, known: Rules, mine) -> bool:
    """Judge ``found`` by the rules ``mine`` and store what they say. Whether it was
    written."""
    try:
        if found.text is None:
            raise Unread(config_match.TOO_LARGE)
        answers = _answers(found.text, mine)
    except Unread as exc:
        return _write(row, known, {}, problem=exc.why, found=found)
    return _write(row, known, answers, found=found)


def _write(row, known: Rules, answers: dict, *, problem: str = "", found: Found | None = None,
           at=None) -> bool:
    """Store the result of one object, if it is still there. What a rule that changed
    meanwhile said isn't written: its own save has made the object due again."""
    from . import auto_tags

    with transaction.atomic():
        if not _model(row.object_type).objects.filter(
                pk=row.object_id, tenant=row.tenant_id).exists():
            _drop(row.tenant_id, row.object_type, [row.object_id])
            return False
        if found is not None and found.source == OXIDIZED and not _still_linked(row, found):
            # The text is of another device now, and this one is due again.
            ConfigRead.objects.filter(pk=row.pk).update(taken_at=None)
            request(row.tenant_id)
            return False
        same = [rule.pk for rule in ComplianceRule.objects.select_for_update(
            no_key=True).filter(tenant=row.tenant_id, pk__in=known.spec).order_by("pk")
            if rule.enabled and spec_of(rule) == known.spec[rule.pk] == rule.checked_spec]
        have = {r.rule_id: r for r in ComplianceResult.objects.filter(
            rule__in=same, object_id=row.object_id)}
        changed = False
        new, moved = [], []
        for pk in same:
            result = have.pop(pk, None)
            if pk not in answers:
                if result is not None:   # out of its scope, or nothing to judge any more
                    result.delete()
                    changed = True
                continue
            state, facts, _marks = answers[pk]
            if result is None:
                changed = True
                new.append(ComplianceResult(
                    tenant_id=row.tenant_id, rule_id=pk, object_type=row.object_type,
                    object_id=row.object_id, state=state, facts=facts))
            elif (result.state, result.facts) != (state, facts):
                changed = changed or result.state != state
                result.state, result.facts = state, facts
                moved.append(result)
        # Two that judge the same object at once: the later one's stays.
        ComplianceResult.objects.bulk_create(
            new, update_conflicts=True, unique_fields=["rule", "object_id"],
            update_fields=["state", "facts"])
        ComplianceResult.objects.bulk_update(moved, ["state", "facts"])
        _done(row, problem=problem, checked_at=timezone.now(),
              source=found.source if found else "", config_at=found.at if found else at,
              mark=found.mark if found else "", text_id=text_id(row.tenant_id, found.text)
              if found and found.text is not None and not problem else "",
              marks={str(pk): answers[pk][2] for pk in same if pk in answers and answers[pk][2]})
        if changed:
            auto_tags.touch(row.tenant_id, row.object_type, row.object_id)
    return True


def _still_linked(row, found: Found) -> bool:
    from oxidized.models import OxidizedNodeLink

    column = "device" if row.object_type == "device" else "virtual_machine"
    return OxidizedNodeLink.objects.filter(
        pk=found.mark.partition(":")[0], proposed=False, **{column: row.object_id}).exists()


def _done(row, **values) -> None:
    """Not due any more, unless somebody asked again since the job took it."""
    ConfigRead.objects.filter(pk=row.pk).update(
        **values, taken_at=None, due_at=Case(
            When(due_at=row.due_at, then=Value(None)), default=F("due_at"))
        if row.due_at else F("due_at"))


def _drop(tenant_id, object_type: str, pks) -> None:
    """These objects are gone."""
    ComplianceResult.objects.filter(
        tenant=tenant_id, rule__check_type=CHECK, object_type=object_type,
        object_id__in=pks).delete()
    ConfigRead.objects.filter(
        tenant=tenant_id, object_type=object_type, object_id__in=pks).delete()


# ─── trying a rule ───────────────────────────────────────────────────────────

#: Seconds Oxidized has to answer when somebody waits for it.
TRY_TIMEOUT = 8


def try_on(rule, object_type: str, obj) -> tuple:
    """``(Seen, Answer or None)``: what a rule that isn't saved says of one object, read
    now. Nothing is stored, and the text isn't kept anywhere."""
    now = timezone.now()
    row = ConfigRead.objects.filter(
        tenant=rule.tenant_id, object_type=object_type, object_id=obj.pk).first() or ConfigRead(
        tenant_id=rule.tenant_id, object_type=object_type, object_id=obj.pk)
    link = links_of(rule.tenant, object_type, [obj.pk]).get(obj.pk)
    connections = {} if link is None else {
        link.connection_id: _Oxidized(link.connection, timeout=TRY_TIMEOUT)}
    read, answer = ConfigRead(tenant_id=rule.tenant_id), None
    try:
        found = find(row, link, connections, now)
        read.source, read.config_at = found.source, found.at
        if found.text is None:
            raise Unread(config_match.TOO_LARGE)
        answer = config_match.judge(found.text, asked_of(rule))
    except _Down:
        read.problem = DOWN
    except (_Nothing, Unread) as exc:
        read.problem, read.config_at = exc.why, getattr(exc, "at", read.config_at)
    except Exception as exc:  # noqa: BLE001 - its text may quote the configuration
        log.error("configuration rules: trying on %s %s failed: %s", object_type, obj.pk,
                  type(exc).__name__)
        read.problem, answer = ERROR, None
    result = None if answer is None else ComplianceResult(
        rule=rule, state=answer.state, facts=facts_of(answer))
    return Seen(rule, result, read), answer


def lines_for(one: Seen, answer=None) -> dict:
    """What somebody with *view config* reads: :class:`Seen` and its lines."""
    facts = one.facts
    out = {"state": one.state, "detail": one.detail, "source": one.source,
           "config_at": one.config_at, "missing": facts.get("missing", []),
           "missing_count": facts.get("missing_count", 0), "extra": facts.get("extra", []),
           "extra_count": facts.get("extra_count", 0), "absent": facts.get("absent", []),
           "blocks": facts.get("blocks")}
    if answer is not None:
        out["present"] = [_shown_line(s) for s in answer.present]
        out["present_count"] = answer.present_count
    return out


def having(tenant, object_type: str, inside):
    """The objects of ``inside`` that have a configuration somewhere, without asking for
    it: an Oxidized node, a report or a stored one that isn't too old."""
    from integrations.models import DeviceConfigState, DeviceConfigVersion
    from integrations.toggles import integration_enabled
    from oxidized.models import OxidizedNodeLink

    since = timezone.now() - timedelta(days=KEEP_DAYS)
    column = "device" if object_type == "device" else "virtual_machine"
    q = Q(pk__in=[])
    if integration_enabled(tenant, "oxidized"):
        q |= Q(pk__in=OxidizedNodeLink.objects.filter(
            tenant=tenant, proposed=False, connection__enabled=True,
            **{f"{column}__isnull": False}).values(column))
    if object_type == "device":
        q |= Q(pk__in=DeviceConfigState.objects.filter(
            tenant=tenant, reported_at__gte=since).exclude(actual_config="").values("device"))
        q |= Q(pk__in=DeviceConfigVersion.objects.filter(
            tenant=tenant, created_at__gte=since).values("device"))
    return inside.filter(q)


# ─── the job ─────────────────────────────────────────────────────────────────


def run_due(tenant_id: str) -> None:
    """RQ entry point: some of what is due, and a job for the rest. Never raises: the
    queue would keep the text of the error."""
    from django.core.cache import cache

    try:
        cache.delete(_waiting(tenant_id))   # first: from here on others ask again
        if _run(tenant_id):
            _enqueue(tenant_id)
    except Exception as exc:  # noqa: BLE001
        log.error("configuration rules: the check of %s failed: %s", tenant_id,
                  type(exc).__name__)


def _run(tenant_id) -> bool:
    """Whether more is waiting."""
    end = time.monotonic() + BUDGET
    rows = _take(tenant_id)
    if not rows:
        return False
    # After taking them: a rule saved from here on makes them due once more.
    known = Rules(tenant_id)
    if not known:
        # Nobody asks. Nothing is read.
        for row in rows:
            _done(row)
        return False
    by_type = defaultdict(list)
    for row in rows:
        by_type[row.object_type].append(row)
    left = []
    connections: dict = {}
    for object_type, some in by_type.items():
        pks = [row.object_id for row in some]
        there = set(_model(object_type).objects.filter(
            tenant=tenant_id, pk__in=pks).values_list("pk", flat=True))
        rules, links = known.over(object_type, there), links_of(known.tenant, object_type, there)
        for row in some:
            if time.monotonic() > end:
                left.append(row.pk)
                continue
            _one(row, known, rules.get(row.object_id, ()), links.get(row.object_id), connections)
    ConfigRead.objects.filter(pk__in=left).update(taken_at=None)
    return ConfigRead.objects.filter(
        _free(), tenant_id=tenant_id, due_at__isnull=False).exists()


def _one(row, known: Rules, mine, link, connections: dict) -> None:
    now = timezone.now()
    try:
        if not mine:   # gone, or in no rule's scope any more
            _write(row, known, {})
            return
        try:
            found = find(row, link, connections, now)
        except _Down:
            # Still due, and taken: nobody asks again until the next sync or for a while.
            ConfigRead.objects.filter(pk=row.pk).update(problem=DOWN)
        except _Nothing as exc:
            _write(row, known, {}, problem=exc.why, at=exc.at)
        else:
            judge(row, found, known, mine)
    except Exception as exc:  # noqa: BLE001 - one device must not stop the others
        log.error("configuration rules: %s %s could not be judged: %s", row.object_type,
                  row.object_id, type(exc).__name__)
        try:
            _write(row, known, {}, problem=ERROR)
        except Exception as again:  # noqa: BLE001
            log.error("configuration rules: %s %s: %s", row.object_type, row.object_id,
                      type(again).__name__)


# ─── what happens ────────────────────────────────────────────────────────────


class Backups:
    """The backups of one connection that a node sync saw, for the rules. The version
    reader (``oxidized.versions``) fetches them anyway and gives the text along."""

    @classmethod
    def of(cls, conn, good: dict) -> Backups | None:
        """None when no rule asks. ``good``: ``{full name: when a backup last worked}``,
        without a day for a node whose last one failed. Never raises: the version is read
        all the same."""
        try:
            if not rules_of(conn.tenant_id).exists():
                return None
            return cls(conn, good)
        except Exception as exc:  # noqa: BLE001
            log.error("configuration rules: connection %s: %s", conn.pk, type(exc).__name__)
            return None

    def __init__(self, conn, good: dict):
        self.conn, self.good = conn, good
        self.end = time.monotonic() + BUDGET
        self.asks: dict = {}
        self.links: dict = {}
        self.rows: dict = {}
        self.due = defaultdict(set)
        linked = {}
        for t in CONFIG_OBJECT_TYPES:
            column = "device" if t == "device" else "virtual_machine"
            linked[t] = set(conn.links.filter(proposed=False, **{f"{column}__isnull": False})
                            .values_list(column, flat=True))
            # Before the rules: what one that is saved from here on asks stays due.
            self.rows[t] = {r.object_id: r for r in ConfigRead.objects.filter(
                tenant=conn.tenant_id, object_type=t, object_id__in=linked[t]).defer("marks")}
        self.known = Rules(conn.tenant_id)
        if not self.known:
            return
        for t, pks in linked.items():
            self.asks[t] = self.known.over(t, pks)
            self.links[t] = links_of(self.known.tenant, t, pks)

    @staticmethod
    def _key(link) -> tuple:
        return ("device", link.device_id) if link.device_id else (
            "virtualmachine", link.virtual_machine_id)

    def wants(self, link) -> bool:
        """Whether this is a backup the rules haven't seen."""
        t, pk = self._key(link)
        first = self.links.get(t, {}).get(pk)
        if first is None or first.pk != link.pk or pk not in self.asks.get(t, {}) \
                or link.full_name not in self.good:
            return False
        at, row = self.good[link.full_name], self.rows[t].get(pk)
        if row is None:
            return True
        if at is None:   # the last backup failed: what was read stands
            return row.source == OXIDIZED and not row.mark.startswith(f"{link.pk}:")
        return _recent(at, timezone.now()) and row.mark != _mark(link, at)

    def later(self, link) -> None:
        """Leave it to :func:`run_due`."""
        t, pk = self._key(link)
        self.due[t].add(pk)

    def judge(self, link, text: str) -> None:
        """Judge the text that was fetched. Never raises."""
        t, pk = self._key(link)
        at = self.good[link.full_name]
        if at is None or time.monotonic() > self.end:
            self.later(link)
            return
        try:
            row, _made = ConfigRead.objects.get_or_create(
                tenant_id=self.conn.tenant_id, object_type=t, object_id=pk)
            # Only what was due before the rules were read is done with this.
            row.due_at = self.rows[t][pk].due_at if pk in self.rows[t] else None
            now = timezone.now()
            judge(row, Found(OXIDIZED, min(at, now), _mark(link, at), text), self.known,
                  self.asks[t][pk])
        except Exception as exc:  # noqa: BLE001
            log.error("configuration rules: %s %s could not be judged: %s", t, pk,
                      type(exc).__name__)
            self.later(link)

    def done(self) -> None:
        """Oxidized answers: what waited for it is tried again."""
        try:
            for t, pks in self.due.items():
                mark_due(self.conn.tenant_id, t, pks)
            for t, links in self.links.items():
                ConfigRead.objects.filter(
                    tenant=self.conn.tenant_id, object_type=t, due_at__isnull=False,
                    problem=DOWN, object_id__in=[
                        pk for pk, link in links.items() if link.connection_id == self.conn.pk],
                ).update(taken_at=None)
            ask(self.conn.tenant_id)
        except Exception as exc:  # noqa: BLE001
            log.error("configuration rules: connection %s: %s", self.conn.pk, type(exc).__name__)


def ask(tenant_id) -> None:
    """A job, if something is due."""
    if ConfigRead.objects.filter(_free(), tenant=tenant_id, due_at__isnull=False).exists():
        request(tenant_id)


def try_again(tenant_id) -> None:
    """Somebody asks for a check now: what waits, also for an Oxidized that was silent."""
    if not rules_of(tenant_id).exists():
        return
    ConfigRead.objects.filter(tenant=tenant_id, due_at__isnull=False, problem=DOWN).update(
        taken_at=None)
    ask(tenant_id)


def posted(sender, instance, raw=False, **kwargs) -> None:
    """A runner reported a configuration, or somebody stored one."""
    if raw:
        return
    try:
        with transaction.atomic():
            tenant_id, pk = instance.tenant_id, instance.device_id
            if not rules_of(tenant_id).exists():
                return
            row = ConfigRead.objects.filter(
                tenant=tenant_id, object_type="device", object_id=pk).first()
            if row is not None and row.source == OXIDIZED and not row.problem \
                    and _recent(row.config_at, timezone.now()):
                return   # a backup of it is what counts
            mark_due(tenant_id, "device", [pk])
            request(tenant_id)
    except Exception as exc:  # noqa: BLE001 - never break the save
        log.error("configuration rules: device %s not marked: %s", instance.device_id,
                  type(exc).__name__)


#: What of a link says whose configuration it is.
_LINK = ("tenant_id", "connection_id", "device_id", "virtual_machine_id", "full_name", "proposed")


def _linked(link) -> set:
    """``{(tenant, object type, object id)}`` a link gives a configuration."""
    if link is None or link["proposed"]:
        return set()
    return {(link["tenant_id"], t, pk) for t, pk in (
        ("device", link["device_id"]), ("virtualmachine", link["virtual_machine_id"])) if pk}


def link_saving(sender, instance, raw=False, **kwargs) -> None:
    """Remembers what the link was. A sync saves every link, mostly unchanged."""
    instance._config_was = None
    if raw or instance._state.adding or not rules_of(instance.tenant_id).exists():
        return
    instance._config_was = sender.objects.filter(pk=instance.pk).values(*_LINK).first()


def link_saved(sender, instance, raw=False, **kwargs) -> None:
    if raw:
        return
    was = getattr(instance, "_config_was", None)
    now = {name: getattr(instance, name) for name in _LINK}
    if was != now:
        _relinked(_linked(was) | _linked(now))


def link_gone(sender, instance, **kwargs) -> None:
    # No new row: this may be a tenant that is being deleted.
    _relinked(_linked({name: getattr(instance, name) for name in _LINK}), new=False)


def _relinked(objects: set, *, new: bool = True) -> None:
    """These have another source now. What was read from Oxidized may be the configuration
    of another device, so nothing is known until they are read again."""
    try:
        with transaction.atomic():
            for tenant_id, t, pk in objects:
                if not rules_of(tenant_id).exists():
                    continue
                row = ConfigRead.objects.filter(
                    tenant=tenant_id, object_type=t, object_id=pk)
                if row.filter(source=OXIDIZED).update(
                        source="", config_at=None, mark="", problem="", text_id="", marks={}):
                    ComplianceResult.objects.filter(
                        tenant=tenant_id, rule__check_type=CHECK, object_type=t,
                        object_id=pk).delete()
                if new or row.exists():
                    mark_due(tenant_id, t, [pk])
                    request(tenant_id)
    except Exception as exc:  # noqa: BLE001 - never break the save
        log.error("configuration rules: a changed Oxidized link not marked: %s",
                  type(exc).__name__)


def saved(sender, instance, raw=False, **kwargs) -> None:
    if not raw:
        settle(instance)


def saving(sender, instance, raw=False, **kwargs) -> None:
    """``checked_spec`` is what the results are of. A copy that was read before somebody
    else's change must not put the old one back."""
    if not raw and not instance._state.adding:
        instance.checked_spec = ComplianceRule.objects.filter(pk=instance.pk).values_list(
            "checked_spec", flat=True).first() or ""


def night(tenant_id) -> int:
    """What nobody told of: an object that came into a scope or left it, one that is gone,
    a configuration that got too old, a link that was taken away. How many are due."""
    known, key = Rules(tenant_id), key_part()
    for rule in known.rules:
        if rule.checked_spec != known.spec[rule.pk]:
            settle(rule)
    for t in CONFIG_OBJECT_TYPES:
        there = _model(t).objects.filter(tenant=tenant_id).order_by().values("pk")
        _drop(tenant_id, t, set(ConfigRead.objects.filter(
            tenant=tenant_id, object_type=t).exclude(object_id__in=there).values_list(
            "object_id", flat=True)) | set(ComplianceResult.objects.filter(
                tenant=tenant_id, object_type=t, rule__check_type=CHECK).exclude(
                object_id__in=there).values_list("object_id", flat=True)))
        asks = known.over(t) if known else {}
        rows = {r.object_id: r for r in ConfigRead.objects.filter(
            tenant=tenant_id, object_type=t).defer("marks")}
        ConfigRead.objects.filter(pk__in=[
            r.pk for pk, r in rows.items() if pk not in asks]).delete()
        if not asks:
            continue
        links, now = links_of(known.tenant, t, list(asks)), timezone.now()
        results = defaultdict(set)
        for pk, rule in ComplianceResult.objects.filter(
                rule__in=known.rules, object_type=t).values_list("object_id", "rule_id"):
            results[pk].add(rule)
        due = []
        for pk, rules in asks.items():
            row = rows.get(pk)
            if row is None or row.problem or not _recent(row.config_at, now) \
                    or results[pk] != {r.pk for r in rules} \
                    or (row.source == OXIDIZED) != (pk in links) \
                    or not row.text_id.startswith(key):
                due.append(pk)
        mark_due(tenant_id, t, due)
    n = ConfigRead.objects.filter(tenant=tenant_id, due_at__isnull=False).count()
    if n:
        request(tenant_id)
    return n


def all_tenants() -> list:
    """The tenants with a rule, and those with something left of one."""
    asking = rules_of_all().values_list("tenant_id", flat=True)
    left = ConfigRead.objects.filter(tenant__is_active=True).values_list("tenant_id", flat=True)
    return sorted({*asking.order_by().distinct(), *left.order_by().distinct()})


def rules_of_all():
    return ComplianceRule.objects.filter(
        enabled=True, check_type=CHECK, tenant__is_active=True)


def connect() -> None:
    from django.db.models.signals import post_delete, post_save, pre_save

    from integrations.models import DeviceConfigState, DeviceConfigVersion
    from oxidized.models import OxidizedNodeLink

    for model in (DeviceConfigState, DeviceConfigVersion):
        post_save.connect(posted, sender=model, weak=False,
                          dispatch_uid=f"config-rules-{model.__name__}")
    pre_save.connect(link_saving, sender=OxidizedNodeLink, weak=False,
                     dispatch_uid="config-rules-link-before")
    post_save.connect(link_saved, sender=OxidizedNodeLink, weak=False,
                      dispatch_uid="config-rules-link")
    post_delete.connect(link_gone, sender=OxidizedNodeLink, weak=False,
                        dispatch_uid="config-rules-link-gone")
    pre_save.connect(saving, sender=ComplianceRule, weak=False,
                     dispatch_uid="config-rules-rule-before")
    post_save.connect(saved, sender=ComplianceRule, weak=False,
                      dispatch_uid="config-rules-rule")


# ─── what a reader gets ──────────────────────────────────────────────────────


def stored(rule, object_type: str, inside) -> dict:
    """``{state: rows}`` of the objects ``inside`` the rule's scope. Failed and passed are
    only those with a result for a configuration that isn't too old. All others are
    unknown, also the ones nothing looked at yet."""
    known = ComplianceResult.objects.filter(
        rule=rule, object_type=object_type, state__in=(FAILED, PASSED),
        object_id__in=ConfigRead.objects.filter(
            tenant=rule.tenant_id, object_type=object_type,
            config_at__gte=timezone.now() - timedelta(days=KEEP_DAYS)).values("object_id"))
    return {
        FAILED: inside.filter(pk__in=known.filter(state=FAILED).values("object_id")),
        PASSED: inside.filter(pk__in=known.filter(state=PASSED).values("object_id")),
        UNKNOWN: inside.exclude(pk__in=known.values("object_id")),
    }


class Seen:
    """What one rule says of one object, for who reads it."""

    __slots__ = ("state", "facts", "why", "source", "config_at")

    def __init__(self, rule, result, row):
        now = timezone.now()
        self.source = row.source if row else ""
        self.config_at = row.config_at if row else None
        self.state, self.facts, self.why = UNKNOWN, {}, ""
        if result is not None and row is not None and _recent(row.config_at, now):
            self.state, self.facts = result.state, result.facts
            if self.state == UNKNOWN:
                self.why = _why(rule, self.facts.get("why", ""), None, now)
        elif row is not None and row.problem:
            self.why = _why(rule, row.problem, row.config_at, now)
        elif result is not None and row is not None and row.config_at:
            self.why = _why(rule, OLD, row.config_at, now)
        else:
            self.why = WAITING

    @property
    def detail(self) -> str:
        """In words, without a line of the configuration: for everybody who may see the
        rule and the object. A line it names is the rule's own."""
        facts = self.facts
        if self.state == UNKNOWN:
            return self.why
        blocks, parts = facts.get("blocks"), []
        if self.state == FAILED and blocks:
            parts.append(f"{blocks['failed']:,} of {_n(blocks['of'], 'block')} "
                         f"{'fails' if blocks['failed'] == 1 else 'fail'}")
        elif self.state == FAILED:
            if n := facts.get("missing_count"):
                parts.append(f"{_n(n, 'line')} missing")
            if n := facts.get("extra_count"):
                parts.append(f"{_n(n, 'line')} not allowed")
        text = ", ".join(parts)
        absent = facts.get("absent") or ()
        if absent:
            more = f" and {len(absent) - 1} more" if len(absent) > 1 else ""
            text += f"{'. ' if text else ''}No line \"{absent[0]['line']}\"{more}"
        return text


def _n(count: int, one: str) -> str:
    return f"{count:,} {one}{'' if count == 1 else 's'}"


WAITING = "Waiting to be checked"
_WHY = {
    NONE: "No configuration yet",
    DOWN: "Oxidized doesn't answer",
    NOT_WORKED: "The last backup didn't work",
    ERROR: "The configuration couldn't be read",
    config_match.EMPTY: "The configuration is empty",
    config_match.TOO_LARGE: "The configuration is too large",
    config_match.BROKEN: "The configuration stops in the middle",
    config_match.SLOW: "The pattern takes too long",
    config_match.PATTERN: "The pattern can't be used",
    config_match.NOTHING: "The rule has no lines",
    config_match.OTHER_FORM: "The rule is for another kind of configuration",
    config_match.JUNOS_BLOCKS: "Each block can't be checked on Junos",
    config_match.GROUPS: "A Junos group with <*> may set it",
}


def _why(rule, code: str, at, now) -> str:
    if code == OLD and at is not None:
        return f"The configuration is {_n((now - at).days, 'day')} old"
    if code == config_match.NO_BLOCK:
        return f'No block starts with "{shown(rule.config_block)}"'
    if code == config_match.NO_BLOCK_WITH:
        return f'No block has "{shown(rule.config_block_if)}"'
    return _WHY.get(code, WAITING)


def seen(tenant, pairs) -> dict:
    """``{(rule id, object id): Seen}`` for ``(rule, object type, object id)``."""
    pairs = list(pairs)
    if not pairs:
        return {}
    pks = {pk for _r, _t, pk in pairs}
    results = {(r.rule_id, r.object_id): r for r in ComplianceResult.objects.filter(
        tenant=tenant, rule__in={r.pk for r, _t, _pk in pairs}, object_id__in=pks)}
    rows = {(r.object_type, r.object_id): r for r in ConfigRead.objects.filter(
        tenant=tenant, object_id__in=pks).defer("marks")}
    return {(rule.pk, pk): Seen(rule, results.get((rule.pk, pk)), rows.get((t, pk)))
            for rule, t, pk in pairs}


def marks_on(tenant, object_type: str, obj, rules) -> dict:
    """Where ``rules`` fail in the configuration of ``obj``: line numbers of the text with
    ``text_id``, and of no other. For who has *view config* on it."""
    from .engine import Plan, config_seen_for

    # Before the results: a rule that is saved in between has none any more.
    row = ConfigRead.objects.filter(
        tenant=tenant, object_type=object_type, object_id=obj.pk).first()
    rules = list(rules)
    found = config_seen_for(Plan(tenant, rules), rules, object_type, obj)
    marks = row.marks if row else {}
    failed = [(rule, marks[str(rule.pk)]) for rule, one in found
              if one.state == FAILED and str(rule.pk) in marks]
    unknown = [one.why for _rule, one in found if one.state == UNKNOWN]
    due = row is None or row.due_at is not None
    return {
        "text_id": row.text_id if row else "",
        # The source whose newest text the rules are for.
        "source": (row.source if not due else "") or _first_source(tenant, object_type, obj)
        if found else "",
        "why": "" if due or row.text_id or not unknown else unknown[0],
        "rules": [{"id": rule.pk, "name": rule.name, "severity": rule.severity,
                   "extra": m.get("extra", []), "under": m.get("under", []),
                   "other": m.get("other", []),
                   "top": m.get("top", []), "texts": m.get("texts", []),
                   "more": m.get("more", False)} for rule, m in failed],
        "unknown": len(unknown),
    }


def _first_source(tenant, object_type: str, obj) -> str:
    from integrations.models import DeviceConfigState, DeviceConfigVersion

    if links_of(tenant, object_type, [obj.pk]):
        return OXIDIZED
    if object_type != "device":
        return ""
    if DeviceConfigState.objects.filter(tenant=tenant, device=obj).exclude(
            source="manual").exclude(actual_config="").exists():
        return REPORT
    return STORED if DeviceConfigVersion.objects.filter(
        tenant=tenant, device=obj).exists() else ""


def waiting(rule, object_type: str, inside):
    """The objects of ``inside`` that will be read."""
    return inside.filter(pk__in=ConfigRead.objects.filter(
        tenant=rule.tenant_id, object_type=object_type, due_at__isnull=False).values("object_id"))
