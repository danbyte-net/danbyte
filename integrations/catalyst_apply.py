"""Accepting a Catalyst Center proposal: the only code here that changes the
inventory.

A person's accept re-checks their rights and scope on the objects as they are
now; Automatic runs the same code without a person. Either way the proposal's
row is locked first, so accepting it twice changes things once, and nothing is
written over a value that moved since it was shown.
"""
from __future__ import annotations

from django.db import IntegrityError, transaction
from rest_framework import serializers

from api.models import (
    Device,
    DeviceRole,
    DeviceType,
    Interface,
    ModuleBay,
    ModuleInstallConflict,
    ModuleRemovalUnconfirmed,
    Site,
    Status,
    VirtualChassis,
    install_module_report,
    materialize_device_components,
    reinstall_module,
    sync_positional_interface_names,
    uninstall_module,
)
from api.module_fit import align_ports, bay_names
from api.status_registry import resolve_status
from audit.context import cause
from auth_api import rbac

from .catalyst_fields import (
    DEVICE_COLUMNS,
    KEEP,
    PORT_COLUMNS,
    TAKE,
    compare,
    digest,
    needs_choice,
    port_changes,
    port_key,
    version_fields,
    version_of,
    without_kept,
)
from .catalyst_modules import Modules, picked
from .catalyst_plan import KEPT_WHEN_CONTESTED
from .models import CatalystChange, CatalystConnection, CatalystLink, CatalystSiteMap
from .servicenow_apply import (  # the same rules for every import
    Gone,
    Moved,
    NeedsChoice,
    Refused,
    _address_row,
    _first_error,
    _free_name,
    _require,
    _still,
)

__all__ = ["Gone", "Moved", "NeedsChoice", "Refused", "accept", "ignore", "pick", "restore"]

C = CatalystChange
CAUSE = "Catalyst Center sync"
DANBYTE, CATALYST = "danbyte", "catalyst"


def missing_status(tenant) -> dict | None:
    """The status proposed for a device the controller no longer has."""
    found = resolve_status(tenant, "offline", "device")
    if found is None or found.slug != "offline" or "device" not in (found.available_to or []):
        return None
    return {"id": str(found.pk), "name": found.name, "color": found.color}


# ─── Both sides, now ─────────────────────────────────────────────────────────


def link_of(change) -> CatalystLink | None:
    """The link the record has. Its key may be an older serial number."""
    links = CatalystLink.objects.filter(connection_id=change.connection_id)
    found = links.filter(key=change.key).first()
    if found is None and (pk := (change.detail or {}).get("link")):
        found = links.filter(pk=pk).first()
    return found


def live_entries(change, rules: dict, modules: Modules | None = None) -> list[dict]:
    """The proposal's differences against the device as it is now."""
    row = Device.objects.filter(pk=change.device_id, tenant_id=change.tenant_id).values(
        *DEVICE_COLUMNS).first()
    if row is None:
        return []
    linking, detail = change.kind == C.LINK, change.detail or {}
    ports = detail.get("ports")
    have = list(Interface.objects.filter(device=row["id"]).values(
        *PORT_COLUMNS)) if ports else []
    link = link_of(change)
    entries = compare(
        detail.get("values") or {}, row, rules, have=have, ports=ports, linking=linking,
        modules=module_entries(change, row, rules, link, modules or Modules(change.connection)))
    if linking:
        return entries
    return without_kept(entries, (link.kept if link else None) or {})


def shown_version(change, entries=None) -> str:
    """What an accept must name: it differs once anything shown has changed."""
    if change.kind in (C.LINK, C.UPDATE):
        shown = (change.detail or {}).get("entries") or [] if entries is None else entries
        return digest([change.kind, str(change.device_id), version_of(shown)])
    return digest([change.kind, change.fingerprint, str(change.site_id or "")])


def module_entries(change, row, rules: dict, link, modules: Modules) -> list[dict]:
    """The proposal's modules against the device's bays as they are now."""
    detail = change.detail or {}
    if not change.connection.read_modules:
        return []
    return modules.entries(
        row["device_type_id"], modules.installed([row["id"]]).get(row["id"]),
        rules.get("modules", KEEP), left=(link.kept or {}).get("bays_left") if link else None,
        position=row["vc_position"], **module_facts(detail))


