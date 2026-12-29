"""The change log of who may do what: accounts, groups, permissions, API
tokens and the sign-in configuration.

These rows are read by people deciding who had which right when, so an entry
says it in words ("groups: + Operators", "actions: + delete") and there is one
per change: a request that makes a user, puts them in two groups and gives them
a tenant writes one entry, not four.

How it works. The signals here call :func:`begin` before an object changes and
:func:`finish` after. ``begin`` keeps what the object was, in *facts*
(:data:`_FACTS`); ``finish`` compares and writes the entry, or widens the one
this request already wrote for the same object. Nothing changed, nothing
written - which is what a sign-in through a directory usually is.

Who reads an entry. Accounts and groups belong to the installation and entries
do not carry a tenant (``tenant`` is null). ``about_tenants`` lists the tenants
the change concerned, ``"*"`` for all of them. A deployment administrator reads
every entry; a tenant administrator those about their tenant, with the names of
people, groups, sites and tenants from elsewhere left out (:class:`Reader`);
nobody else reads any. ``about`` lists the other objects an entry is about, so a
group's page shows who joined it.

Values that name something are stored as ``{"k": kind, "id": ..., "n": name}``
and only become text for one reader at a time. Secrets never get here: a
password, a key and a client secret are not facts, only that they changed.
"""
from __future__ import annotations

import contextlib
import contextvars
from functools import cached_property

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_delete, pre_save

from .context import (
    current_cause,
    current_request_id,
    current_user,
    current_via,
    is_suspended,
)
from .models import ChangeAction, ChangeLogEntry

EVERYWHERE = "*"

USER = "auth.user"
GROUP = "auth.group"
PERMISSION = "auth_api.objectpermission"
TOKEN = "auth_api.apitoken"  # noqa: S105 - a model label
PROVIDER = "auth_api.identityprovider"
LDAP_MAPPING = "auth_api.ldapgroupmapping"
SSO_MAPPING = "auth_api.ssogroupmapping"

#: The types logged here and what an entry calls them.
TYPES: dict[str, str] = {
    USER: "User",
    GROUP: "Group",
    PERMISSION: "Permission",
    TOKEN: "API token",
    PROVIDER: "Identity provider",
    LDAP_MAPPING: "Directory group mapping",
    SSO_MAPPING: "SSO group mapping",
}

#: Settings that decide who may do or see what. Logged with the other settings;
#: an entry that changes one is an access entry too.
SETTINGS = frozenset({
    "enhanced_site_separation", "override_separation", "allow_site_settings",
    "people_visibility", "show_last_seen", "override_sharing", "allow_site_editor_delegation",
    "sites_may_send", "change_sets_need_approval", "max_token_mode", "max_script_mode",
    "max_agent_mode", "hide_local_login", "session_idle_timeout_minutes",
    # What is logged, and for how long.
    "changelog_detail", "changelog_retention_days", "access_log_retention_days",
    "routine_log_retention_days",
    # Who may keep a login, and what reads a stored secret.
    "tokens_may_read_secrets", "personal_logins", "personal_login_max_age_days",
    "personal_login_show_own", "prove_ask", "prove_minutes",
    # Who gets a shell from the browser, and for how long it lives.
    "ssh_terminal_enabled", "ssh_terminal_per_person", "ssh_terminal_total",
    "ssh_terminal_idle_minutes", "ssh_terminal_max_minutes", "ssh_terminal_keep_minutes",
})
_SETTINGS_ROWS = frozenset({"core.tenantsettings", "core.deploymentsettings"})
#: Rows that are about access whatever changes on them.
_ALWAYS = frozenset({"planning.approvalrule", "auth_api.siteaccessgroup", "core.scheduledjob"})


# ─── What an object is, in words ─────────────────────────────────────────────


def _ref(kind, id_, name, **more) -> dict:
    return {"k": kind, "id": str(id_), "n": str(name)[:150], **more}


def _refs(kind, rows) -> list[dict]:
    return [_ref(kind, pk, name) for pk, name in rows]


def _users(qs) -> list[dict]:
    return _refs("user", qs.order_by("username").values_list("pk", "username"))


def _groups(qs) -> list[dict]:
    return _refs("group", qs.order_by("name").values_list("pk", "name"))


def _tenants(qs) -> list[dict]:
    return _refs("tenant", qs.order_by("name").values_list("pk", "name"))


