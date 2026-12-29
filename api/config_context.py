"""Config-context resolution.

A device/VM's *rendered config context* is the deep-merge of every active
ConfigContext whose criteria match it, applied in (weight, name) order so the
highest-weight context wins on conflicting keys. Empty criteria for a dimension
match everything; a dimension with members matches when the object has any of
them (OR within a dimension, AND across dimensions). Tags are one more such
dimension: the object matches when it carries any of the context's tags.

The object's own ``local_context_data`` is merged after every context, so it
wins over all of them whatever their weight.
"""
from __future__ import annotations

import copy

from django.core.exceptions import ValidationError

#: The source label the rendered view gives an object's own data.
LOCAL_SOURCE_NAME = "Local context data"


def validate_context_object(value):
    """Context data is a JSON object (``None``/empty is no data)."""
    if value is not None and not isinstance(value, dict):
        raise ValidationError("Context data must be a JSON object.")


def _deep_merge(base: dict, overlay: dict) -> dict:
    out = dict(base)
    for k, v in (overlay or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _tag_pks(obj) -> set:
    if getattr(obj, "pk", None) is None or not hasattr(obj, "tags"):
        return set()
    from core.tags import tags_of

    return {t.pk for t in tags_of(obj)}


class ContextSet:
    """A tenant's active contexts, read once: what renders one object, or a
    whole inventory with the same few queries (#641)."""

    def __init__(self, tenant_id):
        from .models import ConfigContext, Region

        self.tenant_id = tenant_id
        self._contexts = [
            (ctx, *({o.pk for o in rows.all()} for rows in (
                ctx.sites, ctx.device_roles, ctx.platforms, ctx.regions, ctx.tags)))
            for ctx in ConfigContext.objects.filter(tenant_id=tenant_id, is_active=True)
            .prefetch_related("sites", "device_roles", "platforms", "regions", "tags")
            .order_by("weight", "name")
        ]
        # Only a context that names regions asks where a site's region lies.
        self._parents = dict(
            Region.objects.filter(tenant_id=tenant_id).values_list("pk", "parent_id")
        ) if any(regions for _, _, _, _, regions, _ in self._contexts) else {}
        self._merged: dict[tuple, dict] = {}

    def _regions(self, region_id) -> set:
        """A region and all of its ancestors (so a context on a parent region
        also matches sites nested under it)."""
        seen: set = set()
        while region_id is not None and region_id not in seen:
            seen.add(region_id)
            region_id = self._parents.get(region_id)
        return seen

    def _matching(self, obj) -> list:
        site = getattr(obj, "site", None)
        site_id = site.pk if site else None
        region_pks = self._regions(site.region_id) if site else set()
        role_id = getattr(obj, "role_id", None)
        platform_id = getattr(obj, "platform_id", None)
        tag_pks = _tag_pks(obj)
        return [
            ctx for ctx, sites, roles, platforms, regions, tags in self._contexts
            if (not sites or site_id in sites) and (not roles or role_id in roles)
            and (not platforms or platform_id in platforms)
            and (not regions or regions & region_pks) and (not tags or tags & tag_pks)
        ]

    def render(self, obj) -> dict:
        """:func:`render_config_context` for one object of the tenant."""
        contexts = self._matching(obj)
        # Hosts that match the same contexts share what those merge to.
        key = tuple(ctx.pk for ctx in contexts)
        rendered = self._merged.get(key)
        if rendered is None:
            rendered = {}
            for ctx in contexts:
                rendered = _deep_merge(rendered, ctx.data or {})
            self._merged[key] = rendered
        sources = [{"kind": "context", "id": str(ctx.pk), "name": ctx.name, "weight": ctx.weight}
                   for ctx in contexts]
        local = getattr(obj, "local_context_data", None)
        if isinstance(local, dict) and local:
            rendered = _deep_merge(rendered, local)
            sources.append({"kind": "local", "name": LOCAL_SOURCE_NAME})
        return {"rendered": rendered, "applied": [ctx.name for ctx in contexts],
                "sources": sources}


def render_config_context(obj, contexts: ContextSet | None = None):
    """Return the rendered context of a device/VM::

        {"rendered": {...}, "applied": [context names],
         "sources": [{"kind": "context", "id", "name", "weight"}, ...,
                     {"kind": "local", "name": "Local context data"}]}

    ``applied`` lists the matching contexts in merge order; ``sources`` is the
    same plus the object's own data last, when it has any. ``obj`` must have
    ``tenant_id``, ``site``, ``role_id`` and ``platform_id``. ``contexts`` is
    the tenant's :class:`ContextSet` when many objects are rendered; they may
    share parts of ``rendered``, so nothing may write to it.
    """
    if contexts is None or contexts.tenant_id != obj.tenant_id:
        contexts = ContextSet(obj.tenant_id)
    return contexts.render(obj)
