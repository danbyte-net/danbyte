"""Who may hand out the power to make superusers.

*Grant superuser* on users is as good as being a superuser: its holder can set
the flag on their own account. So only somebody who has it
(:func:`auth_api.permissions.can_grant_superuser`) gives it to others, by any
road that leads there:

* a permission gets the verb, or one that has it gets a new holder, is switched
  on or loses its limit to tenants;
* somebody, or a group of a directory or provider, comes into a group that
  holds one;
* an account that has the power (:func:`strong`) is taken over: by a new
  password, name or address, or by a directory or provider that answers for it
  and is moved to another server.

Taking the power away needs nothing extra. These helpers say what a change
does; the serializers refuse it on the field that does it.
"""
from __future__ import annotations

from django.contrib.auth.models import Group, User
from django.db.models import Q

VERB = "grant_superuser"

VERB_REFUSED = "Only someone with this right can give it to others."
HOLDER_REFUSED = "This permission can make superusers. Only someone who has that right can add people."
WIDER_REFUSED = "This permission can make superusers. Only someone who has that right can do this."
ACCOUNT_REFUSED = "This user can make superusers. Only someone who has that right can change this."
SERVER_REFUSED = "Superusers sign in through this. Only someone who can make superusers can change it."


def group_refused(names) -> str:
    return (f"{', '.join(sorted(names))}: this group can make superusers. Only someone who has "
            "that right can add people.")


def may_give(actor) -> bool:
    from .permissions import can_grant_superuser

    return actor is not None and can_grant_superuser(actor)


def carries(object_types, actions) -> bool:
    """Whether a permission of these types and actions has the verb. ``"*"``
    doesn't reach users, so the verb does nothing there."""
    return "user" in (object_types or []) and VERB in (actions or [])


def _grants():
    """The permissions that give the power now: a limit to tenants takes it
    away (``can_grant_superuser``)."""
    from .models import ObjectPermission

    return ObjectPermission.objects.filter(
        enabled=True, tenants__isnull=True,
        object_types__contains=["user"], actions__contains=[VERB])


def strong_groups():
    """The groups whose members can make superusers."""
    return Group.objects.filter(object_permissions__in=_grants()).distinct()


def holders():
    """The accounts that can make superusers through a permission."""
    grants = _grants()
    return User.objects.filter(
        Q(pk__in=grants.values("users")) | Q(groups__in=strong_groups().values("pk"))).distinct()


def is_holder(user) -> bool:
    return user.pk is not None and holders().filter(pk=user.pk).exists()


def is_strong(user) -> bool:
    """Whether taking over this account is worth a guard: a superuser, Django
    staff, or somebody who can make superusers."""
    return bool(user.is_superuser or user.is_staff) or is_holder(user)


def strong():
    """The accounts of :func:`is_strong`."""
    return User.objects.filter(
        Q(is_superuser=True) | Q(is_staff=True) | Q(pk__in=holders().values("pk")))


# ─── groups ──────────────────────────────────────────────────────────────────


def new_strong_groups(groups, had=()) -> list[str]:
    """The names of the ``groups`` that give the power and aren't in ``had``."""
    new = {g.pk for g in groups} - set(had)
    return list(strong_groups().filter(pk__in=new).values_list("name", flat=True)) if new else []


# ─── permissions ─────────────────────────────────────────────────────────────


def permission_problems(instance, attrs) -> dict[str, list[str]]:
    """What in ``attrs``, the checked values of a permission form, gives the
    power to somebody, by field. ``instance`` is the permission, None for a new
    one."""
    def now(name, default):
        return attrs.get(name, getattr(instance, name, default))

    if not carries(now("object_types", []), now("actions", [])):
        return {}
    if instance is None or not carries(instance.object_types, instance.actions):
        by = "actions" if instance is None or VERB not in (instance.actions or []) \
            else "object_types"
        return {by: [VERB_REFUSED]}
    out = {}
    for field, name in (("groups", "group_ids"), ("users", "user_ids")):
        if field in attrs:
            had = set(getattr(instance, field).values_list("pk", flat=True))
            if {o.pk for o in attrs[field]} - had:
                out[name] = [HOLDER_REFUSED]
    if attrs.get("enabled") and not instance.enabled:
        out["enabled"] = [WIDER_REFUSED]
    if "tenant_ids" in attrs and not attrs["tenant_ids"] and instance.tenants.exists():
        out["tenant_ids"] = [WIDER_REFUSED]
    return out