def _grants(qs) -> list[dict]:
    """With the tenants each is for: none is for all of them."""
    return [_ref("permission", p.pk, p.name, t=sorted(str(t.pk) for t in p.tenants.all()))
            for p in qs.order_by("name").prefetch_related("tenants")]


def _user(u) -> dict:
    from auth_api.models import UserProfile

    p = UserProfile.objects.filter(user=u).select_related("sso_provider").first() or (
        UserProfile(user=u))
    return {
        "username": u.username, "email": u.email, "first_name": u.first_name,
        "last_name": u.last_name, "is_active": u.is_active, "is_superuser": u.is_superuser,
        "is_staff": u.is_staff, "groups": _groups(u.groups),
        "tenants": _tenants(p.tenants) if p.pk else [],
        "role": p.role, "sign_in": p.auth_source,
        "identity_provider": p.sso_provider.name if p.sso_provider_id else None,
        "two_step_required": p.require_mfa, "two_step_app": p.mfa_totp_confirmed,
        "two_step_by_email": p.mfa_email,
    }


def _group(g) -> dict:
    from auth_api.models import GroupProfile

    p = GroupProfile.objects.filter(group=g).first()
    return {"name": g.name, "description": p.description if p else "",
            "built_in": bool(p and p.built_in)}


def _permission(p) -> dict:
    from auth_api.object_types import registry_payload

    words = {t["slug"]: t["label"] for t in registry_payload()}
    return {
        "name": p.name, "description": p.description, "enabled": p.enabled,
        "actions": sorted(str(a) for a in p.actions or []),
        "object_types": sorted("Every type" if t == "*" else words.get(t, str(t))
                               for t in p.object_types or []),
        "constraints": p.constraints or None,
        "tenants": _tenants(p.tenants),
        "sites": [_ref("site", pk, name, t=str(t)) for pk, name, t in
                  p.sites.order_by("name").values_list("pk", "name", "tenant_id")],
        "groups": _groups(p.groups), "users": _users(p.users),
    }


def _token(t) -> dict:
    return {"name": t.name, "prefix": t.prefix, "access": t.get_scope_display(),
            "for": [_ref("user", t.user_id, t.user.get_username())],
            "tenants": [_ref("tenant", t.tenant_id, t.tenant.name)],
            "expires_at": t.expires_at.isoformat() if t.expires_at else None,
            "may_read_stored_secrets": t.reads_secrets}


def _provider(p) -> dict:
    out = {f.name: getattr(p, f.name) for f in p._meta.concrete_fields
           if f.name not in ("id", "secrets", "created_at", "updated_at", "tenant",
                             "default_tenant", "default_group")}
    return {
        **out,
        "client_secret": "•••" if p.client_secret else None,
        "tenants": [_ref("tenant", p.tenant_id, p.tenant.name)] if p.tenant_id else [],
        "default_tenant": [_ref("tenant", p.default_tenant_id, p.default_tenant.name)]
        if p.default_tenant_id else [],
        "default_group": [_ref("group", p.default_group_id, p.default_group.name)]
        if p.default_group_id else [],
    }


def _ldap_mapping(m) -> dict:
    return {"directory_group": m.ldap_group_dn, "name": m.ldap_group_cn,
            "groups": [_ref("group", m.group_id, m.group.name)],
            "gives_superuser": m.grants_superuser,
            "tenants": [_ref("tenant", m.tenant_id, m.tenant.name)] if m.tenant_id else []}


def _sso_mapping(m) -> dict:
    tenant = m.provider.tenant
    return {"provider": m.provider.name, "provider_group": m.idp_group,
            "groups": [_ref("group", m.group_id, m.group.name)],
            "gives_superuser": m.grants_superuser,
            "tenants": [_ref("tenant", tenant.pk, tenant.name)] if tenant else []}


_FACTS = {USER: _user, GROUP: _group, PERMISSION: _permission, TOKEN: _token,
          PROVIDER: _provider, LDAP_MAPPING: _ldap_mapping, SSO_MAPPING: _sso_mapping}


def _gone(label, obj) -> dict:
    """What else to keep of an object that is being deleted."""
    if label == GROUP:
        return {"members": _users(obj.user_set),
                "permissions": _grants(obj.object_permissions)}
    if label == USER:
        return {"permissions": _grants(obj.object_permissions)}
    return {}


def _is_refs(value) -> bool:
    return isinstance(value, list) and bool(value) and isinstance(value[0], dict) and (
        "k" in value[0])


