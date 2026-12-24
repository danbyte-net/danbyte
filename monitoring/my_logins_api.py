"""One's own logins (``/api/me/logins/``), and what an administrator sees of
them on a person's page.

Everything under ``me`` is for the person in a signed-in browser: an API
token, a script and the assistant are refused, whoever they act for. A login is
only ever looked up among the caller's own (``personal_logins.mine``), so
somebody else's id answers exactly as an id nobody has.
"""
from __future__ import annotations

import uuid

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_variables
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import ChangeAction
from auth_api.prove import require_browser, require_proof

from . import personal_logins as own
from .models import LoginPick as Pick
from .models import PersonalLogin as Login
from .secret_store import secret_store_enabled

#: The sites, roles, types and tags a login is offered first for: the write field,
#: the relation and the permission that lets somebody name one.
DEFAULTS = (("default_site_ids", "default_sites", "site"),
            ("default_role_ids", "default_roles", "devicerole"),
            ("default_device_type_ids", "default_device_types", "devicetype"),
            ("default_tag_ids", "default_tags", "tag"))
#: And the machines it is picked for (``LoginPick``): the write field, the
#: relation there, what an answer calls them, and the permission.
PICKS = (("default_device_ids", "device", "default_devices", "device"),
         ("default_virtual_machine_ids", "virtual_machine", "default_virtual_machines",
          "virtualmachine"))


MAX_PICKS = 1000


def is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _viewable(model, user, tenant, slug):
    from auth_api import rbac

    return rbac.restrict_queryset(model.objects.filter(tenant=tenant), user, tenant, slug, "view")


class LoginIn(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    kind = serializers.ChoiceField(choices=Login.Kind.choices)
    username = serializers.RegexField(
        r"^[^\s\x00-\x1f]+$", max_length=255,
        error_messages={"invalid": "A username has no spaces."})
    port = serializers.IntegerField(min_value=1, max_value=65535, required=False, allow_null=True)
    note = serializers.CharField(max_length=200, required=False, allow_blank=True)
    # Typed or pasted, kept as given. A failed check never quotes them.
    password = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
    private_key = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
    passphrase = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
    default_site_ids = serializers.ListField(child=serializers.UUIDField(), required=False,
                                             max_length=200)
    default_role_ids = serializers.ListField(child=serializers.UUIDField(), required=False,
                                             max_length=200)
    default_device_type_ids = serializers.ListField(child=serializers.UUIDField(), required=False,
                                                    max_length=200)
    default_tag_ids = serializers.ListField(child=serializers.IntegerField(), required=False,
                                            max_length=200)
    default_device_ids = serializers.ListField(child=serializers.UUIDField(), required=False,
                                               max_length=MAX_PICKS)
    default_virtual_machine_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, max_length=MAX_PICKS)

    def validate(self, attrs):
        user, tenant = self.context["user"], self.context["tenant"]
        models = [(f, Login._meta.get_field(rel).related_model, slug) for f, rel, slug in DEFAULTS]
        models += [(f, Pick._meta.get_field(rel).related_model, slug)
                   for f, rel, _out_as, slug in PICKS]
        for field, model, slug in models:
            if field not in attrs:
                continue
            asked = set(attrs[field])
            rows = list(_viewable(model, user, tenant, slug).filter(pk__in=asked))
            if len(rows) != len(asked):
                raise ValidationError({field: "Not found in this tenant."})
            attrs[field] = rows
        return attrs


def _name(row) -> str:
    """As its picker says it: two makers have a type of the same name."""
    maker = getattr(row, "manufacturer", None)
    return f"{maker.name} {row.name}" if maker else row.name


