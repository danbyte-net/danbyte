"""Rule packs (#580): ready-made rules a tenant may add.

A pack is defined here, in code, and is never seeded: nothing is added until
someone with *add* on compliance rules picks the rules. What they get are
ordinary rules of the tenant, free to edit, switch off or delete.

Each copy remembers what the pack last gave it (``ComplianceRule.pack_state``:
a hash of the pack's rule and the values it came to), as a device type
remembers its model pack (``api.model_pack_update``). When a release changes a
pack's rule, the tenant is offered the change, part by part:

* still what the pack gave: takes the pack's new value;
* edited here: kept, and shown as kept;
* the rule was deleted here: never added back by an update
  (``CompliancePack.added`` holds every rule ever added).

A pack names no status or role, since each tenant has its own. It names
*places* (``compliance.places``), such as the access switches, and the tenant
says what stands there. They are looked up when a rule is added, and again when
the tenant changes its answer (:func:`place_changes`).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from django.db import transaction

from core.expressions import validate as validate_expression

from .models import CONNECTION_CHECKS, CompliancePack, CompliancePlace, ComplianceRule
from .places import GUESS, MISSING, NONE, Place, Places
from .runs import request_run

# ─── building a rule's expressions ───────────────────────────────────────────


def _all(*terms):
    return {"kind": "group", "op": "and", "terms": list(terms)}


def _any(*terms):
    return {"kind": "group", "op": "or", "terms": list(terms)}


def _set(key):
    return {"kind": "empty", "field": key, "negated": True}


def _cmp(key, op, value):
    return {"kind": "cmp", "field": key, "cmp": op, "value": value}


PLACES = (
    Place(
        "active-status", "Active", "The status of what is in use. Rules skip all the rest.",
        "status", ("active",), "No Active status", default_status=True, can_lack=False),
    Place(
        "access-switches", "Access switches",
        "The switches that computers, phones and access points are cabled to.",
        "devicerole", ("access", "edge", "adgang"), "No access switch role",
        but_not=("point", "points", "control"), ask=True, apart=("uplink-switches",)),
    Place(
        "uplink-switches", "Distribution or core switches",
        "The switches that your access switches are cabled up to.",
        "devicerole",
        ("distribution", "distri", "dist", "aggregation", "agg", "core", "kerne"),
        "No distribution or core switch role", ask=True, apart=("access-switches",)),
    Place(
        "loopback-addresses", "Loopback addresses",
        "The IP role of loopbacks. Rules on subnets leave them out.",
        "iprole", ("loopback",), "No loopback role"),
)

#: Filled in per tenant: the rows the tenant has at ``place``. A place it lacks
#: drops an ``optional`` condition.
ACTIVE = {"kind": "place", "field": "status", "cmp": "in", "place": "active-status"}
NO_LOOPBACKS = {"kind": "place", "field": "address_roles", "cmp": "not_in",
                "place": "loopback-addresses", "optional": True}
_ACCESS = {"kind": "place", "field": "role", "cmp": "in", "place": "access-switches"}
#: A subnet hosts live in: no host route and no point-to-point link.
_SUBNET = _cmp("point_to_point", "=", "false")
#: Gear that has a serial number and an address of its own.
_NOT_PASSIVE = _cmp("passive", "=", "false")


@dataclass(frozen=True)
class PackRule:
    key: str
    name: str
    severity: str
    types: tuple[str, ...]
    scope: dict | None
    description: str
    remediation: str
    condition: dict | None = None
    check_type: str = "expression"
    #: Parameters of a computed check (``eol_fail_on``, ...).
    params: dict = field(default_factory=dict)
    #: Ticked when the pack is first shown. One that leans on how a network
    #: is documented is offered unticked, and not as an update.
    suggested: bool = True

    @property
    def places(self) -> list[str]:
        """The keys of the places the rule needs."""
        found: list[str] = []

        def walk(node):
            if isinstance(node, dict):
                if "place" in node and node["place"] not in found:
                    found.append(node["place"])
                for term in node.get("terms") or ():
                    walk(term)

        for part in (self.scope, self.condition, *self.params.values()):
            walk(part)
        return found

    @property
    def spec(self) -> str:
        """A hash of the rule as the pack writes it: another one means the
        pack changed it."""
        body = [self.name, self.severity, self.types, self.scope, self.description,
                self.remediation, self.condition, self.check_type, self.params]
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Pack:
    key: str
    name: str
    description: str
    rules: tuple[PackRule, ...]
    places: tuple[Place, ...] = ()

    def place(self, key: str) -> Place:
        return next(p for p in self.places if p.key == key)

    def rule(self, key: str) -> PackRule | None:
        return next((r for r in self.rules if r.key == key), None)


_BULK = "For many at once, tick them in the list and use **Edit**."

DATA_QUALITY = Pack(
    key="data-quality",
    name="Data quality",
    description="Missing and contradicting data in your inventory.",
    rules=(
        PackRule(
            "device-kev", "No known exploited vulnerabilities", "critical",
            ("device", "virtualmachine"), ACTIVE,
            "Active devices and virtual machines with an open vulnerability that CISA "
            "lists as exploited.",
            "Open the object's **Vulnerabilities** tab. Update its software, or record an "
            "exception with the reason.",
            check_type="vulnerabilities", params={"vuln_fail_on": "kev"},
        ),
        PackRule(
            "device-eol", "Software is not past end of life", "warning",
            ("device", "virtualmachine"), ACTIVE,
            "Active devices and virtual machines whose platform no longer gets security "
            "fixes.",
            "Upgrade to a supported release, then set the new **Platform**.",
            check_type="eol_status", params={"eol_fail_on": "eol"},
        ),
        PackRule(
            "device-support", "Support has not expired", "warning",
            ("device",), ACTIVE,
            "Active devices whose support contract or warranty has ended. A device that "
            "never had either passes.",
            "Renew the contract and update its end date, or add the device to another "
            "contract.",
            check_type="coverage", params={"coverage_fail_on": "lapsed"},
        ),
        PackRule(
            "device-status", "Devices have a status", "warning",
            ("device",), None,
            "Rules for active devices skip a device without a status.",
            f"Set the device's **Status**. {_BULK}",
            condition=_set("status"),
        ),
        PackRule(
            "device-site", "Active devices have a site", "warning",
            ("device",), ACTIVE, "",
            f"Set the device's **Site**. {_BULK}",
            condition=_set("site"),
        ),
        PackRule(
            "device-role", "Active devices have a role", "warning",
            ("device",), ACTIVE, "",
            f"Set the device's **Role**. {_BULK}",
            condition=_set("role"),
        ),
        PackRule(
            "device-type", "Active devices have a device type", "warning",
            ("device",), ACTIVE,
            "The type gives a device its ports, size, photos and lifecycle dates.",
            f"Set the **Device type**. {_BULK}",
            condition=_set("device_type"),
        ),
        PackRule(
            "device-management-ip", "Active devices have a management IP", "warning",
            ("device",),
            _all(ACTIVE, _NOT_PASSIVE, _cmp("stack_member", "=", "false")),
            "A primary or an out-of-band IP. Left out: passive gear, and stack members "
            "other than the master.",
            "Assign an address to one of the device's interfaces, then pick it as "
            "**Primary IP**.",
            condition=_any(_set("primary_ip"), _set("oob_ip")),
        ),
        PackRule(
            "device-serial", "Active devices have a serial number", "info",
            ("device",), _all(ACTIVE, _NOT_PASSIVE),
            "Left out: passive gear such as patch panels, power strips and shelves.",
            "Fill in **Serial number**, or let SNMP discovery read it.",
            condition=_set("serial_number"),
        ),
        PackRule(
            "vm-primary-ip", "Active virtual machines have a primary IP", "info",
            ("virtualmachine",), ACTIVE, "",
            "Assign an address to the virtual machine, then pick it as **Primary IP**.",
            condition=_set("primary_ip"),
        ),
        PackRule(
            "prefix-vlan-site", "VLAN and prefix are at the same site", "warning",
            ("prefix",), _all(ACTIVE, _set("vlan")),
            "Active prefixes at one site whose VLAN belongs to another. A VLAN without a "
            "site passes.",
            "Pick the VLAN of the prefix's own site, or correct the site. A VLAN that "
            "spans sites belongs in a VLAN group and needs no site.",
            condition={"kind": "cmp", "field": "vlan_site", "cmp": "not_in",
                       "values": ["other"]},
        ),
        PackRule(
            "prefix-site", "Subnets with hosts have a site", "info",
            ("prefix",), _all(ACTIVE, _set("addresses"), _SUBNET, NO_LOOPBACKS),
            "Active prefixes with addresses in them. Left out: loopbacks, host routes and "
            "point-to-point links.",
            f"Set the prefix's **Site** or **Location**. {_BULK}",
            condition=_set("site"),
        ),
        PackRule(
            "prefix-gateway", "Subnets with hosts have a gateway", "info",
            ("prefix",),
            _all(ACTIVE, _set("addresses"), _SUBNET, NO_LOOPBACKS,
                 _cmp("auto_gateway", "=", "true")),
            "Active prefixes with addresses in them. The prefix's own gateway, an address "
            "with a gateway role and an FHRP group's virtual IP all count. Left out: "
            "loopbacks, host routes and point-to-point links.",
            "Give the gateway address the **Gateway** role. For a subnet that has none, "
            "turn off **Automatic gateway** on the prefix.",
            condition=_set("gateway"),
        ),
        PackRule(
            "prefix-purpose", "Subnets say what they are for", "info",
            ("prefix",), _all(ACTIVE, _SUBNET, NO_LOOPBACKS),
            "A description, a role or a VLAN is enough.",
            f"Add a **Description**, a **Role** or a **VLAN**. {_BULK}",
            condition=_any(_set("description"), _set("prefix_role"), _set("vlan")),
        ),
        PackRule(
            "switch-uplinks", "Access switches have two uplinks", "warning",
            ("device",), _all(ACTIVE, _ACCESS),
            "Two different distribution or core switches, read from the cables. A stack "
            "counts as one device.",
            "Cable the switch to a second distribution switch, or document the cable that "
            "is there.",
            check_type="uplinks", params={"min_count": 2, "uplink_roles": {"place": "uplink-switches"}},
            suggested=False,
        ),
        PackRule(
            "device-power", "Redundant power supplies are on two feeds", "warning",
            ("device",), _all(ACTIVE, _cmp("dual_supply", "=", "true")),
            "Active devices with two or more power supplies, followed through their PDUs "
            "to the power feeds.",
            "Move a supply to a PDU on the other feed, or document the power cables.",
            check_type="power_feeds", suggested=False,
        ),
    ),
    places=PLACES,
)

PACKS: dict[str, Pack] = {DATA_QUALITY.key: DATA_QUALITY}


# ─── a pack's rule as a tenant's values ──────────────────────────────────────

_PARAMS = {"eol_fail_on": "", "coverage_fail_on": "", "vuln_fail_on": "", "cvss_min": None,
           "vuln_version_only": False,
           "include_software": False, "fail_on_unknown": False, "field": "", "pattern": "",
           "tag": "", "cf_key": "", "min_count": None, "uplink_roles": [],
           "count_members": False,
           "config_has": "", "config_has_not": "", "config_block": "", "config_block_if": "",
           "config_regex": False}

#: The parts of a rule an update decides on one by one. A check and its
#: parameters go together, and so do the types and the scope over them.
UNITS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("name", "Name", ("name",)),
    ("severity", "Severity", ("severity",)),
    ("description", "Description", ("description",)),
    ("remediation", "How to fix", ("remediation",)),
    ("applies", "Applies to", ("object_types", "scope")),
    ("check", "Check", ("check_type", "condition", *_PARAMS)),
)


class CannotAdd(Exception):
    """Why a pack's rule does not fit the tenant."""


