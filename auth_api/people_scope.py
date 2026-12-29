"""Whose names a person sees.

``people_visibility`` (Settings → Sites & people) decides. ``tenant``, the
default: everyone in the tenant sees every colleague. ``site``: a person kept
to some sites sees the names of

* themselves,
* everyone who works at one of those sites - a grant that reaches it, held
  directly or through a group,
* everyone with access to the whole tenant,
* and the people they work with: on a task, a change set or a delivery both
  are on, and the contacts of their sites.

Anyone with access to the whole tenant sees everyone, and so does anyone with
**View** on Users: the right that shows a person all names.

Every place that gives out a person asks here. The one who asks is whoever
the request (or the job, or the mail) is for; :func:`current` finds them, so a
serializer needs no request of its own. Everyone they may not see reads as
``Another user``: no id, no username, no picture.

:data:`EVERYONE` is what code that answers to nobody gets: a worker, a
migration, the change log being written.
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar

from django.contrib.auth import get_user_model
from django.core.exceptions import FieldDoesNotExist
from django.db.models import Case, CharField, F, Q, Value, When
from rest_framework import serializers

ANOTHER = "Another user"
HIDDEN_AVATAR = {"color": None, "url": None, "hidden": True}

#: Who writes notes and entries without being an account.
MACHINES = frozenset({
    "danbyte", "system", "snmp sensors", "redfish collector", "prtg", "zabbix", "oxidized",
    "compliance", "monitoring", "servicenow", "discovery",
})

_WORD = re.compile(r"[\w.@+#-]+")


def full_name(user) -> str:
    return (user.get_full_name() or "").strip() or user.get_username()


class People:
    """The people one viewer sees in one tenant, worked out on first use."""

    def __init__(self, viewer, tenant, everyone: bool | None = None):
        self.viewer = viewer
        self.tenant = tenant
        self._everyone = everyone
        self._ids: frozenset | None = None
        self._names: frozenset | None = None
        self._others: frozenset | None = None
        self._person_fields: dict | None = None
        self._hidden_contacts: frozenset | None = None

    # ── who ────────────────────────────────────────────────────────────
    @property
    def everyone(self) -> bool:
        if self._everyone is None:
            self._everyone = self._sees_everyone()
        return self._everyone

    def _sees_everyone(self) -> bool:
        from core.effective_settings import people_visibility

        from . import rbac
        from .permissions import can_manage_admin

        user = self.viewer
        if user is None or getattr(user, "is_superuser", False):
            return True
        if self.tenant is None or people_visibility(self.tenant) != "site":
            return True
        if not isinstance(user, get_user_model()):
            return True  # an Outpost: no colleague's name is its business, nor sent
        if can_manage_admin(user, self.tenant) or rbac.has_action(
                user, self.tenant, "user", "view"):
            return True
        return sites_of_people(self.tenant).get(user.pk, frozenset()) is None

    @property
    def ids(self) -> frozenset:
        """The ids of the people seen. Only asked when not ``everyone``."""
        if self._ids is None:
            sites = sites_of_people(self.tenant)
            mine = sites.get(self.viewer.pk) or frozenset()
            ids = {pk for pk, at in sites.items() if at is None or at & mine}
            ids |= _workmates(self.viewer, self.tenant, mine)
            ids.add(self.viewer.pk)
            ids.discard(None)
            self._ids = frozenset(ids)
        return self._ids

    def sees(self, user_id) -> bool:
        if user_id is None or self.everyone:
            return True
        try:
            return int(user_id) in self.ids
        except (TypeError, ValueError):
            return False

    def hides(self, obj) -> bool:
        """Whether ``obj`` is a person the viewer may not see: an account, or
        the contact linked to one."""
        label = obj._meta.label_lower
        if label == "auth.user":
            return not self.sees(obj.pk)
        return label == "api.contact" and not self.sees(
            obj.user_id if obj.user_id is not None else obj.account_was)

    def contacts(self, prefix: str = "") -> Q:
        """The contacts the viewer may read: plain ones, and those that are,
        or were until the account went, somebody they see."""
        if self.everyone:
            return Q()
        user, was = f"{prefix}user", f"{prefix}account_was"
        return Q(**{f"{user}__in": self.ids}) | Q(**{f"{user}__isnull": True}) & (
            Q(**{f"{was}__isnull": True}) | Q(**{f"{was}__in": self.ids}))

    # ── custom fields that name a person ───────────────────────────────
    @property
    def person_fields(self) -> dict:
        """``{key: "user" | "contact"}`` of the tenant's custom fields that
        point at a person."""
        if self._person_fields is None:
            self._person_fields = person_fields(self.tenant)
        return self._person_fields

    def _is_hidden_value(self, kind: str, value) -> bool:
        if isinstance(value, dict):
            value = value.get("id")
        if value in (None, "", ANOTHER):
            return False
        if kind == "user":
            return not self.sees(value)
        if self._hidden_contacts is None:
            from api.models import Contact

            self._hidden_contacts = frozenset(
                str(pk) for pk in Contact.objects.filter(tenant=self.tenant)
                .exclude(self.contacts()).values_list("pk", flat=True))
        return str(value) in self._hidden_contacts

    def custom_value(self, key: str, value):
        """One custom field's value: "Another user" in place of the id of
        somebody hidden."""
        if self.everyone or value in (None, "", []):
            return value
        kind = self.person_fields.get(key)
        if kind is None:
            return value
        if isinstance(value, list):
            return [ANOTHER if self._is_hidden_value(kind, v) else v for v in value]
        return ANOTHER if self._is_hidden_value(kind, value) else value

    def custom_fields(self, values):
        if self.everyone or not isinstance(values, dict) or not values:
            return values
        return {k: self.custom_value(k, v) for k, v in values.items()}

    # ── how they read ──────────────────────────────────────────────────
    def username(self, user) -> str | None:
        if user is None:
            return None
        return user.get_username() if self.sees(user.pk) else ANOTHER

    def name(self, user) -> str | None:
        if user is None:
            return None
        return full_name(user) if self.sees(user.pk) else ANOTHER

    def id(self, user_id):
        return user_id if self.sees(user_id) else None

    def avatar(self, user) -> dict | None:
        from .avatars import avatar_for

        if user is None:
            return None
        return avatar_for(user) if self.sees(user.pk) else dict(HIDDEN_AVATAR)

    def person(self, user, *, avatar: bool = False) -> dict | None:
        """``{"id", "username", "display_name"}``, with ``hidden`` set and no
        id for somebody the viewer may not see."""
        if user is None:
            return None
        if self.sees(user.pk):
            out = {"id": user.pk, "username": user.get_username(),
                   "display_name": full_name(user)}
        else:
            out = {"id": None, "username": ANOTHER, "display_name": ANOTHER, "hidden": True}
        if avatar:
            out["avatar"] = self.avatar(user)
        return out

    def stored(self, name: str | None, user_id=None) -> str:
        """A name kept as text beside a row (``ChangeLogEntry.user_name``).
        With the account it belongs to, that decides; without one - a deleted
        account - only a name seen elsewhere, or a machine's, is shown."""
        name = name or ""
        if not name or self.everyone:
            return name
        if user_id is not None:
            return name if self.sees(user_id) else ANOTHER
        low = name.lower()
        if low in self.names or low in MACHINES or low.startswith("outpost"):
            return name
        return ANOTHER

    # ── text a machine put a name in ───────────────────────────────────
    @property
    def names(self) -> frozenset:
        """Lower-cased usernames and full names of the people seen."""
        if self._names is None:
            self._names = _names(Q(pk__in=self.ids))
        return self._names

    @property
    def others(self) -> frozenset:
        if self._others is None:
            self._others = _names(~Q(pk__in=self.ids)) - self.names
        return self._others

    def named_like(self, term: str) -> str | None:
        """A regular expression for the hidden names ``term`` is part of, as
        whole words: what a search by ``term`` must not find. None: none."""
        if self.everyone or not (term or "").strip():
            return None
        low = term.strip().lower()
        names = [re.escape(n) for n in sorted(self.others) if low in n]
        return rf"(^|[^\w.@+-])({'|'.join(names)})($|[^\w@+-])" if names else None

    def scrub(self, text):
        """``text`` Danbyte wrote ("Merged Core refresh by anna") without the
        names the viewer may not see, usernames and full names both."""
        if not text or not isinstance(text, str) or self.everyone:
            return text
        words = list(_WORD.finditer(text))
        out, at, i = [], 0, 0
        while i < len(words):
            hit = 0
            for n in (3, 2, 1):  # "Anna Maria Holm" before "Anna"
                part = words[i:i + n]
                if len(part) < n:
                    continue
                said = text[part[0].start():part[-1].end()].rstrip(".-").lstrip("@")
                if said.lower() in self.others:
                    start = part[0].start() + (text[part[0].start()] == "@")
                    out += [text[at:start], ANOTHER if start == 0 else ANOTHER.lower()]
                    at, hit = start + len(said), n
                    break
            i += hit or 1
        return "".join([*out, text[at:]])

    def scrub_html(self, html):
        """:meth:`scrub` for the text of a mail, its markup untouched. Read
        unescaped: "O&#x27;Brien" is a name too."""
        from html import escape, unescape

        if not html or self.everyone:
            return html

        def cut(part):
            said = unescape(part)
            shown = self.scrub(said)
            return part if shown == said else escape(shown)

        return "".join(part if part.startswith("<") else cut(part)
                       for part in re.split(r"(<[^>]*>)", html))

    def data(self, value):
        """JSON Danbyte wrote, with the names under ``by`` and the
        :data:`NAME_COLUMN` keys as the viewer may read them."""
        if self.everyone:
            return value
        if isinstance(value, list):
            return [self.data(v) for v in value]
        if isinstance(value, dict):
            return {k: self.stored(v) if isinstance(v, str) and (k == "by" or NAME_COLUMN.match(k))
                    else self.data(v) for k, v in value.items()}
        return value

    def planned(self, model, values):
        """The fields of a planned change: a hidden person's id is null."""
        if self.everyone or not isinstance(values, dict):
            return values
        out = {}
        for key, v in values.items():
            if key == "custom_fields":
                v = self.custom_fields(v)
            elif _related(model, key) == "auth.user":
                v = ([i for i in v if self.sees(i)] if isinstance(v, list) else self.id(v))
            out[key] = v
        return out

    def displayed(self, model, rows):
        """The lines of a planned change (``{field, label, from, to}``, or a
        conflict's ``was``, ``live`` and ``yours``): fields that hold a person
        or a contact read as the viewer may read them."""
        if self.everyone or not isinstance(rows, list):
            return rows
        return [
            {k: v if k in ("field", "label") else self.scrub(v) for k, v in r.items()}
            if isinstance(r, dict) and _related(model, r.get("field"))
            in ("auth.user", "api.contact") else self._custom_line(r)
            for r in rows]

    def _custom_line(self, row):
        field = row.get("field") if isinstance(row, dict) else None
        if not isinstance(field, str) or not field.startswith("custom_fields."):
            return row
        key = field.removeprefix("custom_fields.")
        return {k: v if k in ("field", "label") else self.custom_value(key, v)
                for k, v in row.items()}

    def mentions(self, text):
        """What people write to each other is theirs; only an ``@name`` of
        somebody the viewer may not see is taken out of it."""
        if not text or "@" not in text or self.everyone:
            return text

        def shown(m):
            said = m.group(1).rstrip(".,:;!?")
            if said.lower() not in self.others:
                return m.group(0)
            who = ANOTHER if m.start() == 0 else ANOTHER.lower()
            return who + m.group(1)[len(said):]

        return re.sub(r"@([A-Za-z0-9_.@+-]+)", shown, text)

    # ── queries ────────────────────────────────────────────────────────
    def q(self, field: str) -> Q:
        """Rows whose ``field`` (a user link) is somebody the viewer sees: a
        filter or a search by person asks only among those, so its answer
        tells nothing about the rest."""
        return Q() if self.everyone else Q(**{f"{field}__in": self.ids})

    def asked(self, field: str, value, me=None) -> Q:
        """A list filter by one person: ``value`` is an id, or ``me``. Somebody
        hidden, and anything that is no id, is nobody's."""
        if value == "me" and me is not None:
            return Q(**{field: me.pk})
        value = str(value)
        if not value.isascii() or not value.isdecimal() or len(value) > 9 or not self.sees(value):
            return Q(pk__in=[])
        return Q(**{field: int(value)})

    def sortable(self, link: str, name: str):
        """An ORDER BY term for a person's name that gives nothing away: all
        hidden people sort as one."""
        if self.everyone:
            return F(name)
        return Case(When(**{f"{link}__in": self.ids}, then=F(name)), default=Value(""),
                    output_field=CharField())