def _key(item):
    return item["id"] if isinstance(item, dict) else item


def _changes(old: dict, new: dict) -> dict:
    """``{field: {"old", "new"}}``. Of a list, only what left and what came."""
    out = {}
    for name in new:
        a, b = old.get(name), new[name]
        if a == b:
            continue
        if name != "constraints" and (isinstance(a, list) or isinstance(b, list)):
            had, has = {_key(i) for i in a or []}, {_key(i) for i in b or []}
            left = [i for i in a or [] if _key(i) not in has]
            came = [i for i in b or [] if _key(i) not in had]
            if left or came:  # not only renamed
                out[name] = {"old": left or None, "new": came or None}
            continue
        out[name] = {"old": a, "new": b}
    return out


# ─── Whom an entry is about ──────────────────────────────────────────────────


def _granted(**held) -> set[str]:
    """The tenants the enabled grants of ``held`` reach; ``"*"`` for one that
    names none."""
    from auth_api.models import ObjectPermission

    out = set()
    for pk in ObjectPermission.objects.filter(enabled=True, **held).values_list(
            "tenants", flat=True):
        out.add(EVERYWHERE if pk is None else str(pk))
    return out


def _ids(items) -> set[str]:
    return {i["id"] for i in items or [] if isinstance(i, dict)}


def _group_tenants(ids) -> set[str]:
    from auth_api.models import SiteAccessGroup

    ids = [i for i in ids if str(i).isdecimal()]
    if not ids:
        return set()
    made_for = SiteAccessGroup.objects.filter(group_id__in=ids).values_list("tenant_id", flat=True)
    return _granted(groups__in=ids) | {str(t) for t in made_for}


def _works_in(facts, pk) -> set[str]:
    """The tenants an account works in: a grant without tenants adds none, it
    counts in those the account is in."""
    if facts.get("is_superuser") or facts.get("role") == "admin":
        return {EVERYWHERE}
    reached = _group_tenants(_ids(facts["groups"])) | _granted(users=pk)
    return _ids(facts["tenants"]) | (reached - {EVERYWHERE})


def _about_tenants(label, pk, old, new, changes) -> set[str]:
    both = [f for f in (old, new) if f]
    if label == USER:
        works = set().union(*(_works_in(f, pk) for f in both))
        if not changes or set(changes) - {"groups", "tenants"}:
            return works
        out = set()
        for side in ("old", "new"):
            out |= _ids((changes.get("tenants") or {}).get(side))
            for g in _ids((changes.get("groups") or {}).get(side)):
                reaches = _group_tenants([g])
                out |= reaches - {EVERYWHERE} | (works if EVERYWHERE in reaches else set())
        return out
    if label == GROUP:
        return _group_tenants([pk])
    if label == PERMISSION:
        return set().union(*(_ids(f["tenants"]) or {EVERYWHERE} for f in both))
    return set().union(*(_ids(f["tenants"]) for f in both))


def _about(label, old, new, changes) -> list[str]:
    """``["auth.group:3", ...]``: the other objects whose page shows this."""
    out = set()
    if label == USER:
        moved = changes.get("groups") if changes else None
        sides = [moved.get("old"), moved.get("new")] if moved else (
            [f["groups"] for f in (old, new) if f] if not (old and new) else [])
        for side in sides:
            out |= {f"{GROUP}:{i}" for i in _ids(side)}
    else:
        for f in (old, new):
            for name, kind in (("groups", GROUP), ("default_group", GROUP), ("users", USER),
                               ("for", USER), ("members", USER)):
                out |= {f"{kind}:{i}" for i in _ids((f or {}).get(name))}
    return sorted(out)


# ─── Writing ─────────────────────────────────────────────────────────────────

#: What this request (or :func:`together` block) already logged:
#: ``{(label, pk): {"old": facts or None, "entry": id, "notes": {...}}}``.
_book: contextvars.ContextVar[dict | None] = contextvars.ContextVar("access_book", default=None)
_loose: contextvars.ContextVar[dict | None] = contextvars.ContextVar("access_loose", default=None)


def new_book() -> None:
    _book.set({})


def close_book() -> None:
    _book.set(None)


@contextlib.contextmanager
def together():
    """Outside a request: what is written here about one object is one entry."""
    token = _book.set({})
    try:
        yield
    finally:
        _book.reset(token)


def _page() -> dict:
    book = _book.get()
    if book is None:
        book = _loose.get()
        if book is None:
            book = {}
            _loose.set(book)
    return book