class Resolver:
    """Fills in the tenant's rows for the places a pack names."""

    def __init__(self, tenant, pack: Pack, choices: dict | None = None):
        from .fields import Registry

        self.tenant = tenant
        self.pack = pack
        self.registry = Registry(tenant)
        self.places = Places(tenant, choices)

    def _ids(self, key: str, types) -> list[str]:
        place = self.pack.place(key)
        state, ids = self.places.state(place, types)
        if state == NONE:
            raise CannotAdd(f"You don't have {place.name.lower()}")
        if not ids or state == GUESS and place.ask:
            raise CannotAdd(place.missing)
        return ids

    def _expr(self, node, types):
        if node is None:
            return None
        if node["kind"] == "group":
            terms = [t for t in (self._expr(t, types) for t in node["terms"]) if t is not None]
            return {**node, "terms": terms} if terms else None
        if node["kind"] != "place":
            return node
        try:
            found = self._ids(node["place"], types)
        except CannotAdd:
            if node.get("optional"):
                return None
            raise
        return {"kind": "cmp", "field": node["field"], "cmp": node["cmp"], "values": found}

    def open_places(self, spec: PackRule) -> list[str]:
        """The places of a rule the user still has to say something about."""
        return [k for k in spec.places if self.pack.place(k).ask
                and self.places.state(self.pack.place(k), spec.types)[0] in (GUESS, MISSING)]

    def values(self, spec: PackRule) -> dict:
        """The rule's fields for this tenant; :class:`CannotAdd` when it has
        no row the rule cannot do without."""
        types = list(spec.types)
        field_for = self.registry.field_for(types)
        params = {**_PARAMS, **spec.params}
        for name, value in params.items():
            if isinstance(value, dict):
                params[name] = self._ids(value["place"], types)
        return {
            "name": spec.name, "description": spec.description,
            "remediation": spec.remediation, "severity": spec.severity,
            "object_types": types,
            "scope": validate_expression(self._expr(spec.scope, types), field_for),
            "check_type": spec.check_type,
            "condition": validate_expression(self._expr(spec.condition, types), field_for),
            **params,
        }


