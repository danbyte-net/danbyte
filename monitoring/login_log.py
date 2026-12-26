"""What happens to a machine's logins, on that machine's own change log.

A device credential has a log of its own, but whoever looks after the machine
reads the machine's. So adding, changing or removing one also writes an entry
on the device or virtual machine; showing its secret and using it in a
terminal do too (:func:`shown`, ``monitoring.terminal_login``). Names and user
names only, never a value.
"""
from __future__ import annotations

from django.db.models.signals import post_delete, post_save, pre_save

from audit import events
from audit.models import ChangeAction


def describe(cred) -> str:
    """``netadmin (SSH password, admin)``."""
    inside = [cred.get_kind_display()]
    if cred.username:
        inside.append(cred.username)
    if cred.port:
        inside.append(f"port {cred.port}")
    return f"{cred.name} ({', '.join(inside)})"


def _host(cred):
    """The machine, or None for a login with none left."""
    from django.core.exceptions import ObjectDoesNotExist

    try:
        return cred.device or cred.virtual_machine
    except ObjectDoesNotExist:
        return None


def _write(cred, action, changes) -> None:
    host = _host(cred)
    if host is not None:
        events.record(host, action, changes)


def shown(cred, user=None, by: dict | None = None) -> None:
    """``by`` names the API token that read it, when one did."""
    host = _host(cred)
    if host is not None:
        events.record(host, ChangeAction.REVEAL, {
            "revealed": "secret", "login": cred.name, **(by or {})},
                      user=user)


def secret_replaced(cred) -> None:
    """A new password changes no column, so no signal sees it. On the login's
    own log, and on its machine's when it has one."""
    events.record(cred, ChangeAction.UPDATE, {"login_secret": "Replaced"})
    if hasattr(cred, "device_id"):
        _write(cred, ChangeAction.UPDATE, {"login": cred.name, "login_secret": "Replaced"})


def _before(sender, instance, **kwargs) -> None:
    old = sender.objects.filter(pk=instance.pk).select_related(
        "device", "virtual_machine").first() if instance.pk else None
    instance._login_before = (describe(old), old) if old else None


def _saved(sender, instance, created, **kwargs) -> None:
    after = describe(instance)
    if created:
        _write(instance, ChangeAction.UPDATE, {"login": {"old": None, "new": after}})
        return
    if getattr(instance, "_login_before", None) is None:
        return
    before, old = instance._login_before
    if (old.device_id, old.virtual_machine_id) != (instance.device_id,
                                                   instance.virtual_machine_id):
        _write(old, ChangeAction.UPDATE, {"login": {"old": before, "new": None}})
        _write(instance, ChangeAction.UPDATE, {"login": {"old": None, "new": after}})
    elif before != after:
        _write(instance, ChangeAction.UPDATE, {"login": {"old": before, "new": after}})


def _deleted(sender, instance, origin=None, **kwargs) -> None:
    """Not when the machine itself is being deleted: its log says that."""
    model = getattr(origin, "model", None) or type(origin)
    if origin is not None and model is not sender:
        return
    _write(instance, ChangeAction.UPDATE, {"login": {"old": describe(instance), "new": None}})


def connect() -> None:
    from .models import DeviceCredential

    pre_save.connect(_before, sender=DeviceCredential, dispatch_uid="login-log:pre")
    post_save.connect(_saved, sender=DeviceCredential, dispatch_uid="login-log:save")
    post_delete.connect(_deleted, sender=DeviceCredential, dispatch_uid="login-log:delete")
