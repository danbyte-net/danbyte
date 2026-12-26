"""Many rows set to the same values, as fast as one UPDATE.

``queryset.update()`` tells nobody. This writes the change log and then sends
``post_save`` for each row, so webhooks, deploys on change, tag rules, the
vulnerability check and whoever listens later get what a ``save()`` of each row
gives them.

What only ``pre_save`` can see is not sent: receivers that read the row's old
values from the database would do so once per row. Use this for fields those
receivers leave alone (``device_type``, an address's ``prefix``), and never for
one that ``save()`` itself works on.
"""
from __future__ import annotations

from django.db import transaction
from django.db.models.signals import post_save
from django.utils import timezone

from audit.bulk import log_bulk_update
from core.batch_memo import batch_memo

#: Ids in one UPDATE.
CHUNK = 1000


def save_many(rows, **values) -> int:
    """Set ``values`` (field name → value) on ``rows``, instances of one model
    as they are in the database, and return how many were written."""
    from . import search_index

    rows = list(rows)
    if not rows:
        return 0
    model = type(rows[0])
    fields = {name: model._meta.get_field(name) for name in values}
    columns = {f.attname: getattr(values[name], "pk", values[name]) if f.is_relation
               else values[name] for name, f in fields.items()}
    stamp = {"updated_at": timezone.now()} if hasattr(model, "updated_at") else {}
    with transaction.atomic(), batch_memo(), search_index.deferred():
        for i in range(0, len(rows), CHUNK):
            model._default_manager.filter(pk__in=[r.pk for r in rows[i:i + CHUNK]]).update(
                **columns, **stamp)
        # It compares with the values the rows still hold.
        log_bulk_update(rows, columns)
        written = frozenset({*values, *stamp})
        for row in rows:
            for name, value in {**values, **stamp}.items():
                setattr(row, name, value)
            row._audit_old = None  # logged above; without it the audit has nothing to say
            post_save.send(sender=model, instance=row, created=False, raw=False,
                           using=row._state.db, update_fields=written)
    return len(rows)