# ─── what was edited, and what an update would change ───────────────────────


def _norm(value):
    """A value as an edit compares it: an expression without the groups of
    one that the builder adds or drops, and lists of ids in any order."""
    if isinstance(value, dict) and value.get("kind") == "group":
        terms = [_norm(t) for t in value.get("terms") or ()]
        return terms[0] if len(terms) == 1 else {**value, "terms": terms}
    if isinstance(value, dict) and isinstance(value.get("values"), list):
        return {**value, "values": sorted(value["values"])}
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return sorted(value)
    return value


def _unit(source, fields) -> list:
    """The values of ``fields``. A field an older snapshot lacks had its
    default then."""
    if isinstance(source, dict):
        return [_norm(source.get(f, _PARAMS.get(f))) for f in fields]
    return [_norm(getattr(source, f)) for f in fields]


def edited_units(rule) -> list[str]:
    """The labels of the parts of ``rule`` that differ from what its pack
    last gave it."""
    given = (rule.pack_state or {}).get("values") or {}
    return [
        label for _key, label, fields in UNITS
        if fields[0] in given and _unit(rule, fields) != _unit(given, fields)
    ]


def rule_pack(rule) -> dict | None:
    """The pack line on a rule: which pack, and what was edited since."""
    pack = PACKS.get(rule.pack)
    if pack is None:
        return None
    return {"key": pack.key, "name": pack.name, "edited": edited_units(rule)}


