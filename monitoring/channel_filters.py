"""Which messages a channel takes, by site, device role and tag (#245).

The kinds that are set must all match, of one kind any value does. A message
that is about no address, device or prefix has no place, so a channel with a
filter doesn't get it.
"""
from __future__ import annotations

from dataclasses import dataclass

from django.contrib.postgres.expressions import ArraySubquery
from django.db.models import OuterRef

from core.tags import TAGS, tags_of

#: The annotation of :func:`with_filters`, and the relation it holds the ids of.
_IDS = {"only_sites": "match_sites", "only_roles": "match_roles", "only_tags": "match_tags",
        "team_ids": "oncall_teams"}


def with_filters(channels):
    """``channels`` with the ids of their filters and on-call teams, in the
    query that reads them."""
    made = {}
    for name, field in _IDS.items():
        link = channels.model._meta.get_field(field)
        through = link.remote_field.through
        made[name] = ArraySubquery(through._default_manager.filter(
            notificationchannel=OuterRef("pk")).order_by().values(f"{link.m2m_reverse_field_name()}_id"))
    return channels.annotate(**made)


def ids_of(channel, name: str):
    """The ids of one filter, or of the teams (``team_ids``)."""
    known = getattr(channel, name, None)
    if known is None:
        known = list(getattr(channel, _IDS[name]).values_list("pk", flat=True))
        setattr(channel, name, known)
    return known


def limited(channel) -> bool:
    return any(ids_of(channel, n) for n in ("only_sites", "only_roles", "only_tags"))


@dataclass(frozen=True)
class Place:
    site: object = None
    role: object = None
    tags: frozenset = frozenset()


def _tag_ids(*objects) -> frozenset:
    return frozenset(t.pk for o in objects if o is not None for t in tags_of(o))


def place_of_device(device) -> Place:
    return Place(device.site_id, device.role_id, _tag_ids(device))


def place_of_prefix(prefix) -> Place:
    return Place(prefix.site_id, None, _tag_ids(prefix))


def _place_of_ip(ip) -> Place:
    on = ip.assigned_device or ip.assigned_vm
    site = (getattr(on, "site_id", None) or ip.site_id
            or getattr(ip.prefix, "site_id", None))
    return Place(site, getattr(on, "role_id", None),
                 _tag_ids(ip, ip.assigned_device, ip.assigned_vm))


class Places:
    """The places of addresses, each read once. Shared by the channels of one
    message."""

    def __init__(self):
        self._known: dict = {}

    def load(self, ip_ids) -> None:
        from api.models import Device, IPAddress, VirtualMachine

        wanted = {i for i in ip_ids if i is not None} - self._known.keys()
        if not wanted:
            return
        rows = list(IPAddress.objects.filter(pk__in=wanted).select_related("prefix")
                    .prefetch_related(TAGS))
        for model, link in ((Device, "assigned_device"), (VirtualMachine, "assigned_vm")):
            ids = {getattr(r, f"{link}_id") for r in rows} - {None}
            found = {o.pk: o for o in model.objects.filter(
                pk__in=ids).only("pk", "site", "role").prefetch_related(TAGS)} \
                if ids else {}
            for r in rows:
                setattr(r, link, found.get(getattr(r, f"{link}_id")))
        self._known |= dict.fromkeys(wanted, Place())
        self._known |= {r.pk: _place_of_ip(r) for r in rows}

    def of(self, ip_id) -> Place:
        self.load([ip_id])
        return self._known.get(ip_id) or Place()


def share_places(channels, ip_ids) -> None:
    """Read the places of all addresses at once, when a channel asks for them."""
    asking = [c for c in channels if limited(c)]
    if asking:
        places = Places()
        places.load(ip_ids)
        for c in asking:
            c.places = places


def takes(channel, place: Place) -> bool:
    sites, roles, tags = (ids_of(channel, n) for n in ("only_sites", "only_roles", "only_tags"))
    return ((not sites or place.site in sites) and (not roles or place.role in roles)
            and (not tags or not place.tags.isdisjoint(tags)))


def takes_address(channel, ip_id) -> bool:
    if not limited(channel):
        return True
    if ip_id is None:
        return False
    if getattr(channel, "places", None) is None:
        channel.places = Places()
    if isinstance(ip_id, str):
        from uuid import UUID

        ip_id = UUID(ip_id)
    return takes(channel, channel.places.of(ip_id))
