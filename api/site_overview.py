"""Every site on one page: its risk and what it holds.

``GET /api/sites/overview/`` answers the Sites page's Overview
(docs/features/site-overview.md): one row per site, worst risk first. Every
number comes from one grouped query over its rows, so the query count is the
same for three sites and for a thousand.

* **What the reader may view.** Each count is cut by the reader's own grant on
  its type (``rbac.restrict_queryset``). Without view on a type, or at a site
  the grant does not reach, the number is null - never 0 - and the risk is
  worked out without it.
* **Planned is not installed.** Devices, racks and parts whose status carries
  ``is_planned`` (:mod:`api.arrival`) count as arriving only: not as devices,
  space used, stock, coverage, vulnerabilities, alerts, lifecycle or
  compliance.
* **Links.** The lists a number links to count planned equipment too, so each
  metric is also counted as its list does. ``linked`` names the ones where
  both agree; the page leaves the rest unlinked.
* **The working site** does not narrow it: the page compares sites, as the
  Sites list does. ``?site=`` and ``?region=`` do (comma-separated ids, as a
  dashboard's scope): the same rows, only fewer of them.
"""
from __future__ import annotations

import copy
from collections import defaultdict

from django.core.exceptions import EmptyResultSet
from django.db import connections
from django.db.models import Case, Count, Min, Q, Sum, Value, When
from django.db.models.functions import Coalesce
from django.http import QueryDict

from auth_api import rbac, working_site

from .arrival import installed_q, late_q, planned_q

#: Below this share of a site's devices with a known software version, "no
#: CVE" says nothing about the site: without another reason its risk is No
#: data.
MIN_VERSION_COVERAGE_PCT = 50

HIGH, MEDIUM, LOW, NO_DATA = "high", "medium", "low", "no_data"
LEVELS = (HIGH, MEDIUM, LOW, NO_DATA)

#: The alerts page lists this many rows at most (monitoring.views.alerts_view).
ALERT_PAGE = 200


def site_overview(request, tenant) -> dict:
    o = _Overview(request, tenant)
    rows = [o.row(s) for s in o.sites()]
    rows.sort(key=lambda r: (LEVELS.index(r["risk"]["level"]), -(r["fix_first"] or 0),
                             r["name"].casefold(), r["id"]))
    return {
        "count": len(rows),
        "results": rows,
        "vulnerabilities_enabled": o.vulns_on,
        # False: no status offered to devices is marked planned, so devices on
        # their way can't be told from installed ones.
        "planned_devices_marked": o.devices_marked,
        # The statuses of the racks counted, for the Racks link of a site that
        # has planned ones too.
        "installed_rack_statuses": o.rack_statuses,
        "min_version_coverage_pct": MIN_VERSION_COVERAGE_PCT,
    }


def viewable_sites(user, tenant):
    """The sites the working-site switcher offers: those the reader may view,
    cut to the ones their grants reach."""
    from .models import Site

    if working_site.scope(user, tenant) == set():
        # No grant on anything at a site: just the sites themselves.
        return rbac.restrict_queryset(
            Site.objects.filter(tenant=tenant), user, tenant, "site", "view")
    return working_site.choices(user, tenant)


def sees_many_sites(user, tenant) -> bool:
    """The reader has sites to compare: more than one in their overview."""
    return len(viewable_sites(user, tenant).order_by().values_list("pk")[:2]) > 1


def _pct(part, whole) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def _fetch(sql, params, using="default") -> list[tuple]:
    with connections[using].cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def _grouped(rows, keys) -> list[tuple]:
    """``rows`` counted by the columns ``keys``, over them as a derived table:
    what a key is computed from runs once per row."""
    try:
        sql, params = rows.order_by().values_list(*keys).query.sql_with_params()
    except EmptyResultSet:
        return []
    cols = ", ".join(f"c{i}" for i in range(len(keys)))
    return _fetch(f"SELECT {cols}, COUNT(*) FROM ({sql}) s ({cols}) GROUP BY {cols}",
                  params, rows.db)


def _without_query(request):
    """The same request and reader with an empty query string. The lists'
    own scoping helpers read ``?site=`` and the like as their filter, one id
    at a time; here the scope only says which rows come back."""
    inner = copy.copy(request._request)
    inner.GET = QueryDict()
    out = copy.copy(request)
    out._request = inner
    return out