def pending(rule, spec: PackRule, resolver: Resolver) -> dict | None:
    """What an update would do to ``rule``: ``{"take": [unit keys], "keep":
    [unit keys], "values": the pack's new values}``, or None when the pack's
    rule is the one it already gave."""
    state = rule.pack_state or {}
    if state.get("spec") == spec.spec:
        return None
    given = state.get("values") or {}
    try:
        new = resolver.values(spec)
    except CannotAdd:
        return None
    take, keep = [], []
    for key, _label, fields in UNITS:
        want, have = _unit(new, fields), _unit(rule, fields)
        if want == have:
            continue
        if fields[0] in given:
            was = _unit(given, fields)
            if want == was:
                continue  # edited here, and not what this update is about
            (take if have == was else keep).append(key)
        else:
            keep.append(key)
    if "applies" in keep and "check" in take or "check" in keep and "applies" in take:
        # Half of each may not fit together: a condition on a field the
        # rule's types lack.
        merged = {f: new[f] for k, _l, fs in UNITS if k in take for f in fs}
        if not _fits(rule, merged, resolver):
            keep += [k for k in take if k in ("applies", "check")]
            take = [k for k in take if k not in ("applies", "check")]
    return {"take": take, "keep": keep, "values": new}


def _fits(rule, merged: dict, resolver: Resolver) -> bool:
    from core.expressions import ExpressionError

    get = lambda f: merged.get(f, getattr(rule, f))  # noqa: E731
    try:
        for ast in (get("scope"), get("condition")):
            validate_expression(ast, resolver.registry.field_for(list(get("object_types"))))
    except ExpressionError:
        return False
    return True