def person_fields(tenant) -> dict:
    if tenant is None:
        return {}
    from customization.models import CustomField

    return dict(CustomField.objects.filter(
        tenant=tenant, type="object", related_model__in=("user", "contact"),
    ).values_list("key", "related_model"))


def restore_custom_fields(values, stored, tenant):
    """``values`` as sent, with whoever read as "Another user" back in place
    from ``stored``; without one there, the value is left out."""
    if not isinstance(values, dict) or not any(
            v == ANOTHER or isinstance(v, list) and ANOTHER in v for v in values.values()):
        return values
    fields, stored, out = person_fields(tenant), stored or {}, {}
    for key, v in values.items():
        if key in fields and (v == ANOTHER or isinstance(v, list) and ANOTHER in v):
            if key in stored:
                out[key] = stored[key]
        else:
            out[key] = v
    return out


def as_stored(obj, payload: dict, tenant=None) -> dict:
    """An edit of ``obj`` as a form sent it, with the hidden people the form
    could not show put back: a plan keeps what the person changed, no more."""
    people, out = current(), dict(payload)
    if isinstance(out.get("custom_fields"), dict):
        out["custom_fields"] = restore_custom_fields(
            out["custom_fields"], getattr(obj, "custom_fields", None),
            tenant or people.tenant)
    if people.everyone:
        return out
    for key, v in payload.items():
        if v is None and _related(type(obj), key) in ("auth.user", "api.contact"):
            held = getattr(obj, key.removesuffix("_id"), None)
            if held is not None and people.hides(held):
                del out[key]
    return out