class _Overview:
    def __init__(self, request, tenant):
        self.params = request.query_params
        self.request = _without_query(request)
        self.tenant = tenant
        self.user = request.user
        self.reach: dict[str, object] = {}
        self._statuses()
        self._devices()
        self._racks()
        self._parts()
        self._vulnerabilities()
        self._alerts()
        self._lifecycle()
        self._compliance()
        self._tasks()
        self._address_space()

    # ─── What the reader may view ────────────────────────────────────────

    def can(self, slug) -> bool:
        return rbac.has_action(self.user, self.tenant, slug, "view")

    def visible(self, qs, slug):
        return rbac.restrict_queryset(qs, self.user, self.tenant, slug, "view")

    def reaches(self, site_id, *slugs) -> bool:
        """The reader may view some of the types at this site."""
        for slug in slugs:
            if slug not in self.reach:
                self.reach[slug] = (
                    rbac.site_scope(self.user, self.tenant, slug, "view")
                    if self.can(slug) else set())
            got = self.reach[slug]
            if got is None or site_id in got:
                return True
        return False

    def sites(self):
        from .dashboard_views import _scope_params, scope_site_ids

        qs = viewable_sites(self.user, self.tenant)
        named = scope_site_ids(_scope_params(self.params), self.tenant)
        if named is not None:
            qs = qs.filter(pk__in=named)
        return qs.select_related("region")

    # ─── One grouped read per subject ────────────────────────────────────

    def _statuses(self):
        from .models import Device, Status
        from .status_registry import status_offered

        planned = Status.objects.filter(tenant=self.tenant, is_planned=True)
        self.devices_marked = any(status_offered(s, Device) for s in planned)

    def _devices(self):
        from .models import Device

        self.devices: dict = {}
        if not self.can("device"):
            return
        qs = self.visible(Device.objects.filter(tenant=self.tenant), "device")
        for r in qs.order_by().values("site_id").annotate(
            installed=Count("pk", filter=installed_q()),
            known=Count("pk", filter=installed_q() & ~Q(software_version="")),
            planned=Count("pk", filter=planned_q()),
            late=Count("pk", filter=late_q()),
            first=Min("expected_on", filter=planned_q()),
        ):
            self.devices[r["site_id"]] = r

    def _racks(self):
        from .models import Rack

        self.racks: dict = defaultdict(lambda: {"n": 0, "units": 0, "planned": 0})
        self.space: dict = {}
        self.rack_statuses: list[str] = []
        if not self.can("rack"):
            return
        qs = self.visible(Rack.objects.filter(tenant=self.tenant), "rack")
        statuses = set()
        for r in qs.order_by().values("site_id", "status_id", "status__is_planned").annotate(
                n=Count("pk"), units=Sum("u_height")):
            got = self.racks[r["site_id"]]
            if r["status__is_planned"]:
                got["planned"] += r["n"]
                continue
            got["n"] += r["n"]
            got["units"] += r["units"] or 0
            statuses.add(str(r["status_id"] or "__none__"))
        self.rack_statuses = sorted(statuses)
        try:
            racks, params = qs.order_by().values("pk").query.sql_with_params()
        except EmptyResultSet:
            return
        # Distinct units per rack, as ``capacity.used_units``: ``inst`` those
        # an installed device holds in an installed rack.
        for site_id, used, whole in _fetch(f"""
            SELECT site_id, COUNT(*) FILTER (WHERE inst), COUNT(*) FROM (
              SELECT r.site_id, d.rack_id, u,
                     BOOL_OR(NOT COALESCE(ds.is_planned, false)
                             AND NOT COALESCE(rs.is_planned, false)) AS inst
                FROM api_device d
                JOIN api_rack r ON r.id = d.rack_id
                LEFT JOIN api_devicetype t ON t.id = d.device_type_id
                LEFT JOIN api_status ds ON ds.id = d.status_id
                LEFT JOIN api_status rs ON rs.id = r.status_id
               CROSS JOIN LATERAL generate_series(
                     d.position, d.position + COALESCE(t.u_height, 1) - 1) AS u
               WHERE d.rack_id IN ({racks}) AND d.position IS NOT NULL
                 AND NOT COALESCE(t.exclude_from_utilization, false)
                 AND COALESCE(t.u_height, 1) > 0
               GROUP BY r.site_id, d.rack_id, u
            ) s GROUP BY site_id""", params, qs.db):
            self.space[site_id] = (used, whole)

    def _parts(self):
        from .inventory_list import scoped

        self.parts: dict = {}
        if not (self.can("inventoryitem") or self.can("module")):
            return
        stock = Q(home="stock")
        qs = scoped(self.request, self.tenant, at_working_site=False)
        for r in qs.order_by().values("site_id").annotate(
            stock=Count("pk", filter=stock & installed_q()),
            stock_planned=Count("pk", filter=stock & planned_q()),
            planned=Count("pk", filter=planned_q()),
            late=Count("pk", filter=late_q()),
            first=Min("expected_on", filter=planned_q()),
        ):
            self.parts[r["site_id"]] = r

    def _vulnerabilities(self):
        from vulnerabilities import match_api
        from vulnerabilities.models import (
            VERSION_ONLY,
            VulnerabilityHostStat,
            VulnerabilityMatchGroup,
            VulnerabilitySettings,
        )

        self.cves: dict = {}
        self.vulns_on = VulnerabilitySettings.load().enabled
        if not self.vulns_on or not (self.can("device") or self.can("virtualmachine")):
            return
        counted = {"cves": None, "fix_first": "fix_first", "high": "high"}

        def distinct(extra=None, suffix=""):
            return {
                f"{name}{suffix}": Count("cve_id", distinct=True, filter=(
                    (Q(priority=p) if p else Q(pk__isnull=False)) & (extra or Q())))
                for name, p in counted.items()
            }

        matches = match_api.visible_matches(self.request, self.tenant).filter(
            resolved_at__isnull=True, excepted__isnull=True,
        ).exclude(VERSION_ONLY).annotate(_site=Coalesce("device__site_id", "virtual_machine__site_id"))
        planned = planned_q("device__") | planned_q("virtual_machine__")
        installed = (
            (Q(device__isnull=False) & installed_q("device__"))
            | (Q(virtual_machine__isnull=False) & installed_q("virtual_machine__")))

        if match_api.sees_all(self.request, self.tenant):
            # The rows kept per record and site: they hold every match, so
            # only a reader who sees every match reads them.
            for r in VulnerabilityMatchGroup.objects.filter(
                tenant=self.tenant, excepted=False,
            ).exclude(VERSION_ONLY).values("site_id").annotate(**distinct()):
                self.cves[r["site_id"]] = {**r, **{f"{k}_list": r[k] for k in counted}}
            # They do not say which host: a site with a planned host that has
            # matches is counted from the matches themselves.
            hosts = VulnerabilityHostStat.objects.filter(tenant=self.tenant).filter(planned)
            sites = set(hosts.annotate(
                _site=Coalesce("device__site_id", "virtual_machine__site_id"),
            ).values_list("_site", flat=True)) - {None}
            if sites:
                for site in sites:
                    self.cves.setdefault(site, {f"{k}_list": 0 for k in counted}).update(
                        dict.fromkeys(counted, 0))
                for r in matches.filter(_site__in=sites).filter(installed).order_by().values(
                        "_site").annotate(**distinct()):
                    self.cves[r["_site"]].update({k: r[k] for k in counted})
            return
        for r in matches.order_by().values("_site").annotate(
                **distinct(installed), **distinct(suffix="_list")):
            self.cves[r["_site"]] = r

    def _alerts(self):
        from monitoring.views import _alert_base

        self.alerts: dict = defaultdict(lambda: dict.fromkeys(
            ("n", "critical", "n_list", "critical_list"), 0))
        if not self.can("ipaddress"):
            return
        # What the Alerts page opens on: firing, without those a failure
        # upstream explains. An address without a site is its prefix's; the
        # page's site filter reads the address's own.
        base = _alert_base(self.request, self.tenant).filter(status="firing").exclude(
            notify_state="explained")
        critical = Q(severity="critical")
        installed = Q(target_ip__assigned_device__isnull=True) | installed_q(
            "target_ip__assigned_device__")
        own = Q(target_ip__site__isnull=False)
        for r in base.annotate(
            _site=Coalesce("target_ip__site_id", "target_ip__prefix__site_id"),
        ).order_by().values("_site").annotate(
            n=Count("pk", filter=installed), critical=Count("pk", filter=installed & critical),
            n_list=Count("pk", filter=own), critical_list=Count("pk", filter=own & critical),
        ):
            self.alerts[r["_site"]] = r

    def _lifecycle(self):
        from .lifecycle_list import annotate, scoped

        #: site → {(window, gear): [installed rows, all rows]}
        self.lifecycle: dict = defaultdict(lambda: defaultdict(lambda: [0, 0]))
        if not (self.can("device") or self.can("virtualmachine")):
            return
        qs = annotate(scoped(self.request, self.tenant, at_working_site=False), self.request)
        qs = qs.annotate(lc_planned=Case(
            When(planned_q("device__") | planned_q("virtual_machine__"), then=Value(True)),
            default=Value(False)),
        ).filter(lc_window__in=("past", "d90"))
        for site_id, window, source, planned, n in _grouped(
                qs, ("site_id", "lc_window", "source", "lc_planned")):
            got = self.lifecycle[site_id][window, source in ("hardware", "os")]
            got[1] += n
            if not planned:
                got[0] += n

    def _compliance(self):
        from compliance.api import _view_scope
        from compliance.engine import LIST_CAP, open_by_site
        from compliance.models import ComplianceRule

        self.violations: dict = {}
        self.violations_whole = True
        if not self.can("compliancerule"):
            return
        rules = list(ComplianceRule.objects.filter(
            tenant=self.tenant, enabled=True, severity="critical"))
        if not rules:
            return
        planned = planned_q()
        self.violations, total = open_by_site(
            self.tenant, rules, _view_scope(self.request, self.tenant),
            {"device": planned, "virtualmachine": planned})
        # The Compliance page lists this many at most.
        self.violations_whole = total < LIST_CAP

    def _tasks(self):
        from audit.api import scope_generic_links
        from planning.models import Task, TaskLink
        from planning.viewsets import CLOSED_GROUPS

        self.tasks: dict = {}
        if not self.can("task"):
            return
        tasks = self.visible(Task.objects.filter(tenant=self.tenant), "task").exclude(
            status__semantic_group__in=CLOSED_GROUPS)
        links = scope_generic_links(self.request, TaskLink.objects.filter(
            tenant=self.tenant, object_site_id__isnull=False, task__in=tasks))
        self.tasks = dict(links.order_by().values("object_site_id").annotate(
            n=Count("task_id", distinct=True)).values_list("object_site_id", "n"))

    def _address_space(self):
        from .address_plan import address_space_by_site
        from .models import Prefix

        self.address: dict = {}
        if not self.can("prefix"):
            return
        self.address = address_space_by_site(
            self.visible(Prefix.objects.filter(tenant=self.tenant), "prefix"))

    # ─── A site's row ────────────────────────────────────────────────────

    def row(self, site) -> dict:
        sid = site.pk
        linked: list[str] = []

        def put(name, n, on_list, whole=True):
            """``n``, linked when the list it opens shows the same."""
            if n and whole and n == on_list:
                linked.append(name)
            return n

        sees_devices = self.reaches(sid, "device")
        dev = self.devices.get(sid) or dict.fromkeys(("installed", "known", "planned", "late", "first"), 0)
        devices = put("devices", dev["installed"], dev["installed"]) if sees_devices else None
        coverage = ({"known": dev["known"], "total": dev["installed"]} if sees_devices else None)

        rack = self.racks.get(sid) or {"n": 0, "units": 0, "planned": 0}
        racks = capacity = None
        if self.reaches(sid, "rack"):
            racks = put("racks", rack["n"], rack["n"])
            used, whole = self.space.get(sid, (0, 0))
            capacity = {"used": used, "total": rack["units"], "pct": _pct(used, rack["units"])}
            if rack["n"] and not rack["planned"] and used == whole:
                linked.append("capacity")

        part = self.parts.get(sid) or dict.fromkeys(
            ("stock", "stock_planned", "planned", "late", "first"), 0)
        sees_items = self.reaches(sid, "inventoryitem")
        stock = put("stock", part["stock"], part["stock"]) if sees_items else None
        arriving = {
            "devices": dev["planned"] if sees_devices and (
                self.devices_marked or dev["planned"]) else None,
            "parts": part["planned"] if sees_items or self.reaches(sid, "module") else None,
            "late_devices": dev["late"] if sees_devices else 0,
            "late_parts": part["late"],
            "first_expected_on": min(
                (d for d in (dev["first"] if sees_devices else None, part["first"]) if d),
                default=None),
        }

        sees_hosts = self.reaches(sid, "device", "virtualmachine")
        sees_cves = self.vulns_on and sees_hosts
        cve = self.cves.get(sid) or dict.fromkeys(
            ("cves", "fix_first", "high", "cves_list", "fix_first_list", "high_list"), 0)
        n_cves = put("cves", cve["cves"], cve["cves_list"]) if sees_cves else None
        fix_first = (put("fix_first", cve["fix_first"], cve["fix_first_list"])
                     if sees_cves else None)
        high_cves = put("high_cves", cve["high"], cve["high_list"]) if sees_cves else None

        alerts = critical = None
        if self.reaches(sid, "ipaddress"):
            a = self.alerts[sid]
            alerts = put("alerts", a["n"], a["n_list"], a["n"] <= ALERT_PAGE)
            critical = put("critical_alerts", a["critical"], a["critical_list"],
                           a["critical"] <= ALERT_PAGE)

        ending = past_gear = past_cover = None
        if sees_hosts:
            lc = self.lifecycle[sid]
            soon = [sum(x) for x in zip(lc["d90", True], lc["d90", False], strict=True)]
            ending = put("ending", *soon)
            past_gear = put("past_support", *lc["past", True])
            past_cover = put("past_coverage", *lc["past", False])

        violations = put("violations", *self.violations.get(str(sid), (0, 0)),
                         self.violations_whole)

        reasons = self._reasons(
            fix_first=fix_first, critical_alerts=critical, past_support=past_gear,
            high_cves=high_cves, violations=violations, ending=ending,
            past_coverage=past_cover, capacity=capacity, linked=linked)
        return {
            "id": str(sid),
            "name": site.name,
            "region": ({"id": str(site.region_id), "name": site.region.name}
                       if site.region_id else None),
            "risk": self._risk(reasons, coverage, sees_hosts),
            "cves": n_cves,
            "fix_first": fix_first,
            "devices": devices,
            "devices_planned": dev["planned"] if sees_devices else 0,
            "racks": racks,
            "racks_planned": rack["planned"] if racks is not None else 0,
            "capacity": capacity,
            "arriving": arriving,
            "stock": stock,
            "stock_planned": part["stock_planned"] if sees_items else 0,
            "alerts": alerts,
            "ending": ending,
            "tasks": self.tasks.get(sid, 0) if self.can("task") else None,
            "address_space": self._address_row(sid),
            "coverage": coverage,
            "linked": linked,
        }

    def _address_row(self, sid) -> dict | None:
        """The site's blocks (api.address_plan), or null where the reader
        may view no prefix at the site."""
        if not self.reaches(sid, "prefix"):
            return None
        return self.address.get(sid) or {
            "first": None, "blocks": 0, "family": None, "used_pct": None,
            "roles": [], "unlabelled": False,
        }

    def _reasons(self, *, linked, capacity, **n) -> list[dict]:
        """What makes the site High or Medium, worst first - each from a
        number the reader may view."""
        out = [
            {"code": code, "level": level, "count": n[code], "linked": code in linked}
            for code, level in (
                ("fix_first", HIGH), ("critical_alerts", HIGH), ("past_support", HIGH),
                ("high_cves", MEDIUM), ("violations", MEDIUM), ("ending", MEDIUM),
                ("past_coverage", MEDIUM))
            if n[code]
        ]
        if capacity and capacity["pct"] is not None:
            if capacity["used"] * 100 > capacity["total"] * self._critical():
                out.append({"code": "capacity", "level": MEDIUM, "count": capacity["pct"],
                            "linked": "capacity" in linked})
        return out

    def _critical(self) -> float:
        got = getattr(self, "_critical_pct", None)
        if got is None:
            from core.effective_settings import capacity_thresholds

            got = self._critical_pct = capacity_thresholds(self.tenant)["critical"]
        return got

    def _risk(self, reasons, coverage, sees_hosts) -> dict:
        if reasons:
            level = HIGH if any(r["level"] == HIGH for r in reasons) else MEDIUM
            return {"level": level, "reasons": reasons}
        why = None
        if not sees_hosts or coverage is None:
            why = {"code": "not_visible"}
        elif not self.vulns_on:
            why = {"code": "vulnerabilities_off"}
        elif not coverage["total"]:
            why = {"code": "no_devices"}
        elif coverage["known"] * 100 < coverage["total"] * MIN_VERSION_COVERAGE_PCT:
            why = {"code": "few_versions", "count": coverage["total"] - coverage["known"]}
        if why is None:
            return {"level": LOW, "reasons": []}
        return {"level": NO_DATA, "reasons": [
            {"level": NO_DATA, "count": None, "linked": why["code"] == "few_versions", **why}]}