def module_facts(detail: dict) -> dict:
    """What :meth:`Modules.offers` needs from a proposal."""
    return {"model": (detail.get("info") or {}).get("model", ""),
            "member": (detail.get("stack") or {}).get("member", 0),
            "parts": detail.get("parts") or [], "ports": detail.get("ports") or []}


def rules_of(conn) -> dict:
    return dict(conn.field_maps.values_list("field", "rule"))


def refresh(change, rules: dict) -> None:
    """Store the differences as they are now on a ``link`` or ``update`` row."""
    if change.kind not in (C.LINK, C.UPDATE):
        return
    entries = live_entries(change, rules)
    if entries != (change.detail or {}).get("entries"):
        change.detail = {**change.detail, "entries": entries}
        change.needs_choice = needs_choice(entries)
        C.objects.filter(pk=change.pk).update(
            detail=change.detail, needs_choice=change.needs_choice)


# ─── Accept ──────────────────────────────────────────────────────────────────


class _Accept:
    def __init__(self, tenant, user, request, shown, choices, picks, bays=None, single=False,
                 modules=None):
        self.tenant, self.user, self.request = tenant, user, request
        self.shown, self.choices, self.picks = shown, choices, picks
        #: ``{device type id: {bay: module type id or ""}}``, or for a single
        #: device ``{bay: …}``; None when nobody was asked about modules.
        self.bays, self.single, self.modules = bays, single, modules

    def picks_for(self, type_id) -> dict | None:
        if self.bays is None or self.single:
            return self.bays
        return self.bays.get(str(type_id)) or {}

    def check_version(self, change, entries=None) -> None:
        expected = self.shown or shown_version(change)
        if shown_version(change, entries) != expected:
            raise Moved("The values changed meanwhile. Check them again.")

    def may(self, slug: str, action: str) -> bool:
        return self.user is None or rbac.has_action(self.user, self.tenant, slug, action)

    @property
    def context(self) -> dict:
        return {"request": self.request}


def accept(change_id, *, tenant, user=None, request=None, shown=None, choices=None,
           picks=None, bays=None, single=False, modules=None) -> str:
    """Apply one proposal; a sentence for the operator.

    ``shown`` is the :func:`shown_version` the person looked at. Without it
    (bulk, Automatic) the proposal must still be as the last run stored it and
    must need no choice. ``choices`` maps a field to ``danbyte`` or
    ``catalyst``; ``picks`` may name ``site``, ``role`` and ``device_type``
    for a new device, and ``status`` for a missing one. ``bays`` says which
    module goes in which bay (``catalyst_modules.picked``); ``modules`` is a
    :class:`Modules` to share between the rows of a batch."""
    try:
        with cause(CAUSE), transaction.atomic():
            rows = C.objects.select_for_update(of=("self",)).filter(pk=change_id, tenant=tenant)
            if user is not None:
                rows = rbac.restrict_queryset(rows, user, tenant, "catalystchange", "change")
            change = rows.select_related("connection__tenant", "connection__vrf").first()
            if change is None:
                raise Gone("This change was already handled.")
            if change.ignored:
                raise Refused("This change is ignored. Restore it first.")
            return _HANDLERS[change.kind](
                change, _Accept(
                    tenant, user, request, shown, choices or {}, picks, bays, single, modules))
    except Moved:
        with transaction.atomic():
            change = C.objects.select_for_update(of=("self",)).filter(
                pk=change_id).select_related("connection").first()
            if change is not None:
                refresh(change, rules_of(change.connection))
        raise
    except serializers.ValidationError as exc:
        raise Refused(_first_error(exc.detail)) from None
    except IntegrityError:
        raise Refused("Another object took this name or place meanwhile.") from None


