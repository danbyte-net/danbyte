"""Force-delete a tenant and everything it owns.

Structural catalogs (``Status``, ``VRF``, ``Site``, ``Manufacturer``,
``DeviceRole``, …) reference their tenant with ``on_delete=PROTECT`` - a
deliberate guard so a stray click can't wipe a whole tenant. That also means a
plain ``tenant.delete()`` always raises ``ProtectedError`` once the tenant has
any data (even the statuses/roles seeded at creation).

``force_delete_tenant`` performs the *deliberate* teardown: it repeatedly tries
to delete the tenant, and each time a ``ProtectedError`` names the rows blocking
it, deletes those first (which cascades their children), then retries - peeling
the PROTECT graph layer by layer until the tenant itself goes. Everything runs
in one transaction, so a failure leaves the tenant untouched.

The files that the deleted rows name go once that transaction is committed
(``core.stored_files``), except those another row still names.

Only reachable from the tenant's own PROTECT cascade, so it stays within that
tenant (tenant isolation forbids cross-tenant references).
"""
from __future__ import annotations

import logging
from collections import defaultdict
from contextvars import ContextVar
from functools import partial

from django.db import transaction
from django.db.models.deletion import PROTECT, Collector, ProtectedError

from audit.context import suspended as audit_suspended

from .stored_files import delete_unnamed, file_fields, names_of

logger = logging.getLogger("danbyte.tenant")

_going: ContextVar[dict | None] = ContextVar("tenant_going", default=None)


def going() -> bool:
    """Whether a whole tenant is being deleted here. What is kept per row beside
    the rows (search entries, list summaries to redo, webhook deliveries) goes
    with the tenant, so their delete hooks have nothing to do: with 5,000
    switches they were most of the time it took."""
    return _going.get() is not None


def going_tenant():
    """The id of the tenant being deleted here, or None."""
    return (_going.get() or {}).get("tenant")


def none_left(model, tenant_id) -> bool:
    """While a tenant is being deleted: whether it has no row of ``model`` any
    more. Asked once when so, since none is made meanwhile. False otherwise."""
    seen = _going.get()
    if seen is None:
        return False
    key = (model, tenant_id)
    if key not in seen and not model._default_manager.filter(tenant_id=tenant_id).exists():
        seen[key] = True
    return key in seen


# Safety bound: the PROTECT graph is shallow (leaf data → catalogs → tenant), so
# this converges in a handful of passes; the cap only stops a pathological loop.
_MAX_PASSES = 500

#: Fewer rows than this are looked up by their ids, as Django does.
MANY = 100


def _tenant_path(model) -> str | None:
    """How a row of ``model`` says whose it is: ``tenant``, or through one
    foreign key it can't be without (``device__tenant``). None when unknown."""
    fields = [f for f in model._meta.concrete_fields if f.is_relation and f.many_to_one]
    own = next((f for f in fields if f.name == "tenant"), None)
    if own is not None:
        # One that may be shared (no tenant) could be somebody else's as well.
        return None if own.null else "tenant"
    for f in fields:
        if not f.null and any(g.name == "tenant" and not g.null
                              for g in f.related_model._meta.concrete_fields):
            return f"{f.name}__tenant"
    return None


class _Collector(Collector):
    """Django's collector asks every table that points at a row for the rows
    pointing at it, with all the ids: some 80 tables for each of 120,000 ports,
    nearly all without an answer. Here a table where nothing points at a row
    of the tenant is asked once, by tenant, and left out after that. Rows that
    are not all the tenant's are looked up as Django does."""

    def __init__(self, tenant, **kwargs):
        super().__init__(**kwargs)
        self.tenant = tenant
        self.empty: dict = {}
        self.own: dict = {}

    def files(self) -> set[str]:
        """The files that the rows about to be deleted name."""
        out = set()
        for model, rows in self.data.items():
            if model in file_fields():
                out |= names_of(model._base_manager.using(self.using).filter(
                    pk__in=[r.pk for r in rows]))
        for rows in self.fast_deletes:
            if rows.model in file_fields():
                out |= names_of(rows)
        return out

    def related_objects(self, related_model, related_fields, objs):
        if len(objs) >= MANY and all(
                self._empty(related_model, f) and self._all_own(f.remote_field.model, objs)
                for f in related_fields):
            return related_model._base_manager.using(self.using).none()
        return super().related_objects(related_model, related_fields, objs)

    def _all_own(self, model, objs) -> bool:
        # A row is collected once, so the first one and the number name a batch.
        key = (model, objs[0].pk, len(objs))
        if key not in self.own:
            self.own[key] = not model._base_manager.using(self.using).filter(
                pk__in=[o.pk for o in objs]).exclude(
                **{_tenant_path(model): self.tenant}).exists()
        return self.own[key]

    def _empty(self, model, field) -> bool:
        key = (model, field.name)
        if key not in self.empty:
            path = _tenant_path(field.remote_field.model)
            self.empty[key] = path is not None and not model._base_manager.using(
                self.using).filter(**{f"{field.name}__{path}": self.tenant}).exists()
        return self.empty[key]