def _out(login, user, tenant, settings) -> dict:
    out = {
        "id": str(login.pk), "name": login.name, "kind": login.kind,
        "kind_label": login.get_kind_display(), "username": login.username, "port": login.port,
        "note": login.note, "secret_set_at": login.secret_set_at,
        "last_used_at": login.last_used_at, "expires_at": own.expires_at(login, settings),
        "problem": own.problem(login, settings),
    }
    for _field, relation, slug in DEFAULTS:
        rows = getattr(login, relation)
        out[relation] = [
            {"id": str(o.pk), "name": _name(o), "color": getattr(o, "color", "") or ""}
            for o in _viewable(rows.model, user, tenant, slug).filter(
                pk__in=rows.values("pk")).select_related(
                    *["manufacturer"] * (slug == "devicetype")).order_by("name")]
    for _field, relation, out_as, _slug in PICKS:
        out[out_as] = [{"id": str(o.pk), "name": str(o), "color": ""}
                       for o in _picked(login, relation, user, tenant).order_by("name")]
    return out


def _picked(login, relation, user, tenant):
    """The machines ``login`` is picked for that its owner sees now. One that
    went out of their sight or the tenant is not told of."""
    model = Pick._meta.get_field(relation).related_model
    slug = next(s for _f, rel, _o, s in PICKS if rel == relation)
    ids = Pick.objects.filter(owner=user, login=login).values(f"{relation}_id")
    return _viewable(model, user, tenant, slug).filter(pk__in=ids)


def _pick(user, login, relation, machine_id) -> None:
    """``login`` is offered first on this machine, instead of another."""
    other = next(rel for _f, rel, _o, _s in PICKS if rel != relation)
    Pick.objects.update_or_create(
        owner=user, **{f"{relation}_id": machine_id, f"{other}_id": None},
        defaults={"login": login})