def _site(change, how: _Accept) -> str:
    how.check_version(change)
    spot = CatalystSiteMap.objects.select_for_update().filter(
        connection=change.connection, ext_id=change.ext_id, create=True).first()
    if spot is None:
        raise Gone("This building is no longer set to become a site.")
    site = spot.site
    if site is not None:
        done = f"{site.name} is there already."
    else:
        # By name first: somebody may have made the site since.
        site = Site.objects.filter(tenant=how.tenant, name__iexact=change.name).first()
        if site is not None:
            _require(how.user, how.tenant, "site", "view", site,
                     "A site with this name exists, but you may not see it.")
            done = f"{site.name} linked."
        else:
            if not how.may("site", "add"):
                raise Refused("You may not add sites.")
            site = Site.objects.create(tenant=how.tenant, name=change.name,
                                       location=(change.detail.get("address") or "")[:255])
            _require(how.user, how.tenant, "site", "add", site,
                     "The site would be outside your permission scope.")
            done = f"{site.name} added."
        spot.site = site
        spot.save()
    C.objects.filter(connection=change.connection, kind__in=(C.NEW, C.AMBIGUOUS), site=None,
                     detail__waits_for=change.ext_id).update(site=site)
    change.delete()
    return done


def _new(change, how: _Accept) -> str:
    from api.serializers import DeviceSerializer

    how.check_version(change)
    detail, tenant, picks = change.detail, how.tenant, how.picks
    values = detail.get("values") or {}
    if picks is None and change.site_id is None and not detail.get("waits_for"):
        raise NeedsChoice("No site is known for this device. Open it and choose one.")
    picks = picks or {}
    site_id = picks["site"] if "site" in picks else change.site_id
    if site_id is None and detail.get("waits_for") and "site" not in picks:
        raise Refused(f"Accept the site {detail.get('waits_for_name') or ''} first.")
    if not how.may("device", "add"):
        raise Refused("You may not add devices.")
    name = values["name"]["value"]
    _free_name(tenant, name)
    status = resolve_status(tenant, "active", "device")

    def pick(field, model):
        if field in picks:
            return picks[field]
        return _still(model, tenant, (values.get(field) or {}).get("value"))

    ser = DeviceSerializer(data={
        "name": name, "site_id": site_id,
        "device_type_id": pick("device_type", DeviceType), "role_id": pick("role", DeviceRole),
        "status_id": status.pk if status else None,
        "serial_number": (values.get("serial_number") or {}).get("value", ""),
    }, context=how.context)
    ser.is_valid(raise_exception=True)
    # In one save with its address, version and stack: one change-log entry.
    extra = _version((values.get("software_version") or {}).get("value"))
    address = None
    if "primary_ip" in values:
        address = _address_row(change.connection, values["primary_ip"]["value"], None, how)
        extra["primary_ip"] = address
    chassis = None
    if detail.get("stack"):
        chassis = _chassis(change, None, how)
        extra.update(virtual_chassis=chassis, vc_position=detail["stack"]["member"],
                     vc_priority=detail["stack"].get("priority"))
    device = ser.save(tenant=tenant, **extra)
    materialize_device_components(device)
    if address is not None:
        address.assigned_device = device
        address.save()
        _require(how.user, tenant, "ipaddress", "change", address,
                 "The address is outside your permission scope.")
    _require(how.user, tenant, "device", "add", device,
             "The device would be outside your permission scope.")
    _lead(chassis, device, detail)
    # Before the ports: the ones a module brings are then filled in, not made.
    notes, _left = _put_modules(change, device, how)
    if detail.get("ports"):
        if how.may("interface", "add"):
            _put_ports(device, detail["ports"], TAKE, quiet=True)
        else:
            notes.append("Interfaces skipped: you may not add interfaces.")
    _store_link(change, device, "created", {})
    change.delete()
    return " ".join([f"{device.name} added.", *notes])


def _version(value, row: dict | None = None) -> dict:
    """The device fields for a software version, by the shared rules."""
    if not value:
        return {}
    return version_fields(row or {
        "software_version": "", "software_version_source": "",
        "software_version_seen_at": None}, value)


