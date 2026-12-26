"""How devices differ from the components their type defines: names only.

One implementation for one device (its *Sync from type* dialog) and for all of a
type (*Sync devices*). Each kind of component is read once for a chunk of
devices, never per device: 5,000 switches took 175,000 queries before.
"""
from __future__ import annotations

from collections import defaultdict

from .models import (
    _SYNC_KINDS,
    Module,
    _module_kinds,
    marker_referenced_names,
    module_component_names,
    prime_member_tokens,
    render_component_name,
)

#: Devices whose components are held in memory at once.
CHUNK = 500


def diffs(devices, device_type):
    """Yield ``(device, diff)`` for ``devices`` of ``device_type``, in order.
    ``diff`` is ``{kind: {"add": [...], "extra": [...]}}``, as
    :func:`api.models.diff_device_components` describes it."""
    markers = marker_referenced_names(device_type)
    names = {
        rel: [t.name for t in getattr(device_type, templates).all()]
        for rel, templates, _ in _SYNC_KINDS
    }
    expected: dict = {}

    def wanted(rel, positional, pos) -> frozenset:
        key = (rel, pos if positional else None)
        if key not in expected:
            # Faceplate/photo markers are expectations too: a marked port with
            # no template still means "this device has that port".
            raw = (*names[rel], *markers.get(rel, ()))
            expected[key] = frozenset(
                render_component_name(n, pos) if positional else n for n in raw)
        return expected[key]

    # What installed modules bring belongs to them, not to the type: it is never
    # extra (#333). Owned ones are matched by FK; the rendered names also cover
    # module interfaces from before ownership was recorded.
    owned_kinds = {k.key for k in _module_kinds()}
    devices = list(devices)
    for i in range(0, len(devices), CHUNK):
        chunk = devices[i:i + CHUNK]
        by_id = {d.pk: d for d in chunk}
        have = {rel: _names(by_id, type(chunk[0]), rel, rel in owned_kinds)
                for rel, _, _ in _SYNC_KINDS}
        from_modules: dict = defaultdict(lambda: defaultdict(set))
        prime_member_tokens(chunk)
        for module in Module.objects.filter(device__in=by_id).select_related(
                "module_bay", "module_type").prefetch_related(
                *(f"module_type__{k.templates}" for k in _module_kinds())):
            module.device = by_id[module.device_id]
            for key, got in module_component_names(module).items():
                from_modules[module.device_id][key].update(got)
        for device in chunk:
            out: dict = {}
            for rel, _, positional in _SYNC_KINDS:
                want = wanted(rel, positional, device.vc_position)
                rows = have[rel].get(device.pk, ())
                add = sorted(want - {name for name, _ in rows})
                extra = {name for name, in_module in rows if not in_module} - want
                extra = sorted(extra - from_modules[device.pk][rel]
                               if device.pk in from_modules else extra)
                if add or extra:
                    out[rel] = {"add": add, "extra": extra}
            yield device, out


def _names(ids, model, rel, may_be_owned) -> dict:
    """``{device id: [(name, belongs to a module)]}`` of one kind."""
    field = model._meta.get_field(rel)
    owner = field.field.attname
    columns = (owner, "name", *(("module_id",) if may_be_owned else ()))
    out: dict = {}
    for device_id, name, *module in field.related_model.objects.filter(
            **{f"{owner}__in": list(ids)}).order_by().values_list(*columns):
        out.setdefault(device_id, []).append((name, bool(module and module[0])))
    return out