# ─── the tenant's side of a pack ─────────────────────────────────────────────


@dataclass
class Entry:
    """One rule of a pack as the tenant has it."""

    spec: PackRule
    #: new - never offered; skipped - offered and left out; added; removed -
    #: added once and deleted here.
    state: str
    rule: ComplianceRule | None = None
    update: dict | None = None


def entries(tenant, pack: Pack, resolver: Resolver | None = None) -> list[Entry]:
    resolver = resolver or Resolver(tenant, pack)
    record = CompliancePack.objects.filter(tenant=tenant, pack=pack.key).first()
    rules = {r.pack_rule: r
             for r in ComplianceRule.objects.filter(tenant=tenant, pack=pack.key)}
    learn(pack, rules.values(), resolver)
    offered = set(record.offered) if record else set()
    added = set(record.added) if record else set()
    out = []
    for spec in pack.rules:
        rule = rules.get(spec.key)
        if rule is not None:
            out.append(Entry(spec, "added", rule, pending(rule, spec, resolver)))
        else:
            out.append(Entry(spec, "removed" if spec.key in added
                             else "skipped" if spec.key in offered else "new"))
    return out


def learn(pack: Pack, rules, resolver: Resolver) -> None:
    """Take what the added rules say for a place the tenant was never asked
    about: their roles were found by slug before."""
    for rule in rules:
        spec = pack.rule(rule.pack_rule)
        given = (rule.pack_state or {}).get("values") or {}
        for key in spec.places if spec is not None else ():
            if pack.place(key).ask and key not in resolver.places.used:
                ids = _said(spec, given, key)
                if ids:
                    resolver.places.used[key] = ids


def _said(spec: PackRule, given: dict, key: str) -> list[str]:
    """The ids ``given`` has where ``spec`` names the place ``key``."""
    for name, value in spec.params.items():
        if isinstance(value, dict) and value.get("place") == key:
            return list(given.get(name) or ())

    def leaves(node):
        if node:
            yield from ([node] if node.get("kind") != "group" else
                        (x for t in node.get("terms") or () for x in leaves(t)))

    for part in ("scope", "condition"):
        for node in leaves(getattr(spec, part)):
            if node.get("place") == key:
                for have in leaves(given.get(part)):
                    if have.get("field") == node["field"] and have.get("cmp") == node["cmp"]:
                        return list(have.get("values") or ())
    return []


def place_changes(tenant, choices: dict) -> list[dict]:
    """What ``choices`` (``{place key: {"ids", "none"}}``) would do to the
    rules already added: ``[{"rule", "values", "kept", "reason"}]``.

    A part still as the pack gave it takes the new rows. One that was edited is
    kept, and so is a rule whose place is now empty: nothing could stand
    there, and deleting a rule is the user's to do."""
    out = []
    for pack in PACKS.values():
        rules = [r for r in ComplianceRule.objects.filter(tenant=tenant, pack=pack.key)
                 if pack.rule(r.pack_rule) is not None
                 and set(choices) & set(pack.rule(r.pack_rule).places)]
        if not rules:
            continue
        now, then = Resolver(tenant, pack), Resolver(tenant, pack, choices)
        for resolver in (now, then):
            learn(pack, rules, resolver)
        for rule in sorted(rules, key=lambda r: r.name):
            spec = pack.rule(rule.pack_rule)
            given = (rule.pack_state or {}).get("values") or {}
            try:
                new = then.values(spec)
            except CannotAdd as exc:
                out.append({"rule": rule, "values": {}, "kept": [], "reason": str(exc)})
                continue
            try:
                old = now.values(spec)
            except CannotAdd:
                old = None  # a chosen row was deleted: the rule is broken
            values, kept = {}, []
            for key, label, fields in UNITS:
                want, have = _unit(new, fields), _unit(rule, fields)
                if key not in ("applies", "check") or want == have or (
                        old is not None and want == _unit(old, fields)):
                    continue
                if have == _unit(given, fields):
                    values |= {f: new[f] for f in fields}
                else:
                    kept.append(label)
            if values or kept:
                out.append({"rule": rule, "values": values, "kept": kept, "reason": ""})
    return out


