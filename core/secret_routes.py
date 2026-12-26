"""Where a secret kept for somebody else may be sent, and who decides that.

Danbyte keeps two sorts of secret. Some belong to the server they were typed
for - a webhook's headers, the bind password of a directory - and an edit that
moves such a connection has to bring the secret again (:mod:`core.stored_secret`).
The others are kept *for* machines and handed on: the login of a switch goes to
the switch, to an Outpost that checks it, to PRTG. For those, whoever says where
they go can read them without ever holding *reveal*, by naming a server of their
own.

:func:`decides` is the one question asked before such a change is saved. A person
proves it's them; an API token has to be allowed to read stored secrets; and
where the place could be anybody's server, both need *reveal* on what is sent.

:data:`SENDERS` names every function that takes such a secret in hand, and the
route it is on. ``core.tests_secret_routes`` reads the code and fails for one that
isn't here, and for an encrypted field nobody has sorted.
"""
from __future__ import annotations

from dataclasses import dataclass

from rest_framework.exceptions import PermissionDenied


@dataclass(frozen=True)
class Route:
    """A way out, and what guards it."""

    to: str
    #: ``module:Class.function`` of what asks before the way is changed.
    asks: tuple[str, ...] = ()
    #: Why nothing asks, where nothing does.
    because: str = ""


ROUTES: dict[str, Route] = {
    "shown": Route("the person or tool that asked", (
        "monitoring.viewsets:DeviceCredentialViewSet.reveal",
        "monitoring.viewsets:SharedCredentialViewSet.reveal",
        "monitoring.viewsets:CertificateRequestViewSet.private_key",
        "api.viewsets:SecretPSKViewSetMixin._reveal_key",
    )),
    "ssh": Route("a machine that shows a host key accepted for its address", (
        "monitoring.host_key_trust:guard",
        "monitoring.viewsets:DeviceCredentialViewSet._ask_before_moving",
        "monitoring.viewsets:DeviceCredentialViewSet._validate_external_path",
        "monitoring.viewsets:SharedCredentialViewSet.hosts",
        "discovery.api:InventoryProfileViewSet._ask_where",
        "discovery.api:InventoryProfileViewSet.run",
    )),
    "personal": Route("a machine its owner agreed to", (
        "monitoring.my_logins_api:MyLogin.patch",
        "monitoring.terminal_login:_verdict",
    )),
    "outpost": Route("an Outpost", (
        "monitoring.viewsets:MonitoringEngineViewSet.enroll",
        "monitoring.viewsets:MonitoringEngineViewSet.perform_create",
        "monitoring.viewsets:MonitoringEngineViewSet.perform_update",
        "monitoring.viewsets:OutpostReleaseViewSet.perform_create",
        "monitoring.viewsets:OutpostReleaseViewSet.perform_update",
        "monitoring.views:engine_binding_view",
        "monitoring.views:settings_view",
        "discovery.api:InventoryProfileViewSet._ask_where",
    )),
    "prtg": Route("a PRTG server", (
        "prtg.viewsets:PrtgConnectionViewSet.perform_create",
        "prtg.viewsets:PrtgConnectionViewSet.perform_update",
        "prtg.registration_api:_AsksBeforePlacing._ask",
    )),
    "zabbix": Route("a Zabbix server", (
        "zabbix.viewsets:ZabbixConnectionViewSet.perform_create",
        "zabbix.viewsets:ZabbixConnectionViewSet.perform_update",
    )),
    "address": Route("the address on record", because=(
        "SNMP and the like have no key to tell a machine by; the docs say so")),
    "bmc": Route("the management address it was typed for", (
        "monitoring.views:device_redfish_view",)),
    "store": Route("the configured secret store", (
        "core.deployment:deployment_settings",)),
    "kept": Route("nowhere", because="reads it to save, compare or count"),
}