def _device(change, how: _Accept) -> str:
    from api.serializers import DeviceSerializer

    tenant, detail = how.tenant, change.detail or {}
    device = Device.objects.select_for_update(of=("self",)).filter(
        pk=change.device_id, tenant=tenant).first()
    if device is None:
        raise Gone("The device no longer exists.")
    _require(how.user, tenant, "device", "change", device, "You may not change this device.")
    rules = rules_of(change.connection)
    how.modules = how.modules or Modules(change.connection)
    entries = live_entries(change, rules, how.modules)
    how.check_version(change, entries)
    by_field = {e["field"]: e for e in entries}
    for name, value in how.choices.items():
        if name not in by_field or by_field[name]["mode"] != "choose":
            raise Refused(f"There is nothing to choose for {name}.")
        if value not in (DANBYTE, CATALYST):
            raise Refused("Choose danbyte or catalyst.")
    open_choice = [e["label"] for e in entries
                   if e.get("required") and e["field"] not in how.choices]
    if open_choice:
        raise NeedsChoice(f"Choose a value first: {', '.join(open_choice)}.")

    take, kept = {}, {}
    for e in entries:
        if e["mode"] != "choose" or how.choices.get(e["field"]) == CATALYST:
            take[e["field"]] = e["catalyst"]["value"]
        elif e["field"] in how.choices or e.get("required"):
            kept[e["field"]] = e["catalyst"].get("raw", "")
    fields = {f: v for f, v in take.items()
              if f not in ("interfaces", "modules", "module_swap")}
    if fields:
        device = _put_fields(change, device, fields, how, DeviceSerializer)
    notes: list[str] = []
    if "module_swap" in take:
        notes += _swap_modules(change, device, how)
    if "modules" in take:
        more, left = _put_modules(change, device, how)
        notes += more
        if left:
            kept["bays_left"] = left
    # A kept interface choice still leaves the blanks and the new ports alone:
    # the person said Danbyte's side is right.
    if "interfaces" in take:
        for action in ("add", "change"):
            if not how.may("interface", action):
                raise Refused(f"You may not {action} interfaces.")
        over = by_field["interfaces"]["mode"] in ("set", "choose")
        _put_ports(device, detail.get("ports") or [], TAKE if over else KEEP)
    _store_link(change, device, detail.get("matched_by") or "", kept)
    change.delete()
    done = "updated." if take else "linked." if change.kind == C.LINK else "kept."
    return " ".join([f"{device.name} {done}", *notes])


def _put_fields(change, device, fields: dict, how: _Accept, serializer):
    tenant, detail = how.tenant, change.detail or {}
    if "name" in fields:
        _free_name(tenant, fields["name"], device.pk)
    data = {f"{f}_id" if f in ("site", "device_type", "role", "primary_ip") else f: v
            for f, v in fields.items() if f not in ("software_version", "stack")}
    if "primary_ip" in fields:
        address = _address_row(change.connection, fields["primary_ip"], device, how)
        if address.assigned_device_id != device.pk:
            address.assigned_device = device
            address.save()
        data["primary_ip_id"] = address.pk
    extra: dict = {}
    if "software_version" in fields:
        extra.update(_version(fields["software_version"], {
            f: getattr(device, f) for f in (
                "software_version", "software_version_source", "software_version_seen_at")}))
    old = (device.virtual_chassis_id is not None,
           device.vc_position if device.virtual_chassis_id else None)
    chassis = None
    if "stack" in fields and detail.get("stack"):
        chassis = _chassis(change, device, how)
        extra.update(virtual_chassis=chassis, vc_position=detail["stack"]["member"])
        if device.vc_priority is None:
            extra["vc_priority"] = detail["stack"].get("priority")
    ser = serializer(device, data=data, partial=True, context=how.context)
    ser.is_valid(raise_exception=True)
    device = ser.save(**extra)
    new = (device.virtual_chassis_id is not None,
           device.vc_position if device.virtual_chassis_id else None)
    if old != new:
        # Port names carry the member number: they follow, as on the form.
        sync_positional_interface_names(device, old[1], new[1])
    _lead(chassis, device, detail)
    _require(how.user, tenant, "device", "change", device,
             "The device would move outside your permission scope.")
    return device


# ─── Stacks ──────────────────────────────────────────────────────────────────


