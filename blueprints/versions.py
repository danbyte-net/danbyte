"""A blueprint's saved versions (docs/features/blueprints.md, Versions).

Every save that changes the body raises ``Blueprint.version``; :func:`record`
keeps that body as a :class:`~blueprints.models.BlueprintVersion`. Versions
are never edited. Restore goes through the blueprint's own serializer, so the
same check, the ``change`` permission and an ordinary change-log entry apply;
the restored body becomes the next version.

A deployment keeps a copy of the body it used; :func:`deployment_versions`
names the saved version it matches (same number and the same text).
"""
from __future__ import annotations

import contextlib
import contextvars

from django.db.models.signals import post_save

from .models import Blueprint, BlueprintDeployment, BlueprintVersion

#: The longest note a version keeps.
MAX_NOTE = 200

# Who saves, and why, for the version a save in the block writes.
_saving: contextvars.ContextVar = contextvars.ContextVar("blueprint_saving",
                                                         default=(None, ""))


@contextlib.contextmanager
def saving(user, note: str = ""):
    """Name the author and note of the version a save inside the block keeps."""
    token = _saving.set((user, note or ""))
    try:
        yield
    finally:
        _saving.reset(token)


def _on_save(sender, instance, raw=False, **kwargs):
    if raw:
        return
    user, note = _saving.get()
    record(instance, user, note)


def connect():
    """Every save of a blueprint keeps its body under its version number,
    whatever path saved it."""
    post_save.connect(_on_save, sender=Blueprint, dispatch_uid="blueprints:version")


def record(blueprint: Blueprint, user=None, note: str = "") -> BlueprintVersion | None:
    """Keep the blueprint's current body as its current version number, once.
    A version already kept under that number is left alone."""
    if BlueprintVersion.objects.filter(blueprint=blueprint,
                                       version=blueprint.version).exists():
        return None
    return BlueprintVersion.objects.create(
        tenant_id=blueprint.tenant_id,
        blueprint=blueprint,
        version=blueprint.version,
        body=blueprint.body,
        note=(note or "").strip()[:MAX_NOTE],
        created_by=user if getattr(user, "is_authenticated", False) else None,
    )


def deployment_counts(blueprint: Blueprint) -> dict[int, int]:
    """``{version: deployments}`` for the deployments whose body is that
    version's body."""
    bodies = dict(blueprint.versions.values_list("version", "body"))
    out: dict[int, int] = {}
    for number, body in blueprint.deployments.values_list("blueprint_version", "body"):
        if bodies.get(number) == body:
            out[number] = out.get(number, 0) + 1
    return out


def deployment_versions(deployments) -> dict:
    """``{deployment pk: BlueprintVersion}`` for those that match a saved
    version, in one query."""
    deployments = [d for d in deployments if d.blueprint_id]
    if not deployments:
        return {}
    keys = {(d.blueprint_id, d.blueprint_version) for d in deployments}
    rows = BlueprintVersion.objects.filter(
        blueprint_id__in={k[0] for k in keys},
        version__in={k[1] for k in keys},
    ).only("id", "blueprint_id", "version", "body")
    found = {(v.blueprint_id, v.version): v for v in rows}
    out = {}
    for d in deployments:
        v = found.get((d.blueprint_id, d.blueprint_version))
        if v is not None and v.body == d.body:
            out[d.pk] = v
    return out


def version_of(deployment: BlueprintDeployment) -> BlueprintVersion | None:
    return deployment_versions([deployment]).get(deployment.pk)