#: ``module:function`` (or ``module:Class.function``) -> its route.
SENDERS: dict[str, str] = {
    "discovery.follow:_read_many": "address",
    "monitoring.oid_walk:walk_device_oid": "address",
    "monitoring.runner:run_resolved": "address",
    "monitoring.snmp_poll:fetch_for": "address",
    "monitoring.snmp_sensors:poll_device_sensors": "address",
    "prtg.credentials:credential_values": "prtg",
    "prtg.credentials:device_credential_values": "prtg",
    "prtg.writer:credential_sections": "prtg",
    "prtg.writer:snmp_section": "prtg",
    "zabbix.templates:snmp_interface": "zabbix",
    "zabbix.templates:snmp_macros": "zabbix",
    "monitoring.outpost_views:build_fast_work": "outpost",
    "monitoring.outpost_views:build_snmp_work": "outpost",
    "monitoring.outpost_views:claim_and_build_work": "outpost",
    "discovery.runner:_credential": "ssh",
    "monitoring.terminal_login:_secret_of": "ssh",
    "monitoring.viewsets:CertificateRequestViewSet.private_key": "shown",
    "monitoring.viewsets:DeviceCredentialViewSet.reveal": "shown",
    "monitoring.viewsets:SharedCredentialViewSet.reveal": "shown",
    "monitoring.redfish:_Client.__init__": "bmc",
    "api.models:SecretBackedPSK._resolve_key": "kept",
    "compliance.tag_uses:_check_template": "kept",
    "compliance.tag_uses:sends_login": "kept",
    "core.secret_routes:outposts_get_any": "kept",
    "core.site_tls:on_issued": "kept",
    "monitoring.acme_engine:_client": "kept",
    "monitoring.csr:get_private_key": "kept",
    "monitoring.mac_tables:_scrub": "kept",
    "monitoring.host_key_trust:for_check": "kept",
    "monitoring.host_key_trust:keeps_ssh_logins": "kept",
    "monitoring.host_key_trust:logins_could_go": "kept",
    "monitoring.host_key_trust:signing_checks": "kept",
    "monitoring.models:DeviceCredential.resolve_secret": "kept",
    "monitoring.personal_logins:read": "kept",
    "monitoring.resolver:ResolvedCheck.secret_params": "kept",
    "monitoring.resolver:ResolvedCheck.signs_in": "kept",
    "monitoring.serializers:CheckTemplateSerializer.get_has_secrets": "kept",
    "monitoring.serializers:SecretParamsMergeMixin.update": "kept",
    "monitoring.serializers:SnmpProfileSerializer.get_has_secrets": "kept",
    "monitoring.ssh_host_keys:record_ssh_results": "kept",
    "monitoring.views:_redfish_payload": "kept",
    "monitoring.views:device_redfish_view": "kept",
    "prtg.registration_serializers:PrtgCredentialSerializer._set": "kept",
    "prtg.registration_serializers:PrtgCredentialSerializer.validate": "kept",
}

#: Every encrypted field: ``own`` belongs to the server beside it, ``handed on``
#: is kept for others, ``never leaves`` isn't sent at all.
FIELDS: dict[str, str] = {
    "core.deploymentsettings.secrets": "own",
    "core.tenantsettings.secrets": "own",
    "core.sitesettings.secrets": "own",
    "auth_api.identityprovider.secrets": "own",
    "integrations.webhook.secret": "own",
    "integrations.automationtarget.token": "own",
    "integrations.netboximportrun.secrets": "own",
    "integrations.windowsserverconnection.credentials": "own",
    "integrations.virtualizationsource.credentials": "own",
    "integrations.servicenowconnection.credentials": "own",
    "integrations.catalystconnection.credentials": "own",
    "zabbix.zabbixconnection.credentials": "own",
    "oxidized.oxidizedconnection.credentials": "own",
    "prtg.prtgconnection.credentials": "own",
    "monitoring.monitoringsettings.outpost_repo_token": "own",
    "monitoring.monitoringengine.ssh_credential": "own",
    "monitoring.notificationchannel.secrets": "own",
    "monitoring.redfishendpoint.secret_params": "own",
    "monitoring.issuer.secrets": "own",
    "backups.backuptarget.credentials": "own",
    "vulnerabilities.vulnerabilitysettings.secrets": "own",
    "prtg.prtgcredential.secret_params": "handed on",
    "monitoring.checktemplate.secret_params": "handed on",
    "monitoring.snmpprofile.secret_params": "handed on",
    "monitoring.storedsecret.value": "handed on",
    "auth_api.userprofile.secrets": "never leaves",
    "monitoring.monitoringengine.token": "never leaves",
    "monitoring.personallogin.row_key": "never leaves",
}


#: The types whose create or edit may ask (:func:`decides`). An import of
#: one asks before its first row (:func:`auth_api.prove.keep_for_this`); planned
#: changes and change sets take none of them.
ASKING_TYPES = frozenset({
    "monitoring.devicecredential", "monitoring.sharedcredential", "monitoring.outpostrelease",
    "discovery.inventoryprofile", "prtg.prtgconnection",
    "prtg.prtgpolicy", "prtg.prtgsensorprofile", "zabbix.zabbixconnection",
})


def may_reveal_all(user, tenant, models) -> bool:
    """Whether ``user`` holds *reveal* on every row of ``models`` in ``tenant``:
    a way out carries whichever of them comes along."""
    from auth_api import rbac
    from auth_api.object_types import slug_for_model

    if user.is_superuser:
        return True
    for model in models:
        rows = model.objects.filter(tenant=tenant)
        if not rows.exists():
            continue
        slug = slug_for_model(model)
        if not rbac.has_action(user, tenant, slug, "reveal") or rbac.restrict_queryset(
                rows, user, tenant, slug, "reveal").count() < rows.count():
            return False
    return True


