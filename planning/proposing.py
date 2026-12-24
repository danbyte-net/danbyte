"""Propose only: a write by a token, a script or an assistant that may not
write live goes into a change set, or is refused.

This is a security boundary, held in two places that do not depend on each
other:

* :func:`decide` is asked about every write, by :class:`ProposeMiddleware` for
  requests and by :mod:`agents.dispatch` for the assistants' tools, which call
  the views without going through the middleware;
* where an API token is read (:mod:`auth_api.token_auth`), a write by a
  propose-only token is refused unless :func:`decide` has let it through. A view
  nobody thought of here is closed.

A write is let through to its view only when it writes nothing live: the
questions in :data:`ASKS`, the assistants' own endpoint, which asks again for
each tool, and what :data:`ON_ITS_SETS` lists on the change sets the proposer
started. Every other write is collected (:class:`planning.collecting.CollectView`)
into a set of the proposer's own, whatever set the request names, and what a
set does not take is refused.

The set belongs to the account behind the token, so that person cannot be the
one who approves it, and it says who or what proposed it.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connection, transaction
from django.http import JsonResponse
from django.utils import timezone
from rest_framework.authentication import get_authorization_header
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.permissions import SAFE_METHODS

from auth_api.write_modes import DECIDED, PROPOSE

from .models import ChangeSet, ChangeSetState

#: POSTs that only read, by view and action. Spelled out: a new one is closed
#: until somebody has looked at it. None of them talks to another system.
ASKS: frozenset[str] = frozenset({
    "ApplicationFlowRequirementViewSet.preview", "BlueprintViewSet.check",
    "BlueprintViewSet.plan", "ComplianceRuleViewSet.draft",
    "ComplianceRuleViewSet.preview", "DeviceProfileViewSet.preview",
    "LabelTemplateViewSet.preview", "LabelTemplateViewSet.validate_template",
    "ExportTemplateViewSet.validate_template", "ExportTemplateViewSet.lint",
    "PanelLayoutViewSet.preview", "SharedCredentialViewSet.preview",
    "RegionViewSet.parse_boundary", "TagRuleViewSet.draft", "TagRuleViewSet.preview",
    "CabinetViewSet.export_pdf", "RackViewSet.export_pdf", "FloorPlanViewSet.export_pdf",
    "FloorPlanViewSet.export_report", "FloorPlanViewSet.export_report_tables",
    "FloorPlanViewSet.cable_schedule_pdf",
    "DeviceViewSet.report", "PrefixViewSet.report", "IPAddressViewSet.report",
    "inventory_report_view", "topology_report_view", "topology_pdf_view", "topology_view",
    "io_export_view", "device_leds_view", "bulk_status_view", "sla_status_view",
})

#: What a proposer may do with a set it started. Approving, merging and undoing
#: are a person's.
ON_ITS_SETS = frozenset({"partial_update", "review", "submit", "take_out", "close"})

NOT_ITS_OWN = ("only proposes, so it works in the change sets it started itself. "
               "Nothing was saved.")
A_PERSON = "Approving, merging and undoing a change set is done by a person who is signed in."

_LEAVE = re.compile(r"\s*Leave the change set[^.]*\.")


@dataclass(frozen=True)
class Proposer:
    """Who or what proposes. ``key`` names it for good: the sets it started
    are found by it, and no others."""

    kind: str                    # "token", "script" or "assistant"
    name: str                    # as people read it: "Proposed by <name>"
    key: str
    set_name: str = ""           # what a set it starts is called
    told: tuple = field(default=(), compare=False)  # who may not approve either

    @property
    def said(self) -> str:
        return {"token": f"The API token {self.name}", "script": f"The script {self.name}",
                }.get(self.kind, "The assistant")


def _today(name: str, *, at: bool = False) -> str:
    now = timezone.localtime()
    stamp = f"{now.day} {now:%b}" + (f" {now:%H:%M}" if at else "")
    return f"{name[:100]}, {stamp}"


def proposer_of(token) -> Proposer:
    """The proposer behind an API token: the script, for a run's token."""
    if token.kind == "run" and token.run_id:
        from scripting.models import ScriptRun

        run = ScriptRun.objects.select_related("script").filter(pk=token.run_id).first()
        if run is not None:
            return Proposer("script", run.script.name, f"run:{run.pk}",
                            _today(run.script.name, at=True),
                            told=tuple(i for i in [run.started_by_id] if i))
    return Proposer("token", token.name, f"token:{token.pk}", _today(token.name))