def _related(model, key) -> str | None:
    """``app.model`` of what ``key`` of ``model`` links, or None."""
    if model is None or not isinstance(key, str):
        return None
    for name in (key, key.removesuffix("_id"), key.removesuffix("_ids") + "s"):
        try:
            to = model._meta.get_field(name).related_model
        except FieldDoesNotExist:
            continue
        return to._meta.label_lower if to is not None else None
    return None


#: For code that answers to nobody.
EVERYONE = People(None, None, everyone=True)


def _names(q) -> frozenset:
    out = set()
    for username, first, last in get_user_model().objects.filter(q).values_list(
            "username", "first_name", "last_name"):
        out.add(username.lower())
        full = f"{first} {last}".strip().lower()
        if " " in full:
            out.add(full)
    return frozenset(out)


# ─── where people work ─────────────────────────────────────────────────


def sites_of_people(tenant) -> dict[int, frozenset | None]:
    """``{user id: the site ids their grants keep them to, or None for the
    whole tenant}`` for everyone who may work in ``tenant``. A person whose
    grants name no site-bound type is at no site. A handful of queries for all
    of them, kept for the request."""
    from .rbac import request_memo

    memo = request_memo()
    key = ("people_sites", tenant.pk)
    if memo is not None and key in memo:
        return memo[key]
    out = _sites_of_people(tenant)
    if memo is not None:
        memo[key] = out
    return out