NO_REVEAL = "This sends stored logins to another server, so it needs reveal on them."


def decides(request, to: str, *, tenant=None, reveals=()) -> None:
    """Ask before ``request`` says where kept secrets go. ``reveals``: the models
    whose secrets could reach a server of anybody's; the caller needs *reveal*
    on them. ``to``: what it is for, as the question ends ("To …"). Raises, with the code the browser answers by asking who is there."""
    from auth_api.prove import require_reader

    if reveals and not may_reveal_all(request.user, tenant, reveals):
        raise PermissionDenied({"detail": NO_REVEAL, "code": "reveal_required"})
    require_reader(request, to)


def goes_elsewhere(conn, new: dict, *, urls=(), secret: str) -> bool:
    """Whether saving ``new`` on ``conn`` leaves it talking to another server, or
    to one nobody checks: another address, another key, certificates ignored."""
    from .stored_secret import moved

    key = new.get(secret) or (new.get("credentials") or {}).get(secret)
    return moved(conn, new, urls=urls) \
        or bool(key and key != (conn.credentials or {}).get(secret)) \
        or bool(conn.verify_tls and new.get("verify_tls") is False)


def may_send_on(request, tenant, reveals, to: str) -> bool:
    """Whether what ``request`` does to a connection may leave it sending logins:
    asks a person who could to prove it's them, and answers False for who can't,
    so the change is saved and the sending waits."""
    from auth_api.prove import asked_already, in_browser, require_proof
    from auth_api.token_auth import ApiTokenAuthentication

    if not may_reveal_all(request.user, tenant, reveals):
        return False
    if asked_already(request):
        return True
    if in_browser(request):
        require_proof(request, to)
        return True
    if isinstance(getattr(request, "successful_authenticator", None), ApiTokenAuthentication):
        from auth_api.prove import token_reads_secrets

        return token_reads_secrets(request.auth)
    return False


def destination(conn) -> str:
    """Where ``conn`` sends to, in words: what somebody sees who lets it send
    again, and says back."""
    where = list(dict.fromkeys(filter(None, (
        conn.url, getattr(conn, "v2_base", "") or getattr(conn, "api_url", "")))))
    return ", ".join(where) + ("" if conn.verify_tls else ", certificate not checked")


def still_sends(conn, switch: str = "") -> bool:
    """Whether ``conn``, as the work under way holds it, may be sent a login now.
    Asked of the database before each: that work goes on for a while with the
    client it started with, and the connection may be held by now, or be
    another server altogether. ``switch``: a field that has to be on."""
    now = type(conn)._default_manager.filter(pk=conn.pk).first()
    return now is not None and not now.logins_held and (not switch or getattr(now, switch)) \
        and destination(now) == destination(conn) \
        and (now.credentials or {}) == (conn.credentials or {})


def release(request, conn, reveals) -> None:
    """Let a held connection send again: for the server the person saw, which
    they say back (``logins_to``). Somebody may have changed it since."""
    from rest_framework.exceptions import APIException

    decides(request, f"send stored logins to {destination(conn)}",
            tenant=conn.tenant, reveals=reveals)
    now = type(conn)._default_manager.select_for_update().get(pk=conn.pk)
    if not request.data.get("logins_to") == destination(now) == destination(conn):
        moved = APIException({
            "detail": f"It goes to {destination(now)} now. Check that, then send again.",
            "code": "moved", "logins_to": destination(now)})
        moved.status_code = 409
        raise moved


def outposts_get_any(tenant) -> bool:
    """Whether an Outpost of ``tenant`` would be handed a kept secret at all."""
    from monitoring.models import CheckTemplate, DeviceCredential, SharedCredential, SnmpProfile

    if DeviceCredential.objects.filter(tenant=tenant).exists() \
            or SharedCredential.objects.filter(tenant=tenant).exists():
        return True
    return any(row.secret_params for model in (SnmpProfile, CheckTemplate)
               for row in model.objects.filter(tenant=tenant).only("pk", "secret_params"))


def outposts_that_get_it(tenant) -> str:
    """Said once, with the first secret an Outpost would be handed: enrolling
    it asked nothing, as there was none."""
    from monitoring.models import MonitoringEngine

    names = [e.name for e in MonitoringEngine.objects.filter(
        tenant=tenant, kind=MonitoringEngine.REMOTE).order_by("name") if e.token_set]
    if not names:
        return ""
    said = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    return f"Stored logins also go to your Outposts, for what they check: {said}."


def decides_outpost(request, tenant, to: str) -> None:
    """:func:`decides` for what names or changes an Outpost."""
    if outposts_get_any(tenant):
        decides(request, to)