def apply_places(tenant, choices: dict) -> list[dict]:
    """Keep ``choices`` and bring the rules along (:func:`place_changes`)."""
    with transaction.atomic():
        changes = place_changes(tenant, choices)
        for key, choice in choices.items():
            CompliancePlace.objects.get_or_create(tenant=tenant, place=key)
            row = CompliancePlace.objects.select_for_update().get(tenant=tenant, place=key)
            row.chosen, row.none = list(choice["ids"]), choice["none"]
            row.save()
        for c in changes:
            rule = c["rule"]
            if not c["values"]:
                continue
            for name, value in c["values"].items():
                setattr(rule, name, value)
            state = rule.pack_state
            rule.pack_state = {**state, "values": {**state["values"], **c["values"]}}
            rule.save()
    if any(c["values"] and c["rule"].check_type in CONNECTION_CHECKS for c in changes):
        request_run(tenant.pk)
    return changes


def updates_in(found: list[Entry]) -> int:
    """How many rules of a pack the tenant uses have something new: changed
    since they were added, or new in the pack. None for a pack not in use."""
    if all(e.state == "new" for e in found):
        return 0
    return sum(1 for e in found if (e.state == "new" and e.spec.suggested) or (
        e.update is not None and (e.update["take"] or e.update["keep"])))


def apply(tenant, pack: Pack, add: list[str], update: bool) -> dict:
    """Add the rules in ``add`` and, with ``update``, bring the ones already
    here in line. Rules already added are left alone by ``add``. Every write
    is an ordinary save, so the change log has it. Returns ``{"added": n,
    "updated": n, "kept": n, "skipped": [{key, reason}]}``."""
    resolver = Resolver(tenant, pack)
    connected = False
    result = {"added": 0, "updated": 0, "kept": 0, "skipped": []}
    with transaction.atomic():
        CompliancePack.objects.get_or_create(tenant=tenant, pack=pack.key)
        # One writer at a time per tenant and pack.
        record = CompliancePack.objects.select_for_update().get(tenant=tenant, pack=pack.key)
        have = {e.spec.key: e for e in entries(tenant, pack, resolver)}
        added = [k for k in record.added]
        for spec in pack.rules:
            entry = have[spec.key]
            if entry.rule is not None:
                if spec.key not in added:
                    added.append(spec.key)
                if update and entry.update is not None:
                    _update(entry)
                    result["updated"] += bool(entry.update["take"])
                    result["kept"] += len(entry.update["keep"])
                continue
            if spec.key not in add:
                continue
            try:
                values = resolver.values(spec)
            except CannotAdd as exc:
                result["skipped"].append({"key": spec.key, "reason": str(exc)})
                continue
            ComplianceRule.objects.create(
                tenant=tenant, pack=pack.key, pack_rule=spec.key,
                pack_state={"spec": spec.spec, "values": values}, **values)
            result["added"] += 1
            connected = connected or spec.check_type in CONNECTION_CHECKS
            if spec.key not in added:
                added.append(spec.key)
        # Seen now, whether picked or left out. Rules from an older release
        # stay listed.
        offered = record.offered + [r.key for r in pack.rules if r.key not in record.offered]
        if offered != record.offered or added != record.added:
            record.offered, record.added = offered, added
            record.save()
    if connected or (update and result["updated"]):
        request_run(tenant.pk)
    return result


def _update(entry: Entry) -> None:
    rule, new = entry.rule, entry.update["values"]
    for key, _label, fields in UNITS:
        if key in entry.update["take"]:
            for f in fields:
                setattr(rule, f, new[f])
    rule.pack_state = {"spec": entry.spec.spec, "values": new}
    before = set(ComplianceRule.objects.values_list("object_types", flat=True).get(pk=rule.pk))
    rule.save()
    gone = before - set(rule.types)
    if gone:
        rule.triage.filter(object_type__in=gone).delete()
