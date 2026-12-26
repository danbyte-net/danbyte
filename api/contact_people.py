"""Danbyte accounts as contacts.

A contact may be linked to an account (``Contact.user``): one per person per
tenant, made by picking the person in an object's attach picker. The linked
contact's name and email follow the account; phone, title, hours and the
rest stay the contact's own.

The name and email are copied onto the contact, not read from the account
each time. Everything that already reads a contact - exports, search, the
REST API, notifications, sorting and filtering - keeps reading the same two
columns, and a deleted or deactivated account leaves a contact that still
says who it was. :func:`sync_user_contacts` keeps the copies current; it runs
from a ``post_save`` on the user model, so every path that renames an account
(user administration, the profile page, an LDAP or SSO login) is covered.
"""
from __future__ import annotations

from django.db import IntegrityError, transaction

#: User fields a linked contact copies. A save touching none of them (a
#: login's ``last_login``) skips the sync.
SYNCED_USER_FIELDS = frozenset(
    {"first_name", "last_name", "email", "username", "is_active"}
)


def display_name(user) -> str:
    """The name a person goes by: the people API's ``display_name``."""
    return f"{user.first_name} {user.last_name}".strip() or user.username


def _name_taken(tenant, name: str, exclude_pk=None) -> bool:
    from .models import Contact

    qs = Contact.objects.filter(tenant=tenant, name=name)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    return qs.exists()


def contact_name_for(user, tenant, exclude_pk=None) -> str:
    """The person's name, made unique among the tenant's contacts (names are
    unique per tenant): ``Jane Doe``, else ``Jane Doe (jdoe)``, else that
    with a number."""
    from .models import Contact

    limit = Contact._meta.get_field("name").max_length
    base = display_name(user)[:limit]
    if not _name_taken(tenant, base, exclude_pk):
        return base
    if base != user.username:
        suffix = f" ({user.username})"
        named = base[: limit - len(suffix)] + suffix
        if not _name_taken(tenant, named, exclude_pk):
            return named
    else:
        named = base
    n = 2
    while True:
        suffix = f" {n}"
        candidate = named[: limit - len(suffix)] + suffix
        if not _name_taken(tenant, candidate, exclude_pk):
            return candidate
        n += 1


def contact_for_user(tenant, user):
    """The tenant's contact for ``user``: their linked one, else a plain
    contact that already has their name and email (adopted and linked),
    else a new one. Returns ``(contact, created)``.

    The caller checks that ``user`` is a member of ``tenant`` and that the
    requester may pick people and add contacts."""
    from .models import Contact

    existing = Contact.objects.filter(tenant=tenant, user=user).first()
    if existing is not None:
        return existing, False
    name = display_name(user)
    email = (user.email or "").strip()
    if email:
        # A plain contact someone typed in for this person before (or the
        # one left behind when their account was deactivated): same name,
        # same address. Link it instead of making a near-duplicate.
        twin = Contact.objects.filter(
            tenant=tenant, user__isnull=True, name=name, email__iexact=email
        ).first()
        if twin is not None:
            twin.user = user
            twin.email = email
            twin.account_was = None
            twin.save(update_fields=["user", "email", "account_was", "updated_at",
                                     *_take_hours(twin, user)])
            return twin, False
    try:
        with transaction.atomic():
            contact = Contact(
                tenant=tenant, user=user,
                name=contact_name_for(user, tenant), email=email,
            )
            _take_hours(contact, user)
            contact.save(force_insert=True)
    except IntegrityError:
        # A concurrent pick of the same person linked one first.
        contact = Contact.objects.filter(tenant=tenant, user=user).first()
        if contact is None:
            raise
        return contact, False
    return contact, True


def picked_contact(picker, tenant, uid: int):
    """The contact of the person ``picker`` picked by the id of the account,
    made when there is none. Refused as a field error or a 403, so nobody links
    an account that isn't this tenant's or that they may not see."""
    from rest_framework.exceptions import PermissionDenied, ValidationError

    from auth_api import rbac
    from auth_api.people_api import may_pick_people, named_members

    from .models import Contact

    if not may_pick_people(picker, tenant):
        raise PermissionDenied("You can't pick people in this tenant.")
    # Members only, whoever asks: a superuser's people picker lists every
    # account, but a contact belongs to this tenant.
    person = named_members(tenant, picker).filter(pk=uid).first()
    if person is None:
        raise ValidationError({"user_id": "Not a member of this tenant."})
    if not Contact.objects.filter(tenant=tenant, user=person).exists() and \
            not rbac.has_action(picker, tenant, "contact", "add"):
        raise PermissionDenied("This person has no contact yet, and you can't add contacts.")
    return contact_for_user(tenant, person)[0]


def _take_hours(contact, user) -> list[str]:
    """A newly linked contact without hours gets those the person stated
    (auth_api.working_hours); the fields it set."""
    profile = getattr(user, "profile", None)
    if contact.business_hours or profile is None or not profile.working_hours:
        return []
    contact.business_hours = profile.working_hours
    contact.business_hours_tz = profile.working_hours_tz
    return ["business_hours", "business_hours_tz"]


def unlink_user_contacts(user) -> None:
    """Turn ``user``'s linked contacts into plain ones. Saved one by one so
    the change log records each."""
    from .models import Contact

    for contact in Contact.objects.filter(user=user):
        contact.user = None
        contact.account_was = user.pk
        contact.save(update_fields=["user", "account_was", "updated_at"])


def sync_user_contacts(user) -> None:
    """Bring ``user``'s linked contacts' name and email up to date, or
    unlink them when the account is deactivated."""
    from .models import Contact

    if not user.is_active:
        unlink_user_contacts(user)
        return
    email = (user.email or "").strip()
    for contact in Contact.objects.filter(user=user).select_related("tenant"):
        changed = []
        if contact.name != display_name(user):
            name = contact_name_for(user, contact.tenant, exclude_pk=contact.pk)
            if name != contact.name:
                contact.name = name
                changed.append("name")
        if contact.email != email:
            contact.email = email
            changed.append("email")
        if changed:
            contact.save(update_fields=[*changed, "updated_at"])


def _on_user_save(sender, instance, created, update_fields=None, **kwargs):
    if created or kwargs.get("raw"):
        return
    if update_fields is not None and not (set(update_fields) & SYNCED_USER_FIELDS):
        return
    sync_user_contacts(instance)


def _on_user_delete(sender, instance, **kwargs):
    # The foreign key's SET_NULL is a bulk update the change log never
    # sees; unlinking first records it.
    unlink_user_contacts(instance)


def connect_signals() -> None:
    from django.contrib.auth import get_user_model
    from django.db.models.signals import post_save, pre_delete

    User = get_user_model()
    post_save.connect(_on_user_save, sender=User, dispatch_uid="contact_people:save")
    pre_delete.connect(_on_user_delete, sender=User, dispatch_uid="contact_people:delete")
