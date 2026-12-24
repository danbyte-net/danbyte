"""What a host has, as something a rule can ask for: a package or program, accepted
software, a service, an open port, a Windows role, the day of its last update (#616).

Each :class:`Subject` answers one question about all hosts of a type at once, with
three sets: the hosts that have it, the hosts of which that is known, and the hosts
where only a version that can't be compared stands in the way. **"None" is only true
for a host that was read**: one that never was, or too long ago, is in none
of the first two sets and the rule says *Not checked*.

Name and version are asked of the same row, so "IGSS, 11 or older" is never one
program's name with another one's version.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from django.db.models import (
    BooleanField,
    Case,
    CharField,
    Count,
    Exists,
    F,
    Func,
    JSONField,
    OuterRef,
    Q,
    Value,
    When,
)
from django.utils import timezone

from . import version_match

#: A read or a scan older than this no longer says what a host has - or older than
#: twice the interval of the profile that made it, when that is longer.
FRESH = timedelta(days=30)
MAX_NAMES = 20
MAX_NAME = 128
MAX_PORTS = 50
#: Different versions one condition may look at.
MAX_VERSIONS = 5000

_HOST = {"device": "device_id", "virtualmachine": "virtual_machine_id"}


class TooBroad(Exception):
    """A version is asked of so many different programs that it means nothing."""


def host_column(object_type: str) -> str:
    return _HOST[object_type]


# ─── parts of a condition ────────────────────────────────────────────────────


@dataclass(frozen=True)
class Part:
    """One thing a condition may say of what it looks for."""

    key: str
    label: str
    #: names, text, version, days, ports, choice, bool or ref.
    kind: str
    ref: str = ""
    choices: tuple[tuple[str, str], ...] = ()


def _names(raw) -> tuple[list | None, str | None]:
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or len(raw) > MAX_NAMES:
        return None, f"At most {MAX_NAMES} names."
    out = []
    for n in raw:
        n = " ".join(n.split()) if isinstance(n, str) else ""
        if len(n) > MAX_NAME or not n.strip("* "):
            return None, "A name needs at least one letter or number."
        if n.lower() not in {x.lower() for x in out}:
            out.append(n)
    return out, None


def _ports(raw) -> tuple[list | None, str | None]:
    if not isinstance(raw, list):
        raw = [raw]
    if len(raw) > MAX_PORTS:
        return None, f"At most {MAX_PORTS} ports."
    out = []
    for p in raw:
        if isinstance(p, str) and p.strip().isdigit():
            p = int(p)
        if isinstance(p, bool) or not isinstance(p, int) or not 1 <= p <= 65535:
            return None, "A port is a number from 1 to 65535."
        if p not in out:
            out.append(p)
    return out, None


def _clean(part: Part, raw) -> tuple[object, str | None]:
    if part.kind == "names":
        return _names(raw)
    if part.kind == "ports":
        return _ports(raw)
    if part.kind == "version":
        return version_match.check(raw)
    if part.kind == "text":
        text = raw.strip() if isinstance(raw, str) else ""
        return (text, None) if 0 < len(text) <= MAX_NAME else (None, "Enter a text.")
    if part.kind == "days":
        if isinstance(raw, str) and raw.strip().isdigit():
            raw = int(raw)
        ok = isinstance(raw, int) and not isinstance(raw, bool) and 1 <= raw <= 365
        return (raw, None) if ok else (None, "From 1 to 365 days.")
    if part.kind == "bool":
        return (raw, None) if isinstance(raw, bool) else (None, "Yes or no.")
    if part.kind == "choice":
        return (raw, None) if raw in {v for v, _l in part.choices} else (None, "Pick one.")
    if part.kind == "ref":
        ok = isinstance(raw, list) and 0 < len(raw) <= 200 and all(
            isinstance(v, str) for v in raw)
        return (list(dict.fromkeys(raw)), None) if ok else (None, "Pick at least one.")
    raise AssertionError(part.kind)


def _is_blank(value) -> bool:
    return value in (None, "", [], {}) or value == {"cmp": ""}


# ─── patterns ────────────────────────────────────────────────────────────────


def name_q(field: str, names) -> Q:
    """Rows whose ``field`` is one of ``names``; ``*`` stands for anything, case
    does not count."""
    q = Q()
    for name in names:
        parts = re.split(r"\*+", name)
        if len(parts) == 1:
            q |= Q(**{f"{field}__iexact": name})
        elif len(parts) == 2 and not parts[1]:
            q |= Q(**{f"{field}__istartswith": parts[0]})
        elif len(parts) == 2 and not parts[0]:
            q |= Q(**{f"{field}__iendswith": parts[1]})
        elif len(parts) == 3 and not parts[0] and not parts[2]:
            q |= Q(**{f"{field}__icontains": parts[1]})
        else:
            q |= Q(**{f"{field}__iregex": "^" + ".*".join(map(re.escape, parts)) + "$"})
    return q


# ─── the subjects ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Subject:
    """One kind of thing a host can have."""

    key: str
    label: str
    #: The two answers, as they read after the label.
    has: str
    has_none: str
    parts: tuple[Part, ...]
    #: ``(tenant, object type, match, now)`` → rows of what was found, with ``host``.
    rows: Callable
    #: ``(tenant, object type, match, now)`` → ids of the hosts it is known of.
    known: Callable
    #: The tab of the host that shows it, and the RBAC type one views to see it.
    tab: str
    slug: str
    #: Name and version of a row, and the kind its version is written in.
    name: str = "name"
    version: str = "version"
    kind: str = ""
    #: ``(tenant, object type, match, hosts, now)`` → ``{host: text}``: what was found
    #: on the hosts, and why it isn't known of them. Only where a row doesn't say it.
    says: Callable | None = None
    why: Callable | None = None

    def visible(self, may_view: Callable[[str], bool]) -> bool:
        """May the reader see it on a host? Without a ``slug`` it is part of the host."""
        return not self.slug or may_view(self.slug)

    def clean(self, match) -> tuple[dict | None, str | None]:
        """``(clean, error)`` for the ``match`` of a condition."""
        if not isinstance(match, dict):
            return None, "Say what to look for."
        by_key = {p.key: p for p in self.parts}
        out = {}
        for key, raw in match.items():
            if key not in by_key:
                return None, f"{self.label} has no {key}."
            if _is_blank(raw):
                continue
            value, problem = _clean(by_key[key], raw)
            if problem:
                return None, f"{by_key[key].label}: {problem}"
            out[key] = value
        if not set(out) - {"version", "protocol", "monitored", "seen_within",
                           "else_ports"}:
            return None, "Say what to look for."
        return out, None

    def refs(self, match) -> list[tuple[str, str]]:
        return [(p.ref, v) for p in self.parts if p.ref for v in match.get(p.key) or ()]

    def sets(self, tenant, object_type: str, match: dict, now=None):
        """``(have, known, unsure)``, each the ids of hosts."""
        now = now or timezone.now()
        rows = self.rows(tenant, object_type, match, now)
        cond = match.get("version")
        unsure = rows.none()
        if cond:
            rows, unsure = self._by_version(rows, cond)
        return (rows.order_by().values("host"),
                self.known(tenant, object_type, match, now),
                unsure.order_by().values("host"))

    def _by_version(self, rows, cond):
        """The rows whose version fits, and the ones that can't be compared. There
        are few different versions of one program, however many hosts have it."""
        kind = F(self.kind) if self.kind else Value("", CharField())
        found = list(rows.order_by().annotate(kind_=kind).values_list(
            "kind_", self.version).distinct()[:MAX_VERSIONS + 1])
        if len(found) > MAX_VERSIONS:
            raise TooBroad("Too many different versions to compare. Use a narrower name.")
        yes, maybe = {}, {}
        for k, version in found:
            fits = version_match.fits(version, cond, k)
            if fits is not False:
                (yes if fits else maybe).setdefault(k, []).append(version)

        def only(by_kind):
            q = Q()
            for k, versions in by_kind.items():
                q |= Q(kind_=k, **{f"{self.version}__in": versions})
            return rows.annotate(kind_=kind).filter(q) if q else rows.none()

        return only(yes), only(maybe)

    def describe(self, match: dict) -> str:
        """``TeamViewer* 11 or older``, in the words of the rule."""
        what = " or ".join(match.get("names") or match.get("products") or ())
        if match.get("ports"):
            ports = ", ".join(map(str, match["ports"]))
            what = f"{what} on port {ports}" if what else f"port {ports}"
        if match.get("publisher"):
            what = f"{what} from {match['publisher']}".strip()
        if match.get("days"):
            what = f"{match['days']} days"
        return " ".join(filter(None, [what or self.label.lower(),
                                      version_match.words(match.get("version"))]))


def _age_limits(tenant) -> dict:
    """``{age: [profiles]}`` for the profiles that run so seldom that their reads
    count for longer than :data:`FRESH`."""
    from discovery.models import InventoryProfile

    out: dict = {}
    for pk, hours in InventoryProfile.objects.filter(
            tenant=tenant, interval_hours__gt=FRESH / timedelta(hours=2)).values_list(
            "pk", "interval_hours"):
        out.setdefault(timedelta(hours=2 * hours), []).append(pk)
    return out


def _fresh(tenant, at: str, now) -> Q:
    """Rows whose ``at`` still counts, by the profile of the ``run`` that made them."""
    q = Q(**{f"{at}__gte": now - FRESH})
    for age, profiles in _age_limits(tenant).items():
        q |= Q(**{f"{at}__gte": now - age}, run__profile__in=profiles)
    return q


def _host(object_type: str) -> dict:
    return {"host": F(_HOST[object_type])}


def _packages(tenant, object_type, match, now):
    from discovery.models import HostPackage

    column = _HOST[object_type]
    rows = HostPackage.objects.filter(
        tenant=tenant, removed_at__isnull=True,
        **{f"{column}__in": _read(tenant, object_type, now).values(column)}).annotate(
        **_host(object_type))
    if match.get("names"):
        rows = rows.filter(name_q("name", match["names"]))
    if match.get("publisher"):
        rows = rows.filter(publisher__icontains=match["publisher"])
    if match.get("seen_within"):
        rows = rows.filter(first_seen__gte=now - timedelta(days=match["seen_within"]))
    return rows


def _read(tenant, object_type, now):
    """The hosts that were read lately."""
    from discovery.models import HostOsFact

    return HostOsFact.objects.filter(
        _fresh(tenant, "collected_at", now),
        tenant=tenant, **{f"{_HOST[object_type]}__isnull": False})


_PROGRAMS = "windows_parts__programs__state"


def _read_all(tenant, object_type, now):
    """Of those, the ones whose login could read all programs."""
    return _read(tenant, object_type, now).filter(
        Q(**{f"{_PROGRAMS}__isnull": True}) | ~Q(**{f"{_PROGRAMS}__in": ["refused", "failed"]}))


def _known_packages(tenant, object_type, match, now):
    return _read_all(tenant, object_type, now).values(_HOST[object_type])


def _software(tenant, object_type, match, now):
    from api.models import InstalledSoftware

    rows = InstalledSoftware.objects.filter(
        tenant=tenant, **{f"{_HOST[object_type]}__isnull": False}).annotate(
        app_name=F("application__name"),
        # What was read wins over what somebody wrote down.
        app_version=Case(When(observed_version="", then=F("version")),
                      default=F("observed_version")),
        **_host(object_type))
    if match.get("names"):
        rows = rows.filter(name_q("application__name", match["names"]))
    if match.get("applications"):
        rows = rows.filter(application__in=match["applications"])
    if match.get("groups"):
        rows = rows.filter(application__in=_grouped(match["groups"]))
    return rows


def _grouped(groups):
    from api.models import ApplicationGroupMember

    return ApplicationGroupMember.objects.filter(group__in=groups).values("application")


def _known_software(tenant, object_type, match, now):
    """Read, or somebody wrote down what is on it."""
    from api.models import InstalledSoftware

    column = _HOST[object_type]
    return InstalledSoftware.objects.filter(
        tenant=tenant, **{f"{column}__isnull": False}).order_by().values(column).union(
        _read_all(tenant, object_type, now).values(column), all=True)


def _services(tenant, object_type, match, now):
    from api.models import Service

    rows = Service.objects.filter(
        tenant=tenant, **{f"{_HOST[object_type]}__isnull": False}).annotate(
        **_host(object_type))
    if match.get("names"):
        rows = rows.filter(name_q("name", match["names"]))
    if match.get("protocol"):
        rows = rows.filter(protocol=match["protocol"])
    if "monitored" in match:
        rows = rows.filter(monitored=match["monitored"])
    if match.get("ports"):
        q = Q()
        for port in match["ports"]:
            q |= Q(ports__contains=[port])
        rows = rows.filter(q)
    return rows


def _known_services(tenant, object_type, match, now):
    from api.models import Service

    column = _HOST[object_type]
    return Service.objects.filter(
        tenant=tenant, **{f"{column}__isnull": False}).order_by().values(column).union(
        _scanned(tenant, object_type, (), now), all=True)


class _ToJson(Func):
    function = "to_jsonb"
    output_field = JSONField()


def _open_ports(tenant, object_type, match, now):
    from api.models import Service
    from discovery.models import ObservedService

    column = _HOST[object_type]
    rows = ObservedService.objects.filter(
        _fresh(tenant, "last_seen", now), tenant=tenant, gone_at__isnull=True,
        **{f"{column}__isnull": False}).annotate(**_host(object_type))
    if match.get("ports"):
        rows = rows.filter(port__in=match["ports"])
    if match.get("protocol"):
        rows = rows.filter(protocol=match["protocol"])
    if match.get("products"):
        rows = rows.filter(name_q("product", match["products"])
                           | name_q("service_name", match["products"]))
    if "accepted" in match:
        there = Exists(Service.objects.filter(
            protocol=OuterRef("protocol"), ports__contains=_ToJson(OuterRef("port")),
            **{column: OuterRef(column)}))
        rows = rows.filter(there if match["accepted"] else ~there)
    return rows


def _scanned(tenant, object_type, ports, now):
    """Hosts a scan of open ports went through lately that looked at all of ``ports``."""
    from danbyte_checks import service_scan
    from discovery.models import InventoryHostResult, InventoryProfile

    column = _HOST[object_type]
    done = InventoryHostResult.objects.filter(
        _fresh(tenant, "finished_at", now), tenant=tenant, status="ok",
        run__kind="service_scan", **{f"{column}__isnull": False})
    if ports:
        covering = []
        for pk, listed in InventoryProfile.objects.filter(
                Q(kind="service_scan") | Q(also_kind="service_scan"),
                tenant=tenant).values_list("pk", "ports"):
            try:
                if set(ports) <= set(service_scan.parse_ports(listed or [])):
                    covering.append(pk)
            except ValueError:
                continue
        done = done.filter(run__profile__in=covering)
    return done.order_by().values(column)


def _known_ports(tenant, object_type, match, now):
    return _scanned(tenant, object_type, match.get("ports") or (), now)


# ─── Windows roles and features ──────────────────────────────────────────────

_ROLES = "windows_parts__features__state"
#: Windows gives the names of roles in its own language. Every English Windows Server
#: has the first one; without it a list says nothing about the English names of rules.
_ENGLISH = "File and Storage Services"
WINDOWS_ROLES = ("Web Server (IIS)", "DNS Server", "DHCP Server", "Hyper-V",
                 "Active Directory Domain Services")


class _AnyOf(Func):
    """Does a JSON list of texts have one that fits a pattern?"""

    function = "jsonb_path_exists"
    template = "%(function)s(%(expressions)s::jsonpath)"
    output_field = BooleanField()


def _role_q(names) -> _AnyOf:
    pattern = "^(" + "|".join(".*".join(map(re.escape, re.split(r"\*+", n))) for n in names) + ")$"
    return _AnyOf(F("features"),
                  Value(f'$[*] ? (@ like_regex {json.dumps(pattern)} flag "i")'))


def _role_facts(tenant, object_type, names, now):
    """The hosts of which it is known whether they have a role: read lately, and no
    Windows, a Windows for PCs, or a server that answered. An older read without roles
    says nothing."""
    read = _read(tenant, object_type, now).filter(
        ~Q(os_id="windows") | Q(**{f"{_ROLES}__in": ["read", "not_applicable"]})
        | Q(**{f"{_ROLES}__isnull": True}) & ~Q(features=[]))
    if {n.lower() for n in names} & {n.lower() for n in WINDOWS_ROLES}:
        read = read.filter(Q(features=[]) | Q(features__contains=[_ENGLISH]))
    return read


def _asked_ports(tenant, object_type, match, now):
    """Hosts with every one of ``else_ports`` open."""
    column = _HOST[object_type]
    ports = match["else_ports"]
    return _open_ports(tenant, object_type, {"ports": ports, "protocol": "tcp"}, now).order_by(
        ).values(column).annotate(n=Count("port", distinct=True)).filter(
        n=len(ports)).values(column)


def _hosts(tenant, object_type):
    from .engine import _models

    return _models()[object_type].objects.filter(tenant=tenant).annotate(host=F("pk"))


def _with_role(tenant, object_type, match, now):
    column = _HOST[object_type]
    q = Q(pk__in=_read(tenant, object_type, now).filter(
        _role_q(match.get("names") or ["*"])).values(column))
    if match.get("else_ports"):
        # Only where Windows did not say.
        q |= Q(pk__in=_asked_ports(tenant, object_type, match, now)) & ~Q(
            pk__in=_role_facts(tenant, object_type, match["names"], now).filter(
                os_id="windows").values(column))
    return _hosts(tenant, object_type).filter(q)


def _known_roles(tenant, object_type, match, now):
    column = _HOST[object_type]
    known = _role_facts(tenant, object_type, match["names"], now).values(column)
    if not match.get("else_ports"):
        return known
    return known.union(_scanned(tenant, object_type, match["else_ports"], now), all=True)


def _facts(tenant, object_type, hosts, *fields) -> dict:
    from discovery.models import HostOsFact

    column = _HOST[object_type]
    return {row[column]: row for row in HostOsFact.objects.filter(
        tenant=tenant, **{f"{column}__in": list(hosts)}).values(column, *fields)}


def _role_says(tenant, object_type, match, hosts, now) -> dict:
    facts = _facts(tenant, object_type, hosts, "features", "os_id")
    have = {row["host"] for row in _with_role(tenant, object_type, match, now).filter(
        pk__in=list(hosts)).values("host")}
    fits = [re.compile(".*".join(map(re.escape, re.split(r"\*+", n))), re.I)
            for n in match["names"]]
    ports = ", ".join(map(str, match.get("else_ports") or ()))
    out = {}
    for pk in hosts:
        roles = [f for f in (facts.get(pk) or {}).get("features") or []
                 if any(p.fullmatch(f) for p in fits)]
        out[pk] = f"No {' or '.join(match['names'])}" if pk not in have else \
            ", ".join(roles[:SHOWN]) or f"Ports {ports} are open"
    return out


def _role_why(tenant, object_type, match, hosts, now) -> dict:
    facts = _facts(tenant, object_type, hosts, "collected_at", _ROLES, "features")
    fresh = _ids(_read(tenant, object_type, now).values(_HOST[object_type]), hosts)
    out = {}
    for pk in hosts:
        row = facts.get(pk)
        if row is None:
            out[pk] = "Never read"
        elif pk not in fresh:
            out[pk] = f"Last read {_ago(row['collected_at'], now)}"
        elif row["features"]:
            out[pk] = "Its Windows is not in English, so its roles have other names"
        else:
            out[pk] = "The login can't read the roles"
    return out


# ─── the last update ─────────────────────────────────────────────────────────


def _before(match, now):
    return timezone.localtime(now).date() - timedelta(days=match["days"])


def _updated(tenant, object_type, now):
    from discovery.models import HostOsFact

    return HostOsFact.objects.filter(
        _fresh(tenant, "updates_read_at", now), tenant=tenant, last_updated_on__isnull=False,
        **{f"{_HOST[object_type]}__isnull": False})


def _not_updated(tenant, object_type, match, now):
    return _updated(tenant, object_type, now).filter(
        last_updated_on__lt=_before(match, now)).annotate(**_host(object_type))


def _known_updated(tenant, object_type, match, now):
    return _updated(tenant, object_type, now).values(_HOST[object_type])


def _updated_says(tenant, object_type, match, hosts, now) -> dict:
    return {pk: f"Last updated {row['last_updated_on'].isoformat()}"
            for pk, row in _facts(tenant, object_type, hosts, "last_updated_on").items()
            if row["last_updated_on"]}


def _updated_why(tenant, object_type, match, hosts, now) -> dict:
    facts = _facts(tenant, object_type, hosts, "updates_read_at", "last_updated_on")
    return {pk: "Its updates were never read" if not (row := facts.get(pk))
            or row["updates_read_at"] is None
            else f"Its updates were last read {_ago(row['updates_read_at'], now)}"
            if row["last_updated_on"] else "Its updates have no date" for pk in hosts}


_PROTOCOL = Part("protocol", "Protocol", "choice", choices=(("tcp", "TCP"), ("udp", "UDP")))

SUBJECTS: dict[str, Subject] = {s.key: s for s in (
    Subject(
        "package", "Package or program", "is installed", "is not installed",
        (Part("names", "Name", "names"), Part("version", "Version", "version"),
         Part("publisher", "Publisher contains", "text"),
         Part("seen_within", "First seen in the last", "days")),
        _packages, _known_packages, "packages", "installedsoftware", kind="purl_type"),
    Subject(
        "software", "Software", "is installed", "is not installed",
        (Part("names", "Name", "names"), Part("version", "Version", "version"),
         Part("applications", "Application", "ref", ref="application"),
         Part("groups", "Application group", "ref", ref="applicationgroup")),
        _software, _known_software, "software", "installedsoftware", name="app_name",
        version="app_version"),
    Subject(
        "service", "Service", "is there", "is not there",
        (Part("names", "Name", "names"), Part("ports", "Port", "ports"), _PROTOCOL,
         Part("monitored", "Monitored", "bool")),
        _services, _known_services, "services", "service"),
    Subject(
        "port", "Open port", "is open", "is not open",
        (Part("ports", "Port", "ports"), Part("products", "Product", "names"),
         Part("version", "Version", "version"), _PROTOCOL,
         Part("accepted", "Has a service in Danbyte", "bool")),
        _open_ports, _known_ports, "services", "ipaddress", name="product"),
    Subject(
        "windows_role", "Windows role or feature", "is installed", "is not installed",
        (Part("names", "Name", "names"),
         Part("else_ports", "If not read, all open", "ports")),
        _with_role, _known_roles, "packages", "", says=_role_says, why=_role_why),
    Subject(
        "last_update", "Last update", "is older than", "is not older than",
        (Part("days", "Days", "days"),),
        _not_updated, _known_updated, "packages", "", says=_updated_says, why=_updated_why),
)}


# ─── what was found ──────────────────────────────────────────────────────────

#: Rows named per host.
SHOWN = 3


def _day(at) -> str:
    return timezone.localtime(at).date().isoformat()


def _line(subject: Subject, row) -> str:
    if subject.key == "service":
        return str(row)
    if subject.key == "port":
        what = " ".join(filter(None, [row.product or row.service_name, row.version]))
        return f"{row.port}/{row.protocol}" + (f" {what}" if what else "") \
            + f", first seen {_day(row.first_seen)}"
    name, version = getattr(row, subject.name), getattr(row, subject.version)
    text = f"{name} {version}".strip()
    return f"{text}, first seen {_day(row.first_seen)}" if subject.key == "package" else text


def found(tenant, object_type: str, nodes, hosts, now=None, hits=False) -> dict:
    """``{host id: "TeamViewer 15.62, first seen 2026-12-21"}`` for the conditions
    ``nodes`` on ``hosts``: what is there, or what was looked for and is not. ``hits``:
    the hosts fit the rule, so "one of ten programs" only names the ones that are there."""
    now = now or timezone.now()
    out: dict = {pk: [] for pk in hosts}
    missing: dict = {pk: [] for pk in hosts}
    for node in nodes:
        subject, match = SUBJECTS[node["field"]], node["match"]
        # What a condition asks to be there, and is not.
        absent = missing if hits and not node["negated"] else out
        if subject.says:
            for pk, text in subject.says(tenant, object_type, match, hosts, now).items():
                (absent if text.startswith("No ") else out)[pk].append(text)
            continue
        rows = subject.rows(tenant, object_type, match, now).filter(host__in=list(hosts))
        if subject.key == "software":
            rows = rows.select_related("application")
        by_host: dict = {}
        for row in rows.order_by(subject.name, "pk"):
            fits = version_match.fits(
                getattr(row, subject.version), match["version"],
                getattr(row, subject.kind) if subject.kind else "",
            ) if match.get("version") else True
            # A version that can't be compared is named too: it is why nobody knows.
            if fits is not False or not node["negated"]:
                by_host.setdefault(row.host, []).append((fits, row))
        for pk, lines in out.items():
            have = by_host.get(pk, [])
            fitting = [r for fits, r in have if fits]
            if node["negated"] or fitting:
                shown = fitting or [r for _f, r in have]
                lines += [_line(subject, r) for r in shown[:SHOWN]]
                if len(shown) > SHOWN:
                    lines.append(f"{len(shown) - SHOWN} more")
            else:
                absent[pk].append(f"No {subject.describe(match)}"
                             + (f": {', '.join(_line(subject, r) for _f, r in have[:SHOWN])}"
                                if have else ""))
    return {pk: "; ".join(dict.fromkeys(shown)) for pk, lines in out.items()
            if (shown := lines or missing[pk])}


def _ago(at, now) -> str:
    days = (now - at).days
    return "today" if days < 1 else f"{days} {'day' if days == 1 else 'days'} ago"


def why_not(tenant, object_type: str, nodes, hosts, now=None) -> dict:
    """``{host id: "Last read 74 days ago"}``: why ``nodes`` can't be told of
    ``hosts``."""
    from django.db.models import Max

    from discovery.models import HostOsFact, InventoryHostResult

    now, column, hosts = now or timezone.now(), _HOST[object_type], list(hosts)
    here = {"tenant": tenant, f"{column}__in": hosts}
    out: dict = {pk: [] for pk in hosts}
    read = {pk: (at, state) for pk, at, state in HostOsFact.objects.filter(
        **here).values_list(column, "collected_at", _PROGRAMS)}
    scanned, lately = None, set()
    for node in nodes:
        subject, match = SUBJECTS[node["field"]], node["match"]
        have, known, unsure = subject.sets(tenant, object_type, match, now)
        there, known, odd = (_ids(ids, hosts) for ids in (have, known, unsure))
        if subject.why:
            left = [pk for pk in hosts if pk not in there | known]
            for pk, text in subject.why(tenant, object_type, match, left, now).items():
                out[pk].append(text)
            continue
        versions = _odd_versions(subject, tenant, object_type, match, odd - there, now)
        if subject.key in ("service", "port") and scanned is None:
            scanned = dict(InventoryHostResult.objects.filter(
                **here, status="ok", run__kind="service_scan").order_by().values(
                column).annotate(at=Max("finished_at")).values_list(column, "at"))
            lately = _ids(_scanned(tenant, object_type, (), now), hosts)
        for pk in hosts:
            if pk in there or (pk in known and pk not in odd):
                continue
            if pk in versions:
                why = f"The version can't be compared: {versions[pk]}"
            elif subject.key in ("service", "port"):
                at = scanned.get(pk)
                ports = ", ".join(map(str, match.get("ports") or ()))
                why = ("Never scanned" if at is None
                       else f"No discovery profile scans port {ports}" if pk in lately
                       else f"Last scanned {_ago(at, now)}")
            elif pk not in read:
                why = "Never read"
            elif read[pk][1] in ("refused", "failed"):
                why = "The login can't read all programs"
            else:
                why = f"Last read {_ago(read[pk][0], now)}"
            out[pk].append(why)
    return {pk: "; ".join(dict.fromkeys(lines)) for pk, lines in out.items() if lines}


def _ids(query, among) -> set:
    """Which of ``among`` a set of :meth:`Subject.sets` has."""
    return {next(iter(row.values())) for row in query} & set(among)


def _odd_versions(subject, tenant, object_type, match, hosts, now) -> dict:
    """``{host id: "IGSS R2"}`` for hosts with a version that can't be compared."""
    if not hosts or not match.get("version"):
        return {}
    out: dict = {}
    for row in subject.rows(tenant, object_type, match, now).filter(host__in=hosts):
        version = getattr(row, subject.version)
        if version_match.fits(version, match["version"],
                              getattr(row, subject.kind) if subject.kind else "") is None:
            out[row.host] = f"{getattr(row, subject.name)} {version or 'without a version'}".strip()
    return out