def _chassis(change, device, how: _Accept) -> VirtualChassis:
    """The stack the record's hardware is in: the one its other members are
    in already, else one made with the controller's name."""
    stack, tenant = change.detail["stack"], how.tenant
    ids = list(CatalystLink.objects.filter(
        connection_id=change.connection_id, ext_id=change.ext_id,
        device__virtual_chassis__isnull=False,
    ).exclude(key=change.key).values_list("device__virtual_chassis_id", flat=True).distinct()[:2])
    chassis = VirtualChassis.objects.select_for_update(of=("self",)).filter(
        pk=ids[0], tenant=tenant).first() if ids else None
    if chassis is None and device is not None and device.virtual_chassis_id:
        chassis = VirtualChassis.objects.select_for_update(of=("self",)).filter(
            pk=device.virtual_chassis_id, tenant=tenant).first()
    if chassis is None:
        name = (stack.get("name") or change.name)[:128]
        chassis = VirtualChassis.objects.select_for_update(of=("self",)).filter(
            tenant=tenant, name=name).first()
        if chassis is not None and chassis.members.exists():
            raise Refused(f"Another stack is named {name}. Rename it, or put this device in it.")
        if chassis is None:
            if not how.may("virtualchassis", "add"):
                raise Refused("You may not add virtual chassis.")
            return VirtualChassis.objects.create(tenant=tenant, name=name)
    _require(how.user, tenant, "virtualchassis", "change", chassis,
             f"You may not change the stack {chassis.name}.")
    holder = chassis.members.filter(vc_position=stack["member"]).exclude(
        pk=device.pk if device else None).first()
    if holder is not None:
        raise Refused(f"Member {stack['member']} of {chassis.name} is another device already.")
    return chassis


def _lead(chassis, device, detail: dict) -> None:
    """The active member leads a stack that has nobody set."""
    if chassis is not None and detail["stack"].get("master") and chassis.master_id is None:
        chassis.master = device
        chassis.save()


# ─── Interfaces ──────────────────────────────────────────────────────────────


def _port_type(name: str) -> str:
    """Only for what is not on the faceplate; a real port's media type is the
    device type's to say."""
    key = port_key(name)
    if key.startswith("port-channel"):
        return "lag"
    if key.startswith(("vlan", "loopback", "tunnel", "bdi", "nve")):
        return "virtual"
    return ""


def _put_ports(device, ports: list[dict], rule: str, *, quiet: bool = False) -> None:
    """Add the ports the device lacks and put the values on the others.
    ``quiet`` for a device just made: its ports are part of making it, as the
    ones from its type are, and get no change-log entries of their own."""
    rows = list(device.interfaces.all())
    have = [{c: getattr(r, c) for c in PORT_COLUMNS} for r in rows]
    changes = port_changes(have, ports, rule)
    by_id = {str(r.pk): r for r in rows}
    new = []
    for p in changes["add"]:
        kind = _port_type(p["n"])
        new.append(Interface(
            device=device, name=p["n"], marker_key=p["n"], type=kind,
            virtual=bool(kind or p.get("v")), enabled=p.get("e", True),
            description=p.get("d", ""), mac_address=p.get("m", ""), mtu=p.get("u")))
    changed = []
    for c in changes["set"]:
        row = by_id[c["id"]]
        for field, value in c["fields"].items():
            setattr(row, field, value)
        changed.append(row)
    if quiet:
        Interface.objects.bulk_create(new)
        Interface.objects.bulk_update(
            changed, ["description", "mac_address", "mtu", "enabled"])
        return
    for row in (*new, *changed):
        row.save()


# ─── Modules ─────────────────────────────────────────────────────────────────