def _row(label, pk):
    return apps.get_model(label)._default_manager.filter(pk=pk).first()


def begin(label, pk) -> None:
    """Remember what the object is, before the first change to it."""
    if is_suspended() or pk is None:
        return
    book = _page()
    # Outside a request every change stands alone, and a failed one leaves
    # nothing behind to compare the next with.
    if _book.get() is None or (label, str(pk)) not in book:
        row = _row(label, pk)
        book[label, str(pk)] = {
            "old": _FACTS[label](row) if row is not None else None, "entry": None, "notes": {}}


def note(label, obj, name: str, said: str) -> None:
    """Log something that is no field: a password was set, a link was sent."""
    if is_suspended():
        return
    begin(label, obj.pk)
    _page()[label, str(obj.pk)]["notes"][name] = {"old": None, "new": said}
    finish(label, obj.pk)


def finish(label, pk, *, gone: dict | None = None) -> None:
    """Write what became of the object, or widen this request's entry on it."""
    if is_suspended():
        return
    book, key = _page(), (label, str(pk))
    page = book.get(key)
    if page is None:
        return
    row = None if gone is not None else _row(label, pk)
    old, new = page["old"], _FACTS[label](row) if row is not None else None
    if gone is not None:
        action, changes, pre, post = ChangeAction.DELETE, {}, gone, None
    elif old is None:
        action, changes, pre, post = ChangeAction.CREATE, dict(page["notes"]), None, new
    else:
        action, changes = ChangeAction.UPDATE, {**_changes(old, new or {}), **page["notes"]}
        pre, post = old, new
    if new is None and gone is None:
        return
    fields = {
        "action": action, "changes": changes, "pre_change": pre, "post_change": post,
        "object_repr": _name(label, post or pre),
        "about_tenants": sorted(_about_tenants(label, pk, pre, post, changes)),
        "about": _about(label, pre, post, changes),
    }
    mine = ChangeLogEntry.objects.filter(pk=page["entry"], access=True)
    if gone is not None:
        # A deletion is an entry of its own: what this request did before it stays.
        _create(label, pk, fields)
        book.pop(key, None)
    elif action == ChangeAction.UPDATE and not changes:
        mine.delete()  # it is back to what it was
        page["entry"] = None
    elif page["entry"] is None or not mine.update(**fields):
        page["entry"] = _create(label, pk, fields).pk
    if _book.get() is None:
        book.pop(key, None)


def _name(label, facts) -> str:
    if label == TOKEN:
        return f"{facts['name']} ({facts['prefix']}…)"[:255]
    if label == USER:
        return facts["username"]
    if label == LDAP_MAPPING:
        return (facts["name"] or facts["directory_group"])[:255]
    if label == SSO_MAPPING:
        return facts["provider_group"][:255]
    return facts["name"][:255]


def _create(label, pk, fields) -> ChangeLogEntry:
    from .signals import _actor

    actor, actor_name = _actor(current_user())
    return ChangeLogEntry.objects.create(
        tenant=None, access=True, user=actor, user_name=actor_name, object_type=label,
        object_label=TYPES[label], object_id=str(pk), request_id=current_request_id(),
        via=current_via() or "system", cause=current_cause(), **fields)


def settings_scope(instance, changes) -> dict:
    """The columns of an ordinary entry that is about access too: a separation
    setting, a directory setting, an approval rule."""
    label = instance._meta.label_lower
    if label not in _ALWAYS and not (label in _SETTINGS_ROWS and any(
            f in SETTINGS or "ldap" in f for f in changes)):
        return {}
    tenant = getattr(instance, "tenant_id", None)
    return {"access": True, "about_tenants": [str(tenant)] if tenant else [], "about": []}


# ─── Signals ─────────────────────────────────────────────────────────────────

#: Columns that move by themselves: a write of nothing else is not looked at.
_QUIET = {
    USER: {"last_login"},
    TOKEN: {"last_used_at", "updated_at"},
    "auth_api.userprofile": {
        "prefs", "current_tenant", "home_site", "avatar", "avatar_color",
        "totp_last_used_step", "updated_at",
    },
}


def _quiet(sender, update_fields) -> bool:
    return bool(update_fields) and set(update_fields) <= _QUIET.get(
        sender._meta.label_lower, set())


