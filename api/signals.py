"""Model signals that keep load-bearing constraints satisfiable.

Nothing here implements product behaviour - each receiver exists because a
constraint the schema deliberately enforces would otherwise make an ordinary
operation impossible - and the one cache the dashboard keeps (#535) is
started over when what it counts changes.
"""

import logging

from django.db.models.signals import post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver

log = logging.getLogger(__name__)


@receiver(pre_delete, sender="api.Interface", dispatch_uid="api.release_macs")
def release_macs_before_interface_delete(sender, instance, **kwargs):
    """Keep an interface's MACs from colliding as they are orphaned.

    ``MACAddress.assigned_interface`` is ``SET_NULL`` so a MAC outlives the
    port that bore it - it's a first-class object with its own tags and
    history. But ``uniq_macaddress_tenant_addr_iface`` spans
    ``(tenant, mac_address, assigned_interface)`` with ``nulls_distinct=False``,
    so NULL counts as a value: at most one *unassigned* row per address per
    tenant. Orphaning a MAC that already exists unassigned - routine once
    discovery has seen the same address twice - violates it, and the delete
    fails with a 409 that no amount of retrying fixes.

    So decide per MAC, before the cascade's own UPDATE runs:

    * an unassigned twin already exists → drop this row, the address is
      already on file unassigned;
    * otherwise → unassign it here, so it becomes that twin.

    Unassigning eagerly (rather than leaving it to the cascade) is what makes
    a batch safe: when two interfaces in one delete bear the same MAC, the
    second receiver call sees the first one's now-unassigned row and drops its
    duplicate instead of racing it to NULL. The cascade's later UPDATE then
    either re-NULLs a row that is already NULL or matches nothing - both
    no-ops.

    Instance-level ``delete()``/``save()`` are deliberate: they keep the audit
    trail honest about a MAC that was dropped or unassigned.
    """
    from core.tenant_delete import going_tenant, none_left

    from .models import MACAddress

    if none_left(MACAddress, going_tenant()):
        return
    for mac in instance.mac_addresses.all():
        twin_exists = (
            MACAddress.objects.filter(
                tenant_id=mac.tenant_id,
                mac_address=mac.mac_address,
                assigned_interface__isnull=True,
            )
            .exclude(pk=mac.pk)
            .exists()
        )
        if twin_exists:
            log.info(
                "Dropping MAC %s from deleted interface %s - already on file "
                "unassigned for this tenant.",
                mac.mac_address,
                instance.pk,
            )
            mac.delete()
        else:
            mac.assigned_interface = None
            mac.save(update_fields=["assigned_interface", "updated_at"])


@receiver(post_delete, sender="api.CableTermination", dispatch_uid="api.no_half_cables")
def delete_cable_left_with_an_empty_end(sender, instance, origin=None, **kwargs):
    """A cable whose port went away with its device, module or the port
    itself goes too, when that was the last port on its end (#378): a cable
    with one end is not a cable. A breakout that loses one leg keeps the rest.

    Not when the delete started at the cable or its terminations (an update
    replacing an end deletes the old terminations first), nor at a tenant or
    organization, whose delete removes the cables itself. Instance-level
    ``delete()`` so the change log records the cable going."""
    from core.models import Organization, Tenant

    from .models import Cable, CableTermination

    origin_model = getattr(origin, "model", None) or type(origin)
    if origin is None or origin_model in (Cable, CableTermination, Tenant, Organization):
        return
    if CableTermination.objects.filter(cable_id=instance.cable_id, end=instance.end).exists():
        return
    cable = Cable.objects.filter(pk=instance.cable_id).first()
    if cable is not None:
        cable.delete()


@receiver(post_delete, sender="api.FloorPlanDrawing", dispatch_uid="api.drawing_files")
def delete_drawing_files(sender, instance, **kwargs):
    """A plan's CAD drawing takes its files with it - whether it was removed
    on its own or with its plan, location or tenant. After commit, so a
    rolled-back delete keeps them."""
    from django.db import transaction

    from .cad_render import delete_folder

    plan_id = instance.floor_plan_id
    transaction.on_commit(lambda: delete_folder(plan_id))