def _put_modules(change, device, how: _Accept) -> tuple[list[str], dict]:
    """Fill the device's empty bays. ``(notes, {bay: what was offered and left
    empty by the person asked})``. A module that can't be installed leaves its
    bay empty and says why: it never stops the device."""
    if not change.connection.read_modules or not device.device_type_id:
        return [], {}
    how.modules = modules = how.modules or Modules(change.connection)
    if not modules.types.of(device.device_type_id):
        return [], {}
    rows = {b.name: b for b in ModuleBay.objects.filter(device=device).select_related(
        "module__module_type")}
    fresh = change.kind == C.NEW
    # On a new device a module is there only because its type comes with it:
    # what the controller or a person says goes before that.
    have = {n: None if fresh else getattr(b, "module", None) for n, b in rows.items()}
    detail = change.detail or {}
    link = None if fresh else link_of(change)
    offers = modules.offers(
        device.device_type_id, have=have, position=device.vc_position,
        left=(link.kept or {}).get("bays_left") if link else None, **module_facts(detail))
    names = {id(info): name for name, info in bay_names(
        modules.types.of(device.device_type_id), device.vc_position).items()}
    picks, notes, left = how.picks_for(device.device_type_id), [], {}
    may = how.may("module", "add")
    for offer in offers:
        type_id, serial = picked(offer, picks, single=how.single)
        bay = rows.get(names.get(id(offer.bay), ""))
        if bay is None:
            continue
        if not type_id:
            if picks is not None and offer.type:
                left[offer.bay.name] = offer.mark
            continue
        if not may:
            notes.append("Modules skipped: you may not add modules.")
            break
        seated = getattr(bay, "module", None)
        if seated is not None:
            if str(seated.module_type_id) == type_id:
                if serial:
                    seated.serial_number = serial
                    seated.save()
                continue
            uninstall_module(seated)
            seated.delete()
            bay = ModuleBay.objects.get(pk=bay.pk)
        why = _install(device, bay, type_id, serial, how)
        if why:
            notes.append(f"{bay.name} left empty: {why}")
    if not fresh and may:
        _fill_serials(change, device, how, have)
    return notes, left


def _install(device, bay, type_id: str, serial: str, how: _Accept) -> str:
    """Install one module as the device page does; why not, or ""."""
    from api.serializers import ModuleSerializer

    try:
        with transaction.atomic():
            ser = ModuleSerializer(data={
                "device_id": device.pk, "module_bay_id": bay.pk, "module_type_id": type_id,
                "serial_number": serial}, context=how.context)
            ser.is_valid(raise_exception=True)
            module = ser.save()
            align_ports(module)
            install_module_report(module, adopt=True)
            _require(how.user, how.tenant, "module", "add", module,
                     "it is outside your permission scope.")
    except serializers.ValidationError as exc:
        return _first_error(exc.detail)
    except (ModuleInstallConflict, Refused) as exc:
        return str(exc)
    return ""


def _fill_serials(change, device, how: _Accept, have: dict) -> None:
    """Fill in the serial number of modules that have none."""
    serials, _swaps = how.modules._differences(
        device.device_type_id, have, position=device.vc_position,
        **{k: v for k, v in module_facts(change.detail or {}).items()
           if k in ("member", "parts")})
    if serials and not how.may("module", "change"):
        return
    for _name, module, serial in serials:
        module.serial_number = serial
        module.save()


def _swap_modules(change, device, how: _Accept) -> list[str]:
    """Another serial number in a bay: the module there takes it, and the
    type with it when that is another one too."""
    if not how.may("module", "change"):
        raise Refused("You may not change modules.")
    facts = module_facts(change.detail or {})
    have = how.modules.installed([device.pk]).get(device.pk) or {}
    _serials, swaps = how.modules._differences(
        device.device_type_id, have, facts["member"], facts["parts"],
        position=device.vc_position)
    for name, module, offer in swaps:
        before = {"module_type_id": module.module_type_id, "device_id": module.device_id,
                  "module_bay_id": module.module_bay_id}
        module.serial_number = offer.serial
        module.module_type_id = offer.type.id
        module.save()
        module.refresh_from_db()
        if str(before["module_type_id"]) != offer.type.id:
            try:
                reinstall_module(module, before, adopt=True)
            except (ModuleInstallConflict, ModuleRemovalUnconfirmed) as exc:
                raise Refused(f"{name}: {exc} Swap it on the device page.") from None
    return []


# ─── Links ───────────────────────────────────────────────────────────────────