def _subject(instance) -> tuple[str, object] | None:
    """The logged object a row belongs to: a profile is part of its user."""
    label = instance._meta.label_lower
    if label == "auth_api.userprofile":
        return USER, instance.user_id
    if label == "auth_api.groupprofile":
        return GROUP, instance.group_id
    if label == TOKEN and instance.kind != "user":
        return None  # a script run's own, made and gone with it
    return label, instance.pk


def _before(sender, instance, raw=False, update_fields=None, **_kw):
    if raw or _quiet(sender, update_fields):
        return
    subject = _subject(instance)
    if subject is None or subject[1] is None:
        return
    begin(*subject)
    if sender._meta.label_lower == USER and instance.pk is not None:
        _password(sender, instance, update_fields)
    elif sender._meta.label_lower == PROVIDER:
        page = _page().get((PROVIDER, str(instance.pk)))
        was = sender._default_manager.filter(pk=instance.pk).first()
        if page is not None and was is not None and was.client_secret and (
                instance.client_secret not in ("", was.client_secret)):
            page["notes"]["client_secret"] = {"old": "•••", "new": "changed"}


def _password(sender, user, update_fields) -> None:
    if update_fields is not None and "password" not in update_fields:
        return
    if update_fields is not None and set(update_fields) == {"password"} and (
            getattr(user, "_password", None) is None and user.has_usable_password()):
        return  # Django renewing the hash of the same password at a sign-in
    was = sender._default_manager.filter(pk=user.pk).values_list("password", flat=True).first()
    if was is not None and was != user.password:
        page = _page().get((USER, str(user.pk)))
        if page is not None:
            page["notes"]["password"] = {
                "old": "", "new": "changed" if user.has_usable_password() else "removed"}


def _after(sender, instance, created=False, raw=False, update_fields=None, **_kw):
    if raw or _quiet(sender, update_fields):
        return
    subject = _subject(instance)
    if subject is None:
        return
    if created and subject[0] == sender._meta.label_lower and not is_suspended():
        _page().setdefault((subject[0], str(subject[1])),
                           {"old": None, "entry": None, "notes": {}})
    finish(*subject)


def _going(sender, instance, **_kw):
    label = sender._meta.label_lower
    if label not in TYPES or is_suspended() or _subject(instance) is None:
        return
    # From the database: the instance may carry edits that were never saved.
    row = _row(label, instance.pk)
    if row is not None:
        instance._access_gone = {**_FACTS[label](row), **_gone(label, row)}


def _went(sender, instance, **_kw):
    facts = getattr(instance, "_access_gone", None)
    if facts is None or is_suspended():
        return
    label = sender._meta.label_lower
    _page().setdefault((label, str(instance.pk)), {"old": facts, "entry": None, "notes": {}})
    finish(label, instance.pk, gone=facts)


def _members(action, instance, reverse, model, pk_set, owner, back):
    """The logged objects a many-to-many write touches. ``owner`` is the model
    whose entry it goes on, ``back`` its accessor on the other side."""
    if not reverse:
        return [instance]
    if action.endswith("clear"):
        return list(getattr(instance, back).all())
    return list(owner._default_manager.filter(pk__in=pk_set or ()))


def _relation(owner_label, back, subject=lambda row: row):
    def moved(sender, instance, action, reverse, model, pk_set, **_kw):
        if is_suspended() or (not action.endswith("clear") and not pk_set):
            return
        if action == "post_clear" and reverse:
            rows = getattr(instance, "_access_cleared", [])
        else:
            rows = _members(action, instance, reverse, model, pk_set,
                            apps.get_model(owner_label), back)
        if action == "pre_clear" and reverse:
            instance._access_cleared = rows
        for row in rows:
            found = _subject(row)
            if found is None:
                continue
            (begin if action.startswith("pre_") else finish)(*found)
    return moved


def connect() -> None:
    from auth_api.models import ObjectPermission, UserProfile

    User = get_user_model()
    models = [apps.get_model(label) for label in (
        *TYPES, "auth_api.userprofile", "auth_api.groupprofile")]
    for model in models:
        uid = f"access:{model._meta.label_lower}"
        pre_save.connect(_before, sender=model, dispatch_uid=f"{uid}:pre")
        post_save.connect(_after, sender=model, dispatch_uid=f"{uid}:post")
        pre_delete.connect(_going, sender=model, dispatch_uid=f"{uid}:going")
        post_delete.connect(_went, sender=model, dispatch_uid=f"{uid}:went")
    for through, owner, back in (
        (User.groups.through, USER, "user_set"),
        (UserProfile.tenants.through, "auth_api.userprofile", "users"),
        *((getattr(ObjectPermission, name).through, PERMISSION, "object_permissions")
          for name in ("users", "groups", "tenants", "sites")),
    ):
        m2m_changed.connect(_relation(owner, back), sender=through, weak=False,
                            dispatch_uid=f"access:m2m:{through._meta.label_lower}")