def assistant(user, conversation=None) -> Proposer:
    """The assistant in the app, one set per conversation."""
    about = getattr(conversation, "title", "") or "Assistant"
    return Proposer("assistant", "Assistant",
                    f"chat:{getattr(conversation, 'pk', None) or f'user-{user.pk}'}",
                    f"Assistant: {about}" if conversation is not None else _today("Assistant"))


def stamp_of(request) -> dict:
    """The proposer's columns of a set that a token starts by name."""
    from auth_api.models import ApiToken

    token = getattr(request, "auth", None)
    return _columns(proposer_of(token)) if isinstance(token, ApiToken) else {}


def _columns(who: Proposer) -> dict:
    return {"proposer_kind": who.kind, "proposer_name": who.name[:150], "proposer_key": who.key}


def by_a_person(request) -> None:
    """An approval is a person's word: refused for any API token."""
    if getattr(request, "auth", None) is not None:
        raise PermissionDenied(A_PERSON)


# ─── deciding ────────────────────────────────────────────────────────────────


def _refuse(detail, status=409, code="propose_only") -> JsonResponse:
    return JsonResponse({"detail": detail, "code": code}, status=status)


def _name_of(cls, action) -> str:
    name = getattr(cls, "__name__", "")
    return f"{name}.{action}" if action else name


def only_asks(cls, action) -> bool:
    """Whether this POST only reads (:data:`ASKS`)."""
    return _name_of(cls, action) in ASKS


def decide(request, who: Proposer, cls, action, kwargs, *, into=None):
    """What happens to a write by ``who``: None when its view may run, else the
    answer. ``into``: the set a person chose for it, the one they work in."""
    if cls is None:
        return _refuse(f"{who.said} only proposes changes. Nothing was saved.")
    if getattr(cls, "asks_for_each_tool", False) or only_asks(cls, action):
        return None
    from .change_set_api import ChangeSetViewSet

    if issubclass(cls, ChangeSetViewSet):
        return _on_sets(who, action, kwargs)
    return _collect(request, who, cls, action, kwargs, into)


def _on_sets(who, action, kwargs):
    if action == "create":
        return None  # the view signs it with the proposer (stamp_of)
    if action not in ON_ITS_SETS:
        return _refuse(f"{who.said} only proposes changes. {A_PERSON}", 403)
    try:
        own = ChangeSet.objects.filter(pk=kwargs.get("pk"), proposer_key=who.key).exists()
    except (ValueError, TypeError, DjangoValidationError):  # not an id
        own = False
    return None if own else _refuse(f"{who.said} {NOT_ITS_OWN}", 403)


def _collect(request, who, cls, action, kwargs, into):
    from .collecting import HEADER, CollectView

    named = request.META.get(HEADER)
    with transaction.atomic():
        # One at a time, so that two first writes start one set, not two.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [who.key])
        made = None
        if into is not None:
            named = into
        elif named:
            if not _own_open(who).filter(pk__in=_uuids(named)).exists():
                return _refuse(f"{who.said} {NOT_ITS_OWN}", code="change_set_not_open")
        else:
            cs = _own_open(who).order_by("-created_at").first()
            if cs is None:
                cs = made = _start(request, who)
                if isinstance(made, JsonResponse):
                    return made
            named = cs.pk
        response = CollectView.as_view(target=cls, target_action=action)(
            request, named=str(named), **{k: v for k, v in kwargs.items() if k == "pk"})
        ok = response.status_code < 400
        if made is not None and not ok:
            transaction.set_rollback(True)  # a refused write leaves no empty set
        elif made is not None and who.kind != "assistant":
            _tell(made, who)
    return _said(response, who, named) if ok else _why_not(response, who)


def _uuids(named) -> list:
    import uuid

    try:
        return [uuid.UUID(str(named))]
    except ValueError:
        return []


def _own_open(who):
    """The sets ``who`` started that still collect. One that was submitted or
    approved is with a person now, and is left alone."""
    return ChangeSet.objects.filter(
        proposer_key=who.key, state=ChangeSetState.OPEN, undoes=None)


