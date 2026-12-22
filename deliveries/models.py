"""Deliveries: equipment sent from one site of a tenant to another
(docs/features/deliveries.md).

A delivery's state is fixed in code because behaviour hangs on it:
``preparing`` -> ``sent`` -> ``partly delivered`` -> ``delivered``, or
``cancelled``. A decline is a cancel by the destination; it records who and
why. Its items are devices and stock parts; a device or part is in at most
one open delivery, which the database holds to.

Each item keeps what Send changed (``before`` and ``after``), so a cancel or
a decline can put it back, and can tell when something changed it since.
"""
from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from api.models import NumIdMixin
from core.models import Tenant, TimestampedModel


def KEEP_UNLESS_OPEN(collector, field, sub_objs, using):
    """``on_delete`` for a delivery's sites: a site with an open delivery
    is not deleted (restricted, so a whole tenant still goes); a closed one
    keeps its history with the site's name."""
    from django.db.models.deletion import RESTRICT, SET_NULL

    open_ones = sub_objs.filter(state__in=Delivery.OPEN_STATES)
    if open_ones:
        RESTRICT(collector, field, open_ones, using)
    SET_NULL(collector, field, sub_objs.exclude(state__in=Delivery.OPEN_STATES), using)


def CLOSE_ITEM(collector, field, sub_objs, using):
    """``on_delete`` for an item's device or part: the item stays, without
    its object, and is no longer open (``deliveries.signals`` settles the
    delivery once the delete is committed)."""
    collector.add_field_update(field, None, sub_objs)
    open_items = sub_objs.filter(state__in=DeliveryItem.OPEN_STATES)
    if open_items:
        collector.add_field_update(
            DeliveryItem._meta.get_field("state"), DeliveryItem.REMOVED, open_items)


class Delivery(NumIdMixin, TimestampedModel):
    PREPARING = "preparing"
    SENT = "sent"
    PARTLY = "partly_delivered"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    STATE_CHOICES = [
        (PREPARING, "Preparing"),
        (SENT, "Sent"),
        (PARTLY, "Partly delivered"),
        (DELIVERED, "Delivered"),
        (CANCELLED, "Cancelled"),
    ]
    OPEN_STATES = (PREPARING, SENT, PARTLY)
    #: On its way: the destination is told and may confirm or decline.
    UNDER_WAY = (SENT, PARTLY)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="deliveries")
    state = models.CharField(max_length=20, choices=STATE_CHOICES, default=PREPARING)
    destination = models.ForeignKey(
        "api.Site", on_delete=KEEP_UNLESS_OPEN, null=True, blank=True,
        related_name="incoming_deliveries",
    )
    destination_name = models.CharField(max_length=100, blank=True, default="")
    origin = models.ForeignKey(
        "api.Site", on_delete=KEEP_UNLESS_OPEN, null=True, blank=True,
        related_name="outgoing_deliveries",
        help_text="The sending site; empty when a supplier sends.",
    )
    origin_name = models.CharField(max_length=100, blank=True, default="")
    supplier = models.CharField(max_length=200, blank=True, default="")
    responsible = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    # Picked by the sender: told with the destination's own people.
    tell_users = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="+")
    tell_groups = models.ManyToManyField("auth.Group", blank=True, related_name="+")
    carrier = models.CharField(max_length=100, blank=True, default="")
    tracking = models.CharField(
        max_length=500, blank=True, default="",
        help_text="A tracking number or a link to the carrier's page.",
    )
    expected_on = models.DateField(null=True, blank=True)
    note = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    sent_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    sent_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    declined = models.BooleanField(default=False)
    reason = models.TextField(
        blank=True, default="", help_text="Why it was cancelled or declined.")
    late_told_on = models.DateField(
        null=True, blank=True,
        help_text="When both sides were told it is late; then only the daily mail lists it.",
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "deliveries"
        indexes = [models.Index(fields=["tenant", "state"])]

    def __str__(self) -> str:
        return f"Delivery {self.numid}" if self.numid else "Delivery"

    @property
    def is_open(self) -> bool:
        return self.state in self.OPEN_STATES

    @property
    def from_name(self) -> str:
        if self.origin_id:
            return self.origin.name if self.origin else self.origin_name
        return self.supplier or self.origin_name

    @property
    def to_name(self) -> str:
        return self.destination.name if self.destination else self.destination_name

    @property
    def sender_site_id(self):
        """The site that sends: the origin, or for a supplier the destination."""
        return self.origin_id or self.destination_id


class DeliveryItem(TimestampedModel):
    PENDING = "pending"
    MISSING = "missing"
    DAMAGED = "damaged"
    DELIVERED = "delivered"
    RETURNED = "returned"
    REMOVED = "removed"
    STATE_CHOICES = [
        (PENDING, "On the way"),
        (MISSING, "Missing"),
        (DAMAGED, "Damaged"),
        (DELIVERED, "Delivered"),
        (RETURNED, "Returned"),
        (REMOVED, "Removed"),
    ]
    #: Still in the delivery: a device or part is in at most one of these.
    OPEN_STATES = (PENDING, MISSING, DAMAGED)

    DEVICE = "device"
    PART = "part"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    delivery = models.ForeignKey(Delivery, on_delete=models.CASCADE, related_name="items")
    kind = models.CharField(max_length=8, choices=[(DEVICE, "Device"), (PART, "Part")])
    device = models.ForeignKey(
        "api.Device", on_delete=CLOSE_ITEM, null=True, blank=True,
        related_name="delivery_items",
    )
    part = models.ForeignKey(
        "api.InventoryItem", on_delete=CLOSE_ITEM, null=True, blank=True,
        related_name="delivery_items",
    )
    name = models.CharField(max_length=255, blank=True, default="")
    state = models.CharField(max_length=10, choices=STATE_CHOICES, default=PENDING)
    note = models.CharField(max_length=500, blank=True, default="")
    #: What Send changed, as it was, and as Send left it (attnames).
    before = models.JSONField(default=dict, blank=True)
    after = models.JSONField(default=dict, blank=True)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["device"], condition=Q(state__in=("pending", "missing", "damaged")),
                name="uniq_open_delivery_device",
            ),
            models.UniqueConstraint(
                fields=["part"], condition=Q(state__in=("pending", "missing", "damaged")),
                name="uniq_open_delivery_part",
            ),
            models.CheckConstraint(
                condition=Q(device__isnull=True) | Q(part__isnull=True),
                name="deliveryitem_one_object",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def is_open(self) -> bool:
        return self.state in self.OPEN_STATES


class DeliveryNotice(models.Model):
    """A person told about an incoming delivery, for the corner card: shown
    until opened or closed."""

    id = models.BigAutoField(primary_key=True)
    delivery = models.ForeignKey(Delivery, on_delete=models.CASCADE, related_name="notices")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["delivery", "user"], name="uniq_delivery_notice"),
        ]
        indexes = [models.Index(fields=["user", "seen_at"])]