@receiver(post_delete, sender="api.FloorPlan", dispatch_uid="api.orphan_base_map")
def drop_orphan_base_map(sender, instance, **kwargs):
    """A base map lies under every level of its building; when the last
    floor over it goes, it goes too, with its picture. After commit, so a
    rolled-back delete keeps it."""
    from django.db import transaction

    from .floor_plan_layers import drop_orphan

    map_id = instance.base_map_id
    if map_id is not None:
        transaction.on_commit(lambda: drop_orphan(map_id))


@receiver(post_delete, sender="api.FloorPlanMap", dispatch_uid="api.base_map_file")
def delete_base_map_file(sender, instance, **kwargs):
    """A base map's picture goes with it, whichever way it was deleted
    (a site or tenant delete cascades)."""
    from django.db import transaction

    from .floor_plan_layers import FloorPlan

    name = instance.image.name if instance.image else ""
    if not name:
        return

    def go():
        from django.core.files.storage import default_storage

        # A picture another floor still shows (a plan's own picture that
        # became its map in api 0256 is never shared, but be safe).
        if FloorPlan.objects.filter(background_image=name).exists():
            return
        try:
            default_storage.delete(name)
        except OSError:
            pass

    transaction.on_commit(go)


@receiver(post_save, sender="api.Prefix", dispatch_uid="api.dashboard_prefix_saved")
@receiver(post_delete, sender="api.Prefix", dispatch_uid="api.dashboard_prefix_deleted")
@receiver(post_save, sender="api.IPAddress", dispatch_uid="api.dashboard_ip_saved")
@receiver(post_delete, sender="api.IPAddress", dispatch_uid="api.dashboard_ip_deleted")
def _dashboard_figures_stale(sender, instance, **kwargs):
    """A prefix or address changed: the tenant's cached dashboard figures
    start over (#535)."""
    from .dashboard_views import bump_summary

    bump_summary(getattr(instance, "tenant_id", None))


@receiver(pre_delete, sender="api.Station", dispatch_uid="api.release_station_members")
def release_station_members(sender, instance, **kwargs):
    """Free a station's modules before the cascade nulls their station.

    ``device_station_slot`` keeps a slot only with a station: the cascade's
    own ``SET NULL`` would leave each member's slot behind and fail. So the
    members are released here, slot and all, whichever way the station goes
    (its own delete, a bulk delete, its tenant's). The station endpoints log
    each release; a tenant's delete takes the devices with it."""
    from .models import Device

    Device.objects.filter(station=instance).update(station=None, station_slot=None)


def _io_changes(*changes):
    from audit.bulk import log_io_device_changes
    from audit.context import is_suspended

    if not is_suspended():
        log_io_device_changes(changes)


@receiver(pre_save, sender="api.IoDevice", dispatch_uid="api.snapshot_io_device")
def snapshot_io_device(sender, instance, **kwargs):
    from .io_systems import summary

    old = sender.objects.select_related("device").filter(pk=instance.pk).first()
    instance._io_before = summary(old) if old is not None else None


@receiver(post_save, sender="api.IoDevice", dispatch_uid="api.log_io_device_saved")
def log_io_device_saved(sender, instance, **kwargs):
    from .io_systems import summary

    _io_changes((instance.io_system, getattr(instance, "_io_before", None), summary(instance)))


# Taken out, or gone with its device or its I/O system. One delete sends
# every pre_delete before it removes anything, and the same ``origin`` to
# both signals: the lines are read ahead there, a system's rows at a time,
# and written together at the first row's post_delete.

@receiver(pre_delete, sender="api.IoDevice", dispatch_uid="api.read_io_device_removed")
def read_io_device_removed(sender, instance, origin=None, **kwargs):
    from .io_systems import summary

    holder = origin if origin is not None else instance
    going = holder.__dict__.setdefault("_io_going", {})
    ahead = holder.__dict__.setdefault("_io_ahead", {})
    if instance.pk not in ahead:
        alone = {"pk": instance.pk} if holder is instance else {
            "io_system_id": instance.io_system_id}
        for row in sender.objects.filter(**alone).select_related("io_system", "device"):
            ahead[row.pk] = (row.io_system, summary(row), None)
    if instance.pk in ahead:
        going[instance.pk] = ahead[instance.pk]


@receiver(post_delete, sender="api.IoDevice", dispatch_uid="api.log_io_devices_removed")
def log_io_devices_removed(sender, instance, origin=None, **kwargs):
    holder = origin if origin is not None else instance
    going = holder.__dict__.pop("_io_going", None)
    holder.__dict__.pop("_io_ahead", None)
    if going:
        _io_changes(*going.values())