def _account(request):
    """``(user, tenant)`` the request acts as."""
    from rest_framework.request import Request
    from rest_framework.settings import api_settings

    from api.views import _get_active_tenant

    drf = Request(request, authenticators=[
        c() for c in api_settings.DEFAULT_AUTHENTICATION_CLASSES])
    return drf.user, _get_active_tenant(drf)


def _start(request, who):
    from auth_api import rbac

    from .change_set_access import SLUG

    user, tenant = _account(request)
    if tenant is None or not getattr(user, "is_authenticated", False):
        return _refuse("No active tenant selected.", 403)
    if not all(rbac.has_action(user, tenant, SLUG, a) for a in ("add", "change")):
        return _refuse(f"{who.said} only proposes changes, and its account can't prepare "
                       "change sets: that takes add and change on change sets.", 403)
    cs = ChangeSet.objects.create(
        tenant=tenant, created_by=user, name=(who.set_name or _today(who.name))[:120],
        **_columns(who))
    cs.editors.add(user, *who.told)
    return cs


def _tell(cs, who) -> None:
    """The bell for the account it was proposed as."""
    from core.models import Notification

    Notification.push([cs.created_by], kind="change_set_proposed",
                      title=f"Proposed by {who.name}: {cs.name}"[:200],
                      body="Review the change set, then merge it or close it.",
                      url=f"/change-sets/{cs.pk}", tenant=cs.tenant)


def with_its_set(request, who: Proposer, view, kwargs, *, into=None):
    """The answer to a read with what the proposer has in its open set added,
    or None when that adds nothing. For the assistants' tools: a later step names
    what an earlier one proposed."""
    from .collecting import HEADER, CollectMiddleware

    named = into or _own_open(who).order_by("-created_at").values_list("pk", flat=True).first()
    if named is None:
        return None
    request.META[HEADER] = str(named)
    return CollectMiddleware(None)._read(request, str(named), view, (), kwargs)


# ─── what it answers ─────────────────────────────────────────────────────────


def _said(response, who, named):
    """A collected answer, unmistakable for a saved one."""
    data = getattr(response, "data", None)
    if not isinstance(data, dict):
        return response
    cs = data.get("change_set") or {}
    data["proposed"] = True
    data["change_set"] = {
        **cs, "url": f"/change-sets/{named}",
        "detail": f"Proposed in the change set {cs.get('name')}. Nothing is live until a "
                  "person has reviewed and merged it."}
    response["X-Danbyte-Proposed"] = str(named)
    return response


def _why_not(response, who):
    """A refusal that speaks of leaving the change set means nothing to a
    proposer: it never chose one."""
    data = getattr(response, "data", None)
    if data is None:
        try:
            data = json.loads(response.content)
        except (AttributeError, ValueError):
            return response
    text = data.get("detail") if isinstance(data, dict) else None
    if response.status_code != 409 or not isinstance(text, (str, list)):
        return response
    text = text if isinstance(text, str) else " ".join(map(str, text))
    if data.get("code") in ("busy", "change_set_not_open"):
        return response
    why = _LEAVE.sub("", text).replace(", so nothing was saved.", ".").strip()
    return _refuse(f"{why} {who.said} only proposes changes, so nothing was saved.")


# ─── in front of every view ──────────────────────────────────────────────────


class ProposeMiddleware:
    """Asks :func:`decide` about every write by a propose-only API token.
    Reads, sessions and other tokens pass."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method in SAFE_METHODS:
            return None
        token = _token_in(request)
        if token is None or token.mode != PROPOSE:
            return None
        action = (getattr(view_func, "actions", None) or {}).get(request.method.lower())
        setattr(request, DECIDED, token.pk)
        try:
            return decide(request, proposer_of(token), getattr(view_func, "cls", None), action,
                          view_kwargs)
        except APIException:
            # The token itself is refused (its user, its tenant). The view says
            # so in its own words, and does not run.
            delattr(request, DECIDED)
            return None


def _token_in(request):
    """The token a request names, by the header the authentication reads. One
    that is expired or unknown is the authentication's to refuse."""
    from auth_api.models import ApiToken, hash_api_key

    parts = get_authorization_header(request).split()
    if len(parts) != 2 or parts[0].lower() != b"token":
        return None
    token = ApiToken.objects.select_related("user", "tenant").filter(
        key_hash=hash_api_key(parts[1].decode("latin-1"))).first()
    return None if token is None or token.is_expired else token