def FORGET_ADDRESS(collector, field, sub_objs, using):
    """``on_delete`` for the account of somebody who was told: their name
    stays, their address goes."""
    collector.add_field_update(field, None, sub_objs)
    collector.add_field_update(DeliveryEvent._meta.get_field("address"), "", sub_objs)


class DeliveryEvent(models.Model):
    """One thing that happened to a delivery, written with it and never
    edited (``deliveries.activity``). Being told is one row per recipient."""

    class Kind(models.TextChoices):
        MADE = "made", "Made"
        SENT = "sent", "Sent"
        CHANGED = "changed", "Changed"
        CONFIRMED = "confirmed", "Confirmed"
        REMOVED = "removed", "Taken out"
        DECLINED = "declined", "Declined"
        CANCELLED = "cancelled", "Cancelled"
        CLOSED = "closed", "Closed"
        LATE = "late", "Overdue"
        TOLD = "told", "Told"

    class Mail(models.TextChoices):
        """What became of the mail to one recipient. Empty: not known, for
        one from before this was kept."""

        SENT = "sent", "Email sent"
        FAILED = "failed", "Email failed"
        NO_ADDRESS = "no_address", "Email not sent: no address"
        TURNED_OFF = "turned_off", "Email not sent: turned off in their preferences"
        NO_SERVER = "no_server", "Email not sent: no mail server is set up"

    id = models.BigAutoField(primary_key=True)
    delivery = models.ForeignKey(Delivery, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    at = models.DateTimeField(default=timezone.now)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    #: The name as it was, for when the account is gone.
    user_name = models.CharField(max_length=255, blank=True, default="")
    #: What they wrote: a reason.
    comment = models.TextField(blank=True, default="")
    #: By kind: ``from``, ``to``, ``rows``, ``changes``, ``state``, ``due``;
    #: for being told ``about``, the kind of event it was about.
    data = models.JSONField(default=dict, blank=True)
    # Being told: who, or a site's shared mailbox, and how.
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=FORGET_ADDRESS, null=True, blank=True,
        related_name="+",
    )
    recipient_name = models.CharField(max_length=255, blank=True, default="")
    address = models.CharField(max_length=254, blank=True, default="")
    bell = models.BooleanField(default=False)
    mail = models.CharField(max_length=10, choices=Mail.choices, blank=True, default="")

    class Meta:
        ordering = ["-at", "-id"]
        indexes = [models.Index(fields=["delivery", "-at"])]

    def __str__(self) -> str:
        return f"{self.delivery_id}: {self.kind}"
