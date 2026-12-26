"""What a source read about a device or VM, told to whoever compares it with
what is recorded (#451).

A poller or sync that learns a serial number or a software version calls
:func:`report`. It need not know who listens (``discovery.readings``), and a
fault there never costs the poll.
"""
from __future__ import annotations

import logging

from django.dispatch import Signal
from django.utils import timezone

log = logging.getLogger(__name__)

#: Sent with ``host`` (a Device or VirtualMachine), ``source``, ``values``
#: (``{field: text}``) and ``at``.
host_read = Signal()


def report(host, source: str, at=None, **values) -> None:
    """``source`` read ``values`` (``serial_number``, ``software_version``) from
    or about ``host``. A blank value says nothing."""
    values = {k: str(v).strip() for k, v in values.items() if v and str(v).strip()}
    if host is None or host.pk is None or not values:
        return
    for _receiver, got in host_read.send_robust(sender=type(host), host=host, source=source,
                                                values=values, at=at or timezone.now()):
        if isinstance(got, Exception):
            log.error("a listener of host reads failed", exc_info=got)