# ─── Bulk writes, which send no signals ──────────────────────────────────────


def covers(model) -> bool:
    return model._meta.label_lower in TYPES


def bulk_update(rows, updates: dict, per_row: dict | None = None) -> None:
    """Entries for a ``queryset.update()``. ``rows`` hold the old values."""
    for r in rows:
        label, extra = r._meta.label_lower, (per_row or {}).get(r.pk) or {}
        now = _row(label, r.pk)
        if now is None or _subject(now) is None:
            continue
        new = _FACTS[label](now)
        was = _row(label, r.pk)
        for name in {**updates, **extra}:
            setattr(was, name, getattr(r, name))
        _page()[label, str(r.pk)] = {"old": {**new, **_scalars(label, was)}, "entry": None,
                                     "notes": {}}
        finish(label, r.pk)


def _scalars(label, row) -> dict:
    return {k: v for k, v in _FACTS[label](row).items() if not _is_refs(v)}


# ─── Reading ─────────────────────────────────────────────────────────────────


class Reader:
    """What one person may read of these entries in one tenant."""

    def __init__(self, user, tenant):
        from auth_api.permissions import can_manage_admin, can_manage_deployment

        self.tenant = tenant
        signed_in = bool(user is not None and getattr(user, "is_authenticated", False)
                         and isinstance(user, get_user_model()))
        self.everything = signed_in and can_manage_deployment(user)
        self.some = self.everything or (
            signed_in and tenant is not None and can_manage_admin(user, tenant))

    def q(self) -> Q:
        """The entries this person reads."""
        if self.everything:
            return Q(access=True)
        if not self.some:
            return Q(pk__in=[])
        return Q(access=True, about_tenants__overlap=[str(self.tenant.pk), EVERYWHERE])

    @cached_property
    def _people(self) -> frozenset:
        from auth_api.people_api import member_q

        return frozenset(str(i) for i in get_user_model().objects.filter(
            member_q(self.tenant)).values_list("pk", flat=True))

    @cached_property
    def _groups(self) -> frozenset:
        from django.contrib.auth.models import Group

        from auth_api.models import ObjectPermission

        here = ObjectPermission.objects.filter(Q(tenants=self.tenant) | Q(tenants__isnull=True))
        return frozenset(str(i) for i in Group.objects.filter(
            Q(pk__in=ObjectPermission.groups.through.objects.filter(
                objectpermission__in=here).values("group_id"))
            | Q(site_access__tenant=self.tenant)
        ).values_list("pk", flat=True))

    def _may_name(self, ref) -> bool:
        if self.everything:
            return True
        here, kind = str(self.tenant.pk), ref.get("k")
        if kind == "tenant":
            return ref["id"] == here
        if kind == "site":
            return ref.get("t") == here
        if kind == "permission":
            return not ref.get("t") or here in ref["t"]
        return ref["id"] in (self._people if kind == "user" else
                             self._groups if kind == "group" else ())

    @cached_property
    def _permissions(self) -> frozenset:
        from auth_api.models import ObjectPermission

        return frozenset(ObjectPermission.objects.filter(
            Q(tenants=self.tenant) | Q(tenants__isnull=True)).values_list("name", flat=True))

    def value(self, value, name=""):
        if name == "permissions" and isinstance(value, list) and not self.everything and (
                any(isinstance(v, str) for v in value)):
            # Older entries kept the names alone, not whose they are. Those
            # that are a permission here today are told.
            value = [{"k": "permission", "n": v, "t": [] if v in self._permissions else ["-"]}
                     for v in value]
        if not _is_refs(value):
            return value
        said = [r["n"] for r in value if self._may_name(r)]
        rest = len(value) - len(said)
        if rest:
            said.append(f"{rest} outside this tenant")
        return said

    def changes(self, changes: dict) -> dict:
        return {name: {side: self.value(v) for side, v in diff.items()}
                if isinstance(diff, dict) else diff for name, diff in (changes or {}).items()}

    def snapshot(self, facts: dict | None) -> dict | None:
        return None if facts is None else {k: self.value(v, k) for k, v in facts.items()}