class _Own(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        from api.views import _get_active_tenant

        super().initial(request, *args, **kwargs)
        require_browser(request)
        self.tenant = _get_active_tenant(request)
        if self.tenant is None:
            raise PermissionDenied("Choose a tenant first.")
        self.rules = own.rules()

    def out(self, login):
        return _out(login, self.request.user, self.tenant, self.rules)

    def the_login(self, pk):
        login = own.mine(self.request.user, self.tenant).filter(pk=pk).first()
        if login is None:
            raise NotFound("No such login.")
        return login

    def read(self, partial=False) -> dict:
        given = LoginIn(data=self.request.data, partial=partial,
                        context={"user": self.request.user, "tenant": self.tenant})
        given.is_valid(raise_exception=True)
        return given.validated_data

    def allowed(self, kind) -> None:
        mode = self.rules.personal_logins
        if mode == "off":
            raise PermissionDenied("An administrator turned off personal logins.")
        if mode == "keys" and kind != Login.Kind.SSH_KEY:
            raise ValidationError({"kind": "Only SSH keys are allowed."})

    @staticmethod
    def keep(login, value) -> None:
        try:
            own.store(login, value)
        except own.LoginProblem as exc:
            raise ValidationError({"detail": str(exc)}) from None


@sensitive_variables()
def _value(kind, given):
    field = "password" if kind == Login.Kind.SSH_PASSWORD else "private_key"
    try:
        return own.checked_value(kind, **{
            k: given.get(k) or "" for k in ("password", "private_key", "passphrase")})
    except own.LoginProblem as exc:
        raise ValidationError({field: str(exc)}) from None


def _set_defaults(login, given) -> None:
    for field, relation, _slug in DEFAULTS:
        if field in given:
            getattr(login, relation).set(given[field])


def _set_picks(login, given, user, tenant) -> None:
    """The machines from the form. Those the person can't see now were not in
    it, and stay as they are."""
    for field, relation, _out_as, _slug in PICKS:
        if field not in given:
            continue
        ids = {o.pk for o in given[field]}
        seen = _picked(login, relation, user, tenant).exclude(pk__in=ids)
        Pick.objects.filter(owner=user, login=login, **{
            f"{relation}__in": list(seen.values_list("pk", flat=True))}).delete()
        for pk in ids:
            _pick(user, login, relation, pk)


class MyLogins(_Own):
    @extend_schema(tags=["me"], request=None, responses=OpenApiTypes.OBJECT,
                   summary="Your own logins in this tenant, and what is allowed here")
    def get(self, request):
        return Response({
            "mode": self.rules.personal_logins,
            "max_age_days": self.rules.personal_login_max_age_days,
            "show_own": self.rules.personal_login_show_own,
            "store_ready": secret_store_enabled(),
            "terminal_on": self.rules.terminal_on,
            "logins": [self.out(row) for row in own.mine(request.user, self.tenant)],
        })

    @extend_schema(tags=["me"], request=LoginIn, responses={201: OpenApiTypes.OBJECT},
                   summary="Save a login of your own")
    @method_decorator(sensitive_variables())
    def post(self, request):
        given = self.read()
        self.allowed(given["kind"])
        if own.mine(request.user, self.tenant).count() >= own.MAX_PER_PERSON:
            raise ValidationError({"detail": "You can't save more logins."})
        value = _value(given["kind"], given)
        try:
            with transaction.atomic():
                login = Login.objects.create(
                    owner=request.user, tenant=self.tenant, name=given["name"],
                    kind=given["kind"], username=given["username"], port=given.get("port"),
                    note=given.get("note") or "")
                _set_defaults(login, given)
                _set_picks(login, given, request.user, self.tenant)
                self.keep(login, value)
                own.record(login, {"personal_login": {"old": None, "new": own.describe(login)}})
        except IntegrityError:
            raise ValidationError({"name": "You already have a login with this name."}) from None
        return Response(self.out(login), status=status.HTTP_201_CREATED)


class MyLogin(_Own):
    @extend_schema(tags=["me"], request=LoginIn, responses=OpenApiTypes.OBJECT,
                   summary="Change a login of your own, or replace its password or key")
    @method_decorator(sensitive_variables())
    def patch(self, request, pk):
        self.the_login(pk)
        given = self.read(partial=True)
        with transaction.atomic():
            login = own.locked_row(request.user, self.tenant, pk)
            if login is None:
                raise NotFound("No such login.")
            kind = given.get("kind", login.kind)
            self.allowed(kind)
            replaces = any(given.get(k) for k in ("password", "private_key"))
            if kind != login.kind and not replaces:
                raise ValidationError({"kind": "If you change the kind, enter the password or key again."})
            if not replaces and self._moves(login, given):
                # A kept password would go somewhere else.
                require_proof(request, f"have {login.name} sent somewhere else")
            value = _value(kind, given) if replaces else None
            before = own.describe(login)
            said = [label for field, label in (("username", "Username"), ("port", "Port"))
                    if field in given and given[field] != getattr(login, field)]
            if any(f in given for f, _rel, _slug in DEFAULTS):
                said.append("Use first on")
            for field in ("name", "username", "port", "note"):
                if field in given:
                    setattr(login, field, given[field])
            login.kind = kind
            try:
                with transaction.atomic():
                    login.save()
            except IntegrityError:
                raise ValidationError(
                    {"name": "You already have a login with this name."}) from None
            _set_defaults(login, given)
            _set_picks(login, given, request.user, self.tenant)
            if value is not None:
                self.keep(login, value)
                own.record(login, {"personal_login": login.name, "login_secret": "Replaced"})
            if own.describe(login) != before:
                own.record(login, {"personal_login": {"old": before, "new": own.describe(login)}})
            if said:
                own.record(login, {"personal_login": login.name, "changed": said})
        return Response(self.out(login))

    @staticmethod
    def _moves(login, given) -> bool:
        """Whether it decides anew where the kept password goes."""
        for field in ("username", "port"):
            if field in given and given[field] != getattr(login, field):
                return True
        return any(
            field in given and {o.pk for o in given[field]} != set(
                getattr(login, relation).values_list("pk", flat=True))
            for field, relation, _slug in DEFAULTS)

    @extend_schema(tags=["me"], request=None, responses={204: None},
                   summary="Remove a login of your own")
    def delete(self, request, pk):
        login = self.the_login(pk)
        with transaction.atomic():
            own.record(login, {"personal_login": {"old": own.describe(login), "new": None}})
            login.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ShowMyLogin(_Own):
    @extend_schema(tags=["me"], request=None, responses=OpenApiTypes.OBJECT,
                   summary="Your own saved password or key, where the install allows it")
    @method_decorator(sensitive_variables())
    def post(self, request, pk):
        if not self.rules.personal_login_show_own:
            raise PermissionDenied("Saved passwords can't be shown. Enter a new one instead.")
        login = self.the_login(pk)
        require_proof(request, f"see {login.name}")
        try:
            value = own.read(login, request.user)
        except own.LoginProblem as exc:
            raise ValidationError({"detail": str(exc)}) from None
        own.record(login, {"revealed": "secret", "personal_login": login.name},
                   action=ChangeAction.REVEAL)
        return Response({"secret": value})


class TerminalLogins(_Own):
    @extend_schema(tags=["monitoring"], request=None, responses=OpenApiTypes.OBJECT,
                   summary="The logins you can open an SSH terminal with on one machine")
    def get(self, request):
        """``?device=<id>`` or ``?virtual_machine=<id>``: your own logins, the
        machine's, and the shared ones you may use there. Needs ``connect`` on
        the machine. Names and user names, never a secret."""
        from . import terminal_login
        from .ssh_terminal_consumer import may_connect

        if not settings.TERMINAL_ALLOWED:
            raise PermissionDenied(terminal_login.FORBIDDEN)
        params = request.query_params
        kind, host_id = ("device", params["device"]) if params.get("device") else (
            "virtualmachine", params.get("virtual_machine", ""))
        host, why = may_connect(request.user, self.tenant.pk, kind, host_id)
        if why:
            raise NotFound(why)
        return Response({
            **terminal_login.offer(request.user, self.tenant, kind, host),
            "may_save": self.rules.personal_logins != "off" and secret_store_enabled(),
            "keys_only": self.rules.personal_logins == "keys"})


class LoginsHere(_Own):
    """``?device=<id>`` or ``?virtual_machine=<id>``, a machine the caller may
    view. For the *Logins* tab: what Connect offers them there, their own
    included, and which one of their own is picked for it."""

    def machine(self):
        from auth_api import rbac

        from .ssh_terminal_consumer import _HOSTS

        params = self.request.query_params
        kind, relation, pk = ("device", "device", params["device"]) if params.get("device") else (
            "virtualmachine", "virtual_machine", params.get("virtual_machine", ""))
        spec = _HOSTS[kind]
        host = spec["model"]().objects.filter(
            pk=pk, tenant=self.tenant).first() if is_uuid(pk) else None
        if host is None or not rbac.can_act_on(self.request.user, self.tenant, kind, "view", host):
            raise NotFound("Host not found.")
        return kind, relation, host, bool(spec["address"](host))

    def answer(self, kind, host, reachable):
        from auth_api import rbac

        from . import terminal_login
        from .ssh_terminal_consumer import may_connect

        user, on = self.request.user, self.rules.terminal_on and reachable
        own_on = on and self.rules.personal_logins != "off"
        connects = on and not may_connect(user, self.tenant.pk, kind, str(host.pk))[1]
        got = {"logins": [], "best": "", "why": ""}
        if on:
            got = terminal_login.offer(user, self.tenant, kind, host, own_only=not connects)
        used = dict(own.mine(user, self.tenant).values_list("pk", "last_used_at"))
        logins = []
        for one in got["logins"]:
            if one["source"] == "personal":
                if not own_on:
                    continue
                one["last_used_at"] = used.get(uuid.UUID(one["choice"].partition(":")[2]))
            logins.append(one)
        return Response({
            "own": own_on, "may_connect": connects,
            "may_save": own_on and secret_store_enabled(),
            "keys_only": self.rules.personal_logins == "keys",
            "logins": logins, "best": got["best"], "why": got["why"],
            # Whether they may give it a shared login, as far as this host goes.
            "may_give": rbac.can_act_on(user, self.tenant, kind, "change", host)})

    @extend_schema(tags=["me"], request=None, responses=OpenApiTypes.OBJECT,
                   summary="The logins Connect offers you on one machine, and which one is yours")
    def get(self, request):
        kind, _relation, host, reachable = self.machine()
        return self.answer(kind, host, reachable)

    @extend_schema(tags=["me"], request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT,
                   summary="Have a login of your own offered first on one machine")
    def put(self, request):
        """``{login: <id>}``. Sends nothing and grants nothing: the first use on
        the machine still asks (``terminal_login``)."""
        kind, relation, host, reachable = self.machine()
        if self.rules.personal_logins == "off":
            raise PermissionDenied("An administrator turned off personal logins.")
        asked = request.data.get("login") if isinstance(request.data, dict) else None
        login = self.the_login(asked) if is_uuid(str(asked)) else None
        if login is None:
            raise NotFound("No such login.")
        _pick(request.user, login, relation, host.pk)
        return self.answer(kind, host, reachable)

    @extend_schema(tags=["me"], request=None, responses=OpenApiTypes.OBJECT,
                   summary="No longer have a login of your own picked for one machine")
    def delete(self, request):
        kind, relation, host, reachable = self.machine()
        Pick.objects.filter(owner=request.user, **{relation: host}).delete()
        return self.answer(kind, host, reachable)


# ─── for administrators ──────────────────────────────────────────────────────


class WouldLock(APIView):
    """Before a directory or identity provider is saved: whose logins that
    would lock (``personal_logins.connect``). A number, no names."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["auth"], request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT,
                   summary="How many people's own logins a change of where they sign in locks")
    def post(self, request):
        """``{source, id?, values}``: ``source`` is ``deployment`` or ``tenant``
        for a directory's settings, ``provider`` for an identity provider with
        its ``id``. ``values`` are the ones about to be saved. Saves nothing."""
        from api.views import _get_active_tenant
        from auth_api.models import IdentityProvider
        from auth_api.permissions import can_manage_admin, can_manage_deployment
        from core.models import DeploymentSettings, TenantSettings

        data = request.data if isinstance(request.data, dict) else {}
        source, values = data.get("source"), data.get("values")
        if source not in ("deployment", "tenant", "provider") or not isinstance(values, dict):
            raise ValidationError({"source": "Say what would be saved."})
        if source == "tenant":
            tenant = _get_active_tenant(request)
            if tenant is None or not can_manage_admin(request.user, tenant):
                raise PermissionDenied("Only administrators can see this.")
            row = TenantSettings.for_tenant(tenant)
        elif not can_manage_deployment(request.user):
            raise PermissionDenied("Only administrators can see this.")
        elif source == "deployment":
            row = DeploymentSettings.load()
        else:
            pk = str(data.get("id") or "")
            row = IdentityProvider.objects.filter(pk=pk).first() if is_uuid(pk) else None
            if row is None:
                raise NotFound()
        return Response({"people": own.people_locked_by(source, row, values)})


class _Person(APIView):
    permission_classes = [IsAuthenticated]

    def person(self, request, who):
        from auth_api.people_pages import person_or_404
        from auth_api.permissions import can_manage_admin

        tenant, person = person_or_404(request, who)
        if not can_manage_admin(request.user, tenant):
            raise PermissionDenied("Only administrators can see this.")
        return tenant, person


class PersonLogins(_Person):
    """That somebody has logins of their own: name, kind and last use."""

    @extend_schema(tags=["people"], request=None, responses=OpenApiTypes.OBJECT,
                   summary="A person's own logins, for an administrator: never what is in them")
    def get(self, request, who):
        tenant, person = self.person(request, who)
        rows = Login.objects.filter(owner=person, tenant=tenant)
        return Response({"logins": [{
            "id": str(r.pk), "name": r.name, "kind_label": r.get_kind_display(),
            "saved_at": r.secret_set_at, "last_used_at": r.last_used_at,
            "locked": r.locked_at is not None} for r in rows]})


class PersonLogin(_Person):
    @extend_schema(tags=["people"], request=None, responses={204: None},
                   summary="Remove a person's own login")
    def delete(self, request, who, pk):
        tenant, person = self.person(request, who)
        login = Login.objects.filter(owner=person, tenant=tenant, pk=pk).first()
        if login is None:
            raise NotFound("No such login.")
        with transaction.atomic():
            own.record(login, {"personal_login": {"old": own.describe(login), "new": None}})
            login.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
