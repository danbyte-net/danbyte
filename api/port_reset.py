"""Put interfaces back to what their device type says (#632), as ``default
interface`` does on a switch.

What the type (or the module's type) decides is copied from it again. The
configuration is cleared. What isn't configuration stays: name, label, cable,
IP addresses, MAC, status, tags, custom fields, the parent, the SNMP name and
the uplink choice. Only Danbyte's record changes, nothing on the device.
"""
from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from .models import VIRTUAL_INTERFACE_TYPES, Interface, render_component_name

#: Copied from the type. A module's ports have only some of them.
FROM_TYPE = ("type", "description", "enabled", "mgmt_only", "poe_mode", "poe_type",
             "combo_group", "stack_port")
#: Cleared, by column.
CLEARED = {
    "speed": "", "duplex": "", "mtu": None,
    "mode": "", "vlan_id": None, "vrf_id": None,
    "lag_id": None, "bridge_id": None,
    "lag_protocol": "", "lacp_mode": "", "lacp_rate": "", "lag_min_links": None,
    "lag_mode": "", "lag_hash_policy": "", "lag_miimon": None, "evpn_mh_uplink": False,
    "macsec_enabled": False, "macsec_cipher": "", "macsec_keychain_id": None,
    "macsec_replay_window": None,
}
LABELS = {
    "type": "Type", "description": "Description", "enabled": "Enabled",
    "mgmt_only": "Management only", "poe_mode": "PoE mode", "poe_type": "PoE type",
    "combo_group": "Combo group", "stack_port": "Stack port",
    "speed": "Speed", "duplex": "Duplex", "mtu": "MTU",
    "mode": "802.1Q mode", "vlan_id": "Untagged VLAN", "vrf_id": "VRF",
    "lag_id": "LAG", "bridge_id": "Bridge",
    "lag_protocol": "LAG protocol", "lacp_mode": "LACP mode", "lacp_rate": "LACP rate",
    "lag_min_links": "Minimum links", "lag_mode": "Bond mode",
    "lag_hash_policy": "Hash policy", "lag_miimon": "MII monitor interval",
    "evpn_mh_uplink": "EVPN multihoming uplink",
    "macsec_enabled": "MACsec", "macsec_cipher": "MACsec cipher",
    "macsec_keychain_id": "MACsec keychain",
    "macsec_replay_window": "MACsec replay window",
    "tagged_vlans": "Tagged VLANs",
}
NOT_IN_TYPE = "The device type doesn't have this port."


def templates_for(rows) -> dict:
    """``{interface pk: its template}``, for those that have one."""
    by_type: dict = {}
    out = {}
    for r in rows:
        if r.module_id:
            if r.module_template_id:
                out[r.pk] = r.module_template
            continue
        device = r.device
        if device.device_type_id is None:
            continue
        key = (device.device_type_id, device.vc_position)
        if key not in by_type:
            by_type[key] = {render_component_name(t.name, device.vc_position): t
                            for t in device.device_type.interface_templates.all()}
        found = by_type[key].get(r.name)
        if found is not None:
            out[r.pk] = found
    return out


def new_values(row, template) -> dict:
    """The columns of ``row`` that a reset changes, with their new values."""
    want = dict(CLEARED)
    for f in FROM_TYPE:
        if hasattr(template, f):
            want[f] = getattr(template, f)
    if not want.get("type"):
        want.pop("type", None)  # the type doesn't say: keep what is known
    else:
        want["virtual"] = want["type"] in VIRTUAL_INTERFACE_TYPES
    return {k: v for k, v in want.items() if getattr(row, k) != v}


def _shown(row, key, value):
    """A value as a person reads it."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if value in (None, ""):
        return ""
    field = row._meta.get_field(key.removesuffix("_id"))
    if field.is_relation:
        return str(getattr(row, field.name))
    return str(dict(field.flatchoices).get(value, value))


def plan(rows) -> list[dict]:
    """What a reset changes on each of ``rows``:
    ``{id, name, device, error, changes: [{field, label, old, new}]}``."""
    templates = templates_for(rows)
    out = []
    for r in rows:
        t = templates.get(r.pk)
        item = {"id": str(r.pk), "name": r.name, "device": r.device.name,
                "error": "" if t else NOT_IN_TYPE, "changes": []}
        if t is not None:
            values = new_values(r, t)
            item["changes"] = [
                {"field": k.removesuffix("_id"), "label": LABELS[k],
                 "old": _shown(r, k, getattr(r, k)), "new": _shown(r, k, values[k])}
                for k in LABELS if k in values]
            tagged = [str(v) for v in r.tagged_vlans.all()]
            if tagged:
                item["changes"].append({"field": "tagged_vlans", "label": LABELS["tagged_vlans"],
                                        "old": ", ".join(tagged), "new": ""})
        out.append(item)
    return out


def apply(rows) -> int:
    """Reset ``rows``, and how many of them changed. One without a template is left alone."""
    from audit.bulk import log_bulk_update, log_field_change

    templates = templates_for(rows)
    rows = [r for r in rows if r.pk in templates]
    per_row = {r.pk: new_values(r, templates[r.pk]) for r in rows}
    tagged = {r.pk: list(r.tagged_vlans.all()) for r in rows}
    changed = [r for r in rows if per_row[r.pk] or tagged[r.pk]]
    now = timezone.now()
    with transaction.atomic():
        for r in changed:
            Interface.objects.filter(pk=r.pk).update(**per_row[r.pk], updated_at=now)
        Interface.tagged_vlans.through.objects.filter(
            interface_id__in=[r.pk for r in changed]).delete()
        log_bulk_update(changed, {}, per_row=per_row)
        for r in changed:
            log_field_change(r, "tagged_vlans", sorted(str(v) for v in tagged[r.pk]), [])
    return len(changed)