def link(object_type: str, pk, nodes) -> str:
    route = {"device": "devices", "virtualmachine": "virtual-machines"}[object_type]
    return f"/{route}/{pk}?tab={SUBJECTS[nodes[0]['field']].tab}"


#: Names or versions the form offers at once.
OFFERED = 50


def there(tenant, hosts: dict, field: str, match: dict, search: str | None = None,
          now=None) -> list[dict]:
    """What the form offers, each with how many hosts have it, most first: the names
    that contain ``search``, or without one the versions of what ``match`` names.
    ``hosts`` is ``{object type: queryset}`` of the ones the asker may view."""
    now = now or timezone.now()
    subject = SUBJECTS[field]
    if field == "windows_role" and search is not None:
        return _roles_there(tenant, hosts, search, now)
    if "version" not in {p.key for p in subject.parts}:
        if search is None or subject.key != "service":
            return []
    column = subject.version if search is None else subject.name
    counts: dict = {}
    for t, visible in hosts.items():
        rows = subject.rows(tenant, t, match, now).filter(
            host__in=visible.order_by().values("pk"))
        if search is not None:
            rows = rows.filter(**{f"{column}__icontains": search}).exclude(**{column: ""})
        for value, n in rows.order_by().values_list(column).annotate(
                n=Count("host", distinct=True)).order_by("-n", column)[:OFFERED]:
            counts[value] = counts.get(value, 0) + n
    return [{"value": v, "hosts": n} for v, n in sorted(
        counts.items(), key=lambda kv: (-kv[1], kv[0]))[:OFFERED]]