def _delete(tenant, rows) -> int:
    """``rows.delete()``, for rows of ``tenant`` only."""
    collector = _Collector(tenant, using=rows.db, origin=rows)
    collector.collect(rows.order_by())
    files = collector.files()
    count = collector.delete()[0]
    _going.get()["files"] |= files
    return count


def _own_guards(model) -> list[str]:
    """The foreign keys of ``model`` to itself that protect their target."""
    return [f.name for f in model._meta.concrete_fields
            if f.is_relation and f.related_model is model
            and f.remote_field.on_delete is PROTECT]


def _delete_blocking(tenant, model, pks) -> int:
    """Delete the rows ``pks`` of ``model``. Where a row protects its parent of
    the same model, the lowest level goes first: Django refuses a parent even
    when its children are deleted with it."""
    rows = model._default_manager.filter(pk__in=pks)
    guards = _own_guards(model)
    if not guards:
        return _delete(tenant, rows)
    total = 0
    while True:
        level = rows
        for name in guards:
            level = level.exclude(pk__in=model._base_manager.filter(
                **{f"{name}__isnull": False}).values(name))
        ids = list(level.values_list("pk", flat=True))
        if not ids:
            return total
        try:
            total += _delete(tenant, model._default_manager.filter(pk__in=ids))
        except ProtectedError:
            if total:
                return total  # the rest on a later pass
            raise


def _null_colliders():
    """Models whose rows can collide while a tenant is torn down: the tenant
    owns them, and a unique constraint includes a foreign key that is set to
    NULL when its target goes. Two VLANs with the same id in two sites both
    become site-less when the sites are deleted first, and the constraint
    (NULLs not distinct) then refuses the teardown."""
    from django.apps import apps
    from django.db import models

    out = []
    for model in apps.get_models():
        fields = {f.name: f for f in model._meta.concrete_fields}
        owner = fields.get("tenant")
        if owner is None or not owner.is_relation:
            continue
        nulled = {
            name for name, f in fields.items()
            if f.is_relation and f.remote_field.on_delete is models.SET_NULL
        }
        if not nulled:
            continue
        unique = [set(c.fields) for c in model._meta.constraints
                  if isinstance(c, models.UniqueConstraint)]
        unique += [set(group) for group in model._meta.unique_together]
        if any(group & nulled for group in unique):
            out.append(model)
    # What little else points at goes first: MAC addresses before the ports they
    # are on, which then have none to release (api.signals).
    out.sort(key=lambda m: len(m._meta.related_objects))
    return out


def _delete_null_colliders(tenant) -> int:
    """Delete the tenant's rows of those models before anything they point
    at. What is still protected stays for the passes below."""
    total = 0
    for model in _null_colliders():
        try:
            with transaction.atomic():
                total += _delete(tenant, model._default_manager.filter(tenant=tenant))
        except ProtectedError:
            continue
    return total


def force_delete_tenant(tenant) -> int:
    """Delete ``tenant`` and all of its data, cascading through PROTECT.

    Returns the total number of rows deleted. Raises the original
    ``ProtectedError`` if a pass can make no progress (so a genuinely
    un-deletable reference still surfaces rather than looping forever).
    """
    token = _going.set({"tenant": tenant.pk, "files": set()})
    try:
        return _delete_all(tenant)
    finally:
        _going.reset(token)


def _delete_all(tenant) -> int:
    total = 0
    # The tenant's change log is deleted along with the tenant, so recording
    # each cascaded delete would write entries referencing a tenant row this
    # same transaction removes - the deferred foreign key then fails at COMMIT
    # and the whole deletion rolls back (#37).
    with audit_suspended(), transaction.atomic():
        total += _delete_null_colliders(tenant)
        for _ in range(_MAX_PASSES):
            try:
                total += _delete(tenant, type(tenant)._default_manager.filter(
                    pk=tenant.pk))
                # After the commit: a delete that is rolled back keeps its files.
                files = _going.get()["files"]
                transaction.on_commit(partial(delete_unnamed, files), robust=True)
                return total
            except ProtectedError as exc:
                # Group the blocking rows by model and delete what we can this
                # pass. PROTECT is checked in Django's collector *before* any
                # SQL runs, so a caught ProtectedError leaves the transaction
                # intact and we can keep going.
                by_model: dict = defaultdict(set)
                for obj in exc.protected_objects:
                    by_model[type(obj)].add(obj.pk)

                progressed = False
                for model, pks in by_model.items():
                    try:
                        deleted = _delete_blocking(tenant, model, pks)
                        if deleted:
                            total += deleted
                            progressed = True
                    except ProtectedError:
                        # Still protected by something else - it'll be peeled on
                        # a later pass once its own protectors are gone.
                        pass

                if not progressed:
                    # Nothing could be removed this pass - surface the real error
                    # instead of spinning.
                    logger.error("force_delete_tenant stalled on %s", tenant.pk)
                    raise
        raise RuntimeError(
            f"Tenant {tenant.pk} deletion did not converge after {_MAX_PASSES} passes."
        )