def _sites_of_people(tenant) -> dict:
    from .models import ObjectPermission, UserProfile
    from .object_types import grant_covers
    from .people_api import member_q
    from .site_paths import site_role_types

    User = get_user_model()
    types = site_role_types()
    grants = {
        p.pk: frozenset(s.pk for s in p.sites.all()) or None
        for p in ObjectPermission.objects.filter(enabled=True)
        .filter(Q(tenants=tenant) | Q(tenants__isnull=True))
        .prefetch_related("sites").distinct()
        if p.actions and any(grant_covers(p.object_types, t) for t in types)
    }
    holders = [
        *ObjectPermission.users.through.objects.filter(objectpermission_id__in=grants)
        .values_list("objectpermission_id", "user_id"),
    ]
    groups = list(ObjectPermission.groups.through.objects.filter(
        objectpermission_id__in=grants).values_list("objectpermission_id", "group_id"))
    by_group: dict = {}
    for group_id, user_id in User.groups.through.objects.filter(
            group_id__in={g for _, g in groups}).values_list("group_id", "user_id"):
        by_group.setdefault(group_id, []).append(user_id)
    for perm_id, group_id in groups:
        holders += [(perm_id, u) for u in by_group.get(group_id, ())]

    out: dict = {pk: frozenset() for pk in User.objects.filter(member_q(tenant))
                 .values_list("pk", flat=True)}
    whole = set(User.objects.filter(is_superuser=True).values_list("pk", flat=True))
    whole |= set(UserProfile.objects.filter(role="admin").values_list("user_id", flat=True))
    for perm_id, user_id in holders:
        if user_id not in out:
            continue  # holds an unscoped grant, works in other tenants
        if grants[perm_id] is None:
            whole.add(user_id)
        else:
            out[user_id] |= grants[perm_id]
    out.update(dict.fromkeys(whole & out.keys()))
    return out