def _store_link(change, device, matched_by: str, kept: dict) -> None:
    links = CatalystLink.objects.select_for_update().filter(connection_id=change.connection_id)
    found = link_of(change)
    link = links.filter(pk=found.pk).first() if found else None
    member = ((change.detail or {}).get("stack") or {}).get("member", 0)
    if link is not None and link.device_id == device.pk:
        # Not an edit of the link: the same device, seen under its present name.
        links.filter(pk=link.pk).update(
            kept=_merged(link.kept, kept), key=change.key, ext_id=change.ext_id, member=member,
            name=change.name, **_reach(change))
        return
    if links.filter(device=device).exclude(pk=link.pk if link else None).exists():
        raise Refused("The device is linked to another controller record.")
    if link is None:
        link = CatalystLink(connection_id=change.connection_id, tenant_id=change.tenant_id)
    link.key, link.ext_id, link.member = change.key, change.ext_id, member
    link.device, link.matched_by, link.kept = device, matched_by, kept
    link.name, link.last_seen_at, link.missing_since = change.name, change.last_seen_at, None
    for name, value in _reach(change).items():
        setattr(link, name, value)
    link.save()


def _reach(change) -> dict:
    said = ((change.detail or {}).get("info") or {}).get("reach")
    return {} if said is None else {"reachable": said}


def _merged(old: dict, new: dict) -> dict:
    """``bays_left`` grows; the rest is replaced per field."""
    out = {**old, **new}
    if "bays_left" in new:
        out["bays_left"] = {**(old.get("bays_left") or {}), **new["bays_left"]}
    return out


def _ambiguous(change, how: _Accept) -> str:
    raise NeedsChoice("Choose the device this record is.")


def _missing(change, how: _Accept) -> str:
    """Gone from the controller: the device stays, with another status when
    one was picked or proposed; the link goes."""
    from api.serializers import DeviceSerializer

    how.check_version(change)
    link = link_of(change)
    device = Device.objects.select_for_update(of=("self",)).filter(
        pk=change.device_id, tenant=how.tenant).first()
    done = "unlinked."
    if device is not None:
        _require(how.user, how.tenant, "device", "change", device,
                 "You may not change this device.")
        proposed = (change.detail.get("status") or {}).get("id")
        status_id = how.picks["status"] if how.picks and "status" in how.picks else (
            _still(Status, how.tenant, proposed))
        if status_id and status_id != device.status_id:
            ser = DeviceSerializer(device, data={"status_id": status_id}, partial=True,
                                   context=how.context)
            ser.is_valid(raise_exception=True)
            device = ser.save()
            _require(how.user, how.tenant, "device", "change", device,
                     "The device would move outside your permission scope.")
            done = f"set to {device.status.name} and unlinked."
    if link is not None:
        link.delete()
    change.delete()
    return f"{change.name} {done}"


_HANDLERS = {
    C.SITE: _site, C.NEW: _new, C.LINK: _device, C.UPDATE: _device,
    C.AMBIGUOUS: _ambiguous, C.MISSING: _missing,
}


# ─── Ignore, restore, pick ───────────────────────────────────────────────────


def ignore(change) -> None:
    """Quiet until the controller says something else. For a change to a
    device that is the same as choosing Danbyte's value for every field in it."""
    _quiet(change, True)


def restore(change) -> None:
    _quiet(change, False)


def _quiet(change, ignored: bool) -> None:
    with transaction.atomic():
        change = C.objects.select_for_update(of=("self",)).filter(pk=change.pk).first()
        if change is None or change.ignored == ignored:
            return
        link = link_of(change) if change.kind == C.UPDATE else None
        if link is not None:
            entries = change.detail.get("entries") or []
            names = {e["field"] for e in entries}
            kept = {k: v for k, v in link.kept.items() if k not in names}
            if ignored:
                kept.update({e["field"]: e["catalyst"].get("raw", "") for e in entries})
            CatalystLink.objects.filter(pk=link.pk).update(kept=kept)
        C.objects.filter(pk=change.pk).update(ignored=ignored, error="")


