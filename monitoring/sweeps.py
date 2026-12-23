"""What the last discovery sweep of a prefix found: how many addresses answered,
how many of them were new, and how many that answered before no longer do.

Every sweep goes through here: one made in the scheduler or a request, one cut
in parts for the workers, and one an Outpost makes. Best effort: a sweep is
never lost over its record.
"""
from __future__ import annotations

import ipaddress
import logging
import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import PrefixSweep

log = logging.getLogger("monitoring.discovery")

#: A sweep that has not reported for this long was cut off.
CUT_OFF = timedelta(minutes=15)


#: *Discover now* for an Outpost that never comes back is forgotten after this.
ASKED = timedelta(days=1)


def ask(prefix) -> None:
    """Have the prefix's Outpost sweep it at its next contact."""
    PrefixSweep.objects.update_or_create(
        prefix=prefix, defaults={"requested_at": timezone.now()})


def asked_for(tenant, now) -> list:
    """The prefixes somebody pressed *Discover now* on, for their Outposts."""
    from api.models import Prefix

    return list(Prefix.objects.filter(tenant=tenant, pk__in=PrefixSweep.objects.filter(
        requested_at__gt=now - ASKED).values("prefix_id")).select_related("vrf"))


def begin(prefix, parts: int = 1):
    """A sweep of ``prefix`` starts now, in ``parts``. Returns what its reports
    are known by. What answered before stays, to compare with."""
    run = uuid.uuid4()
    PrefixSweep.objects.update_or_create(prefix=prefix, defaults={
        "run": run, "started_at": timezone.now(), "finished_at": None, "parts_left": parts,
        "requested_at": None,
        "hosts": 0, "responders": 0, "created": 0, "gone": 0})
    return run


def report(prefix, run, alive, created: int, *, count: int, first=None, unknown=()) -> None:
    """One part is through: ``count`` addresses from ``first`` (the network's
    first when None). ``unknown`` could not be asked: neither there nor gone."""
    try:
        with transaction.atomic():
            row = PrefixSweep.objects.select_for_update().filter(prefix=prefix, run=run).first()
            if row is not None:
                _add(row, prefix.cidr, alive, created, count, first, unknown)
    except Exception:  # noqa: BLE001 - see above
        log.warning("discovery: the result of %s was not kept", prefix.cidr, exc_info=True)


def _add(row, cidr, alive, created, count, first, unknown) -> None:
    net = ipaddress.ip_network(cidr, strict=False)
    base = int(net.network_address)
    before = bytearray(row.answered if row.cidr == str(net) else b"")
    size = net.num_addresses // 8 + 1
    before.extend(bytes(max(0, size - len(before))))
    now = {int(ipaddress.ip_address(a)) - base for a in alive}
    skip = {int(ipaddress.ip_address(a)) - base for a in unknown}
    start = 0 if first is None else int(ipaddress.ip_address(first)) - base
    # A whole sweep includes the network's own two addresses, never asked.
    end = net.num_addresses if first is None else start + count
    for at in range(start, end):
        bit = 1 << (at & 7)
        if at in now:
            before[at >> 3] |= bit
        elif before[at >> 3] & bit and at not in skip:
            row.gone += 1
            before[at >> 3] &= ~bit
    row.answered, row.cidr = bytes(before), str(net)
    row.hosts += count
    row.responders += len(now)
    row.created += created
    row.parts_left = max(0, row.parts_left - 1)
    if not row.parts_left:
        row.finished_at = timezone.now()
    row.save()


def handed_out(prefix_ids) -> None:
    """An Outpost has been given these to sweep."""
    from api.models import Prefix

    for prefix in Prefix.objects.filter(pk__in=list(prefix_ids)):
        begin(prefix)


def reported(prefix, alive, created: int, now) -> None:
    """An Outpost's answer. It names no run: there is one at a time."""
    from api.models import usable_host_count

    net = prefix.network
    if net is None:
        return
    row = PrefixSweep.objects.filter(
        prefix=prefix, finished_at=None, started_at__isnull=False).first()
    report(prefix, row.run if row else begin(prefix), alive, created,
           count=usable_host_count(net))


def running(row, now) -> bool:
    return (row is not None and row.finished_at is None and row.started_at is not None
            and row.started_at > now - CUT_OFF)


def waiting(row, now) -> bool:
    return row is not None and row.requested_at is not None and row.requested_at > now - ASKED
