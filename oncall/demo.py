"""On-call demo data: three teams, a cover, one person away and one gap.
Only ``manage.py seed_demo`` calls this; a normal installation has no team."""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from django.utils import timezone

from api.models import Contact

from . import schedule as sc
from .models import OnCallAbsence, OnCallMember, OnCallRotation, OnCallShift, OnCallTeam

ZONE = "Europe/Copenhagen"
PEOPLE = {
    "Anna Holm": "+45 55 50 01 01", "Bo Lund": "+45 55 50 01 02", "Carla Rossi": "+45 55 50 01 03",
    "David Berg": "+45 55 50 01 04", "Eva Skov": "+45 55 50 01 05", "Per Dahl": "+45 55 50 01 06",
    "Mia Krogh": "+45 55 50 01 07", "Operations manager": "+45 55 50 01 00",
}
WORKDAYS = {str(d): [["07:00", "17:00"]] for d in range(5)}
#: name, color, description, turn, hours, members
TEAMS = [
    ("Network", "#2563eb", "Switches, routers, firewalls and WAN", 7, {},
     ["Anna Holm", "Bo Lund", "Carla Rossi"]),
    ("Servers", "#16a34a", "Servers, storage and virtual machines", 7, WORKDAYS,
     ["David Berg", "Eva Skov"]),
    ("OT", "#d97706", "PLCs and the networks of the plants", 1, {}, ["Per Dahl", "Mia Krogh"]),
]


def seed(tenant) -> int:
    """Add what isn't there. Teams that are there stay as they are."""
    people = {}
    for name, phone in PEOPLE.items():
        email = f"{name.split()[0].lower()}@example.com"
        people[name], _ = Contact.objects.get_or_create(
            tenant=tenant, name=name, defaults={"phone": phone, "email": email})
    today = timezone.now().astimezone(ZoneInfo(ZONE)).date()
    monday = today - dt.timedelta(days=today.weekday())

    def at(days, hour):
        return sc.instant(today + dt.timedelta(days=days), hour * 60, ZoneInfo(ZONE))

    made = {}
    for name, color, description, turn, hours, members in TEAMS:
        team, new = OnCallTeam.objects.get_or_create(tenant=tenant, name=name, defaults={
            "color": color, "description": description, "timezone": ZONE, "hours": hours,
            "fallback": people["Operations manager"]})
        if not new:
            continue
        made[name] = team
        rotation = OnCallRotation.objects.create(
            tenant=tenant, team=team, starts_on=monday - dt.timedelta(days=28), turn_days=turn)
        OnCallMember.objects.bulk_create([
            OnCallMember(rotation=rotation, contact=people[m], position=n)
            for n, m in enumerate(members)])
    if "Network" in made:
        OnCallShift.objects.create(
            tenant=tenant, team=made["Network"], contact=people["Eva Skov"], start=at(2, 16),
            end=at(3, 8), is_cover=True, note="Swapped for one evening")
    if "OT" in made:
        # Per is away, and still planned by hand on one of those days: a gap.
        OnCallAbsence.objects.create(
            tenant=tenant, contact=people["Per Dahl"], start=at(4, 0), end=at(9, 0),
            note="Holiday")
        OnCallShift.objects.create(
            tenant=tenant, team=made["OT"], contact=people["Per Dahl"], start=at(5, 8),
            end=at(6, 8), note="Stop of line 2")
    return len(made)