def pick(change_id, device, *, tenant, user):
    """The operator says which device a record is: the row becomes a match, to
    be compared and accepted like any other. ``device`` None says it is none
    of them: the row becomes a new device."""
    with transaction.atomic():
        change = rbac.restrict_queryset(
            C.objects.select_for_update(of=("self",)).filter(pk=change_id, tenant=tenant),
            user, tenant, "catalystchange", "change",
        ).select_related("connection").first()
        if change is None or change.ignored or change.kind not in (C.AMBIGUOUS, C.NEW):
            raise Gone("This change was already handled.")
        keep = {k: change.detail[k] for k in KEPT_WHEN_CONTESTED if k in change.detail}
        if device is None:
            if not (keep.get("values") or {}).get("name"):
                raise Refused("It has no name to add it under.")
            change.kind, change.detail, change.error = C.NEW, keep, ""
            change.needs_choice = not (change.site_id or keep.get("waits_for"))
            change.save()
            return change
        _require(user, tenant, "device", "change", device, "You may not change this device.")
        link = link_of(change)
        if CatalystLink.objects.filter(connection_id=change.connection_id, device=device).exclude(
            pk=link.pk if link else None
        ).exists():
            raise Refused("The device is linked to another controller record.")
        keep = {k: v for k, v in keep.items() if not k.startswith("waits_for")}
        change.kind, change.device, change.site = C.LINK, device, None
        change.detail = {**keep, "matched_by": "manual"}
        entries = live_entries(change, rules_of(change.connection))
        change.detail["entries"] = entries
        change.needs_choice, change.error = needs_choice(entries), ""
        change.save()
        return change


def remember_modules(connection_id, tenant, bays: dict) -> None:
    """Keep what was chosen per device model for the next accept, and for
    Automatic. The person's own right to see the types was checked."""
    with transaction.atomic():
        conn = CatalystConnection.objects.select_for_update().filter(
            pk=connection_id, tenant=tenant).first()
        known = {str(pk) for pk in DeviceType.objects.filter(
            tenant=tenant, pk__in=bays).values_list("pk", flat=True)}
        if conn is None or not known:
            return
        choices = dict(conn.module_choices or {})
        for type_id in known:
            choices[type_id] = {**(choices.get(type_id) or {}), **bays[type_id]}
        if choices != conn.module_choices:
            CatalystConnection.objects.filter(pk=conn.pk).update(module_choices=choices)


def bay_list(change, modules: Modules, visible: set[str]) -> list[dict] | None:
    """The empty bays of the row's device, or of the type a new one gets, with
    what is known about each and the types that fit."""
    from .catalyst_modules import SOURCES

    detail = change.detail or {}
    if not change.connection.read_modules or change.kind not in (C.NEW, C.LINK, C.UPDATE):
        return None
    have = position = left = None
    if change.kind == C.NEW:
        type_id = ((detail.get("values") or {}).get("device_type") or {}).get("value")
    else:
        type_id, position = change.device.device_type_id, change.device.vc_position
        have = modules.installed([change.device_id]).get(change.device_id) or {}
        link = link_of(change)
        left = (link.kept or {}).get("bays_left") if link else None
        if not any(e["field"] == "modules" for e in detail.get("entries") or []):
            return None
    if not type_id:
        return None
    return [
        {"bay": o.bay.name, "type": o.type.as_dict() if o.type else None, "serial": o.serial,
         "source": o.source if o.type or o.part else "",
         "source_label": SOURCES.get(o.source, "") if o.type or o.part else "",
         "unknown": o.part, "options": [t.as_dict() for t in o.bay.fits if t.id in visible],
         "find": "" if o.bay.fits else (o.part or next(iter(o.bay.parts), ""))}
        for o in modules.offers(type_id, have=have, position=position, left=left,
                                **module_facts(detail))]


def port_list(change, rules: dict, cap: int = 500) -> dict | None:
    """The interfaces an accept would add or change, for the dialog."""
    ports = (change.detail or {}).get("ports")
    if not ports:
        return None
    if change.kind in (C.LINK, C.UPDATE) and change.device_id:
        from .catalyst_fields import FIELDS

        have = list(Interface.objects.filter(device=change.device_id).values(*PORT_COLUMNS))
        changes = port_changes(have, ports, rules.get("interfaces", FIELDS["interfaces"][1]))
    else:
        changes = {"add": ports, "set": []}
    return {
        "add": [{"name": p["n"], "description": p.get("d", "")} for p in changes["add"][:cap]],
        "set": [{"name": c["name"], "fields": c["fields"]} for c in changes["set"][:cap]],
        "add_count": len(changes["add"]), "set_count": len(changes["set"]),
    }