def _roles_there(tenant, hosts, search, now) -> list[dict]:
    """The roles the hosts have. There are few different lists of them."""
    counts: Counter = Counter()
    for t, visible in hosts.items():
        column = _HOST[t]
        for features, n in _read(tenant, t, now).filter(
                **{f"{column}__in": visible.order_by().values("pk")}).order_by().values_list(
                "features").annotate(n=Count(column)):
            for name in features or ():
                if search.lower() in name.lower():
                    counts[name] += n
    return [{"value": v, "hosts": n} for v, n in sorted(
        counts.items(), key=lambda kv: (-kv[1], kv[0]))[:OFFERED]]


def subjects_of(ast) -> set[str]:
    """What an expression asks of a host: keys of :data:`SUBJECTS`."""
    from core.expressions import leaves

    return {node["field"] for _path, node in leaves(ast) if node.get("kind") == "has"}


def not_seen(ast, may_view: Callable[[str], bool]) -> list[dict]:
    """The leaves that ask for what somebody may not view: the answer would tell
    them. ``[{path, detail}]``."""
    from core.expressions import leaves

    return [{"path": path, "detail": f"You can't view {SUBJECTS[node['field']].label.lower()}s"
                                     " on hosts, so you can't make a rule on them."}
            for path, node in leaves(ast)
            if node.get("kind") == "has" and not SUBJECTS[node["field"]].visible(may_view)]