def _workmates(user, tenant, sites) -> set:
    """The people ``user`` works with on something both are on, and the
    contacts of their sites."""
    from api.models import Contact, ContactAssignment
    from deliveries.models import Delivery
    from planning.models import ChangeSet, Task

    out: set = set()

    def add(qs, *fields):
        for row in qs.values_list(*fields):
            out.update(row)

    tasks = Task.objects.filter(tenant=tenant).filter(
        Q(created_by=user) | Q(assignees=user)).values("pk")
    add(Task.objects.filter(pk__in=tasks), "created_by_id", "assignees")
    sets = ChangeSet.objects.filter(tenant=tenant).filter(
        Q(created_by=user) | Q(editors=user)).values("pk")
    add(ChangeSet.objects.filter(pk__in=sets), "created_by_id", "editors", "submitted_by_id",
        "approved_by_id", "reviewed_by_id", "merged_by_id", "undone_by_id")
    add(Delivery.objects.filter(tenant=tenant).filter(
        Q(created_by=user) | Q(responsible=user) | Q(tell_users=user)),
        "created_by_id", "responsible_id", "sent_by_id", "closed_by_id")
    if sites:
        add(Contact.objects.filter(
            tenant=tenant, pk__in=ContactAssignment.objects.filter(
                tenant=tenant, object_type="api.site",
                object_id__in=[str(s) for s in sites]).values("contact_id")),
            "user_id", "account_was")
    out.discard(None)
    return out


# ─── who is asking ─────────────────────────────────────────────────────

#: Text columns that keep a person's name beside, or instead of, the account.
NAME_COLUMN = re.compile(
    r"^(user_name|author_name|actor_name|owner_name|locate_by|\w+_by_name)$")

_acting: ContextVar[People | None] = ContextVar("danbyte_people", default=None)


def for_viewer(user, tenant) -> People:
    """The people ``user`` sees in ``tenant``, kept for the request."""
    if user is None or not getattr(user, "is_authenticated", False):
        return EVERYONE
    from .rbac import request_memo

    memo = request_memo()
    key = ("people", user.pk, getattr(tenant, "pk", None))
    if memo is None:
        return People(user, tenant)
    if key not in memo:
        memo[key] = People(user, tenant)
    return memo[key]


def current() -> People:
    """The people whoever is being answered sees."""
    acting = _acting.get()
    if acting is not None:
        return acting
    from audit.context import current_request

    request = current_request()
    if request is None:
        return EVERYONE
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return EVERYONE
    from api.views import _get_active_tenant

    return for_viewer(user, _get_active_tenant(request))


@contextmanager
def answering(user, tenant):
    """Outside a request - a job that writes a file, a socket, a mail - for
    whom what follows is."""
    token = _acting.set(for_viewer(user, tenant))
    try:
        yield _acting.get()
    finally:
        _acting.reset(token)


def seen_members(tenant, viewer):
    """A filter for account querysets: only people ``viewer`` sees."""
    people = for_viewer(viewer, tenant)
    return Q() if people.everyone else Q(pk__in=people.ids)


# ─── serializer fields ─────────────────────────────────────────────────


class PersonName(serializers.Field):
    """A linked account by name: ``PersonName(source="created_by")``. The
    username, or the full name with ``full=True``."""

    def __init__(self, *, full: bool = False, **kwargs):
        self.full = full
        kwargs["read_only"] = True
        super().__init__(**kwargs)

    def to_representation(self, user):
        return current().name(user) if self.full else current().username(user)