# ─── accounts ────────────────────────────────────────────────────────────────


def account_problems(user, attrs) -> dict[str, list[str]]:
    """What in ``attrs``, the checked values of a user form, would let somebody
    else sign in as ``user``, who can make superusers."""
    profile = getattr(user, "profile", None)
    fields = [f for f in ("username", "email") if f in attrs and attrs[f] != getattr(user, f)]
    fields += [f for f in ("password", "send_invite") if attrs.get(f)]
    if attrs.get("is_active") and not user.is_active:
        fields.append("is_active")
    source = attrs.get("set_auth_source")
    if source is not None and source != getattr(profile, "auth_source", "local"):
        fields.append("set_auth_source")
    if attrs.get("set_require_mfa") is False and getattr(profile, "require_mfa", False):
        fields.append("set_require_mfa")
    if not fields or not is_holder(user):
        return {}
    return {f: [ACCOUNT_REFUSED] for f in fields}


# ─── directories and providers ───────────────────────────────────────────────

#: What decides who answers for a name, and with which groups. Not the account
#: that searches, nor the switch that turns the directory on.
LDAP_FIELDS = (
    "ldap_server_uri", "ldap_start_tls", "ldap_ignore_cert", "ldap_user_search_base",
    "ldap_user_search_filter", "ldap_group_search_base", "ldap_group_type",
)
SSO_FIELDS = (
    "protocol", "tenant", "oidc_issuer", "saml_idp_entity_id", "saml_idp_sso_url",
    "saml_idp_x509", "saml_idp_metadata_url", "claim_groups",
)


def _strong_mapping(mappings) -> bool:
    return mappings.filter(Q(grants_superuser=True) | Q(group__in=strong_groups())).exists()


def directory_is_strong(tenant=None) -> bool:
    """Whether the installation's directory, or that of ``tenant``, signs in
    somebody of :func:`strong` or makes one."""
    from .models import LDAPGroupMapping

    return strong().filter(
        profile__auth_source="ldap", profile__ldap_source_tenant=tenant).exists() or (
        tenant is None and _strong_mapping(LDAPGroupMapping.objects.filter(tenant__isnull=True)))


def provider_is_strong(provider) -> bool:
    """The same for an identity provider."""
    from .models import SsoGroupMapping

    if provider is None or provider.pk is None:
        return False
    return (strong().filter(profile__sso_provider=provider).exclude(profile__sso_subject="").exists()
            or _strong_mapping(SsoGroupMapping.objects.filter(provider=provider))
            or bool(provider.default_group_id
                    and strong_groups().filter(pk=provider.default_group_id).exists()))


def moved(instance, attrs, fields) -> dict[str, list[str]]:
    """The ``fields`` that ``attrs`` changes, each with the refusal. Space
    around a certificate, which a form trims, is no change."""
    def plain(value):
        return value.strip() if isinstance(value, str) else value

    return {f: [SERVER_REFUSED] for f in fields
            if f in attrs and plain(attrs[f]) != plain(getattr(instance, f))}


def mapping_problems(instance, attrs, *, group: str, names) -> dict[str, list[str]]:
    """What in ``attrs`` lets a directory's or provider's group give the power.
    ``group`` is the form's field for the group here, ``names`` the ones that
    say whose members get it."""
    def now(name):
        return attrs.get(name, getattr(instance, name, None))

    same = instance is not None and all(now(n) == getattr(instance, n) for n in names)
    out = {}
    if now("grants_superuser") and not (same and instance.grants_superuser):
        out["grants_superuser"] = [
            "Only someone who can make superusers can turn this on or change it."]
    to = now("group")
    if to is not None and not (same and instance.group_id == to.pk):
        strong_names = new_strong_groups([to])
        if strong_names:
            out[group] = [group_refused(strong_names)]
    return out