class PersonId(serializers.Field):
    """A linked account's id, read only: null for somebody hidden."""

    def __init__(self, **kwargs):
        kwargs["read_only"] = True
        kwargs.setdefault("allow_null", True)
        super().__init__(source=kwargs.pop("source", None), **kwargs)

    def to_representation(self, value):
        return current().id(getattr(value, "pk", value))


class CustomFieldsField(serializers.JSONField):
    """``custom_fields``: somebody hidden in a person field reads "Another
    user", stays when that comes back, and cannot be picked by number."""

    def to_representation(self, value):
        value = super().to_representation(value)
        # One that was saved as a list or a number has no fields to show (#636).
        return current().custom_fields(value if isinstance(value, dict) else {})

    def to_internal_value(self, data):
        data = super().to_internal_value(data)
        if not isinstance(data, dict):
            raise serializers.ValidationError("Must be an object.")
        people = current()
        obj = getattr(self.parent, "instance", None)
        held = getattr(obj, self.source, None) if hasattr(obj, "_meta") else None
        held = held if isinstance(held, dict) else {}
        data = restore_custom_fields(
            data, held, getattr(obj, "tenant", None) or people.tenant)
        if not people.everyone:
            for key, v in data.items():
                if v != held.get(key) and people.custom_value(key, v) != v:
                    raise serializers.ValidationError({key: "No such person."})
        return data


class MasksCustomFields:
    """Serializer mixin: the stored custom-field values go out through
    :class:`CustomFieldsField`."""

    def build_standard_field(self, field_name, model_field):
        cls, kwargs = super().build_standard_field(field_name, model_field)
        if field_name in ("custom_fields", "cf_values"):
            cls = CustomFieldsField
        return cls, kwargs


class PeopleField(serializers.PrimaryKeyRelatedField):
    """Accounts a form links by id. Somebody hidden reads as null (or is left
    out of a list), and cannot be picked: their id is as unknown as one that
    does not exist. With :func:`keep_hidden` a save by somebody who does not
    see them leaves them where they are."""

    def __init__(self, **kwargs):
        kwargs.setdefault("queryset", get_user_model().objects.all())
        super().__init__(**kwargs)

    def get_queryset(self):
        qs = super().get_queryset()
        people = current()
        return qs if people.everyone or qs is None else qs.filter(pk__in=people.ids)

    def to_representation(self, value):
        return current().id(super().to_representation(value))


class _SeenList(serializers.ManyRelatedField):
    def to_representation(self, iterable):
        return [pk for pk in super().to_representation(iterable) if pk is not None]


def people_list(**kwargs):
    """A list of accounts, by id; see :class:`PeopleField`."""
    return _SeenList(child_relation=PeopleField(), **kwargs)


def keep_hidden(instance, validated: dict, *fields: str) -> None:
    """In a form, a hidden person's place looks empty, and saving sends it back
    empty. That says nothing about them: they stay."""
    people = current()
    if instance is None or people.everyone:
        return
    for name in fields:
        if name not in validated:
            continue
        if type(instance)._meta.get_field(name).many_to_many:
            validated[name] = [*validated[name], *(
                u for u in getattr(instance, name).all() if people.hides(u))]
        elif validated[name] is None:
            held = getattr(instance, name)
            if held is not None and people.hides(held):
                del validated[name]


class StoredName(serializers.Field):
    """A name kept as text, ``account`` naming the attribute with the id of the
    account it was: ``StoredName("user_name", account="user_id")``."""

    def __init__(self, text: str, account: str | None = None, **kwargs):
        self.text, self.account = text, account
        kwargs.update(source="*", read_only=True)
        super().__init__(**kwargs)

    def to_representation(self, obj):
        return current().stored(getattr(obj, self.text),
                                getattr(obj, self.account) if self.account else None)


class MachineData(serializers.Field):
    """JSON Danbyte wrote that may name people (:meth:`People.data`)."""

    def __init__(self, **kwargs):
        kwargs["read_only"] = True
        super().__init__(**kwargs)

    def to_representation(self, value):
        return current().data(value)


class MachineText(serializers.Field):
    """Text Danbyte wrote that may name people (:meth:`People.scrub`)."""

    def __init__(self, **kwargs):
        kwargs["read_only"] = True
        super().__init__(**kwargs)

    def to_representation(self, value):
        return current().scrub(value)
