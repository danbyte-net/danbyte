"""The review queue (#451 B3): proposals built from observed services.

Nothing here writes on its own. Each current observation (an open port on an
address) may propose, for a person to accept or ignore:

``service``   its device or VM has no Service on that port: add one
              (needs *add* on services, site scope included);
``software``  a fingerprint named a product, and the host has no install of
              an application of that name: add the install, and the
              application when the tenant has none of that name (needs
              *add* on installed software, and on applications for a new
              one, with its end-of-life product when that is clear,
              ``compliance.eol.ClearProducts``). The version comes from the
              banner; an existing install is never touched;
``join``      the host has that install and a service on that port, and the
              two are not linked: link them (needs *change* on installed
              software). A program can answer on several ports, one link for
              each. Only when it is clear: one service is on the port and one
              install of the application is there;
``cpe``       the product has a CPE guess and the tenant's application of
              that name is not mapped: map it, through the vulnerability
              data's own bulk create (``POST /api/vulnerabilities/mappings/
              bulk-create/``), with *change* on the application.

On an address with no device or VM only ``service`` is proposed, on the address
itself: software needs a device or VM to be installed on. An open port nothing
recognised proposes nothing; it is listed as an observed service only.

Ignore is remembered per observation and kind (``FindingDecision``) until
the observation's evidence changes (product, version, CPE or service name).
Software accepted from a banner says so (``version_source``), and vulnerability
matching treats its version as one that may be patched.
"""
from __future__ import annotations

from django.db.models import Q
from django.utils.text import slugify

from .banner_builds import package_url

KINDS = ("service", "software", "join", "cpe")
MAX_ROWS = 5000


def visible_observations(request, tenant, *, current=True):
    """Observations (current ones: the port was open at the last scan) on
    addresses the caller may view."""
    from api.models import IPAddress
    from auth_api import rbac

    from .models import ObservedService

    qs = ObservedService.objects.filter(tenant=tenant)
    if current:
        qs = qs.filter(gone_at__isnull=True)
    if not request.user.is_superuser:
        ips = rbac.restrict_queryset(IPAddress.objects.filter(tenant=tenant), request.user,
                                     tenant, "ipaddress", "view")
        qs = qs.filter(ip_address__in=ips.values("pk"))
    return qs.select_related("device", "virtual_machine", "ip_address")


def _host(o):
    if o.device_id:
        return "device", o.device
    if o.virtual_machine_id:
        return "virtual_machine", o.virtual_machine
    return "ip_address", o.ip_address


def _loose(o) -> bool:
    """On an address with no device or VM."""
    return not (o.device_id or o.virtual_machine_id)


def _place(o):
    """What a service of ``o`` stands on: the host, else the address."""
    return (o.device_id, o.virtual_machine_id) if not _loose(o) else ("", o.ip_address_id)


def _ref(obj, label="name"):
    return None if obj is None else {"id": str(obj.pk), "name": str(getattr(obj, label))}


def evidence(o) -> dict:
    return {"observed_id": str(o.pk), "address": o.address, "port": o.port,
            "protocol": o.protocol, "service_name": o.service_name,
            "banner": o.banner[:200], "source": o.source, "rule": o.rule,
            "confidence": o.confidence, "product": o.product, "vendor": o.vendor,
            "version": o.version, "cpe": o.cpe, "last_seen": o.last_seen}


def service_name(o) -> str:
    return (o.service_name or o.product or f"tcp-{o.port}")[:128]


def ports_of(tenant, o) -> set:
    """The ports of its host on which the product of ``o`` answers."""
    on = product_ports(tenant, [o.device_id] if o.device_id else [],
                       [o.virtual_machine_id] if o.virtual_machine_id else [])
    return on.get((o.device_id, o.virtual_machine_id, o.product.lower()), set())


def product_ports(tenant, dev_ids, vm_ids) -> dict:
    """``{(device id, VM id, product): {(protocol, port)}}`` of the ports open at
    the last scan: a product on one port is the program behind it."""
    from .models import ObservedService

    out: dict = {}
    for dev, vm, product, proto, port in ObservedService.objects.filter(
            tenant=tenant, gone_at__isnull=True).exclude(product="").filter(
            Q(device_id__in=dev_ids) | Q(virtual_machine_id__in=vm_ids)).values_list(
            "device_id", "virtual_machine_id", "product", "protocol", "port"):
        out.setdefault((dev, vm, product.lower()), set()).add((proto, port))
    return out


def _on_port(tenant, kind, host, protocol, port):
    """The services of ``host`` on a port."""
    from api.models import Service

    return Service.objects.filter(tenant=tenant, **{kind: host}).filter(
        Q(ports__contains=[port], protocol=protocol)
        | Q(**{f"protocol_ports__{protocol}__contains": [port]}))


def _services_of(tenant, o, kind, host) -> list:
    """The services the product of ``o`` answers on: of each of its ports the
    one service there, when it is one."""
    out = {}
    for protocol, port in sorted(ports_of(tenant, o)):
        there = list(_on_port(tenant, kind, host, protocol, port)[:2])
        if len(there) == 1:
            out.setdefault(there[0].pk, there[0])
    return list(out.values())


def _application(tenant, product):
    from api.models import Application

    return Application.objects.filter(tenant=tenant).filter(
        Q(name__iexact=product) | Q(slug=slugify(product))).first()


def build(tenant, observations, *, vulnerabilities_on: bool, include_ignored=False) -> list:
    """Every proposal for ``observations`` (a list of ObservedService)."""
    from api.models import Application, InstalledSoftware, Service

    from .models import FindingDecision

    obs = list(observations[:MAX_ROWS])
    if not obs:
        return []
    ignored = {(d.observed_id, d.kind): d.evidence for d in FindingDecision.objects.filter(
        tenant=tenant, observed__in=[o.pk for o in obs])}

    def is_ignored(o, kind):
        return ignored.get((o.pk, kind)) == o.evidence_key()

    dev_ids = {o.device_id for o in obs if o.device_id}
    vm_ids = {o.virtual_machine_id for o in obs if o.virtual_machine_id}
    ip_ids = {o.ip_address_id for o in obs if _loose(o)}
    have_ports: dict = {}
    for pk, name, dev, vm, ip, pm, proto, ports in Service.objects.filter(tenant=tenant).filter(
            Q(device_id__in=dev_ids) | Q(virtual_machine_id__in=vm_ids)
            | Q(ip_address_id__in=ip_ids)).values_list(
            "pk", "name", "device_id", "virtual_machine_id", "ip_address_id", "protocol_ports",
            "protocol", "ports"):
        port_map = {k: v for k, v in (pm or {}).items() if v} or {proto: ports or []}
        for p_, ps in port_map.items():
            for port in ps or []:
                for place in ((dev, vm), ("", ip)):
                    have_ports.setdefault((*place, p_, int(port)), []).append((pk, name))
    names = {o.product.strip().lower() for o in obs if o.product}
    apps = {}
    for a in Application.objects.filter(tenant=tenant).filter(
            Q(name__in=[o.product for o in obs if o.product])
            | Q(slug__in=[slugify(n) for n in names])):
        apps.setdefault(a.name.lower(), a)
        apps.setdefault(a.slug, a)
    installs: dict = {}
    for i in InstalledSoftware.objects.filter(tenant=tenant).filter(
            Q(device_id__in=dev_ids) | Q(virtual_machine_id__in=vm_ids)).only(
            "application_id", "device_id", "virtual_machine_id", "version").prefetch_related(
            "services"):
        installs.setdefault((i.application_id, i.device_id, i.virtual_machine_id), []).append(i)
    mapped: set = set()
    if vulnerabilities_on:
        from vulnerabilities.models import ProductMapping

        mapped = set(ProductMapping.objects.filter(
            tenant=tenant, application__isnull=False, enabled=True).values_list(
            "application_id", flat=True))

    out: list[dict] = []
    cpe_rows: dict = {}
    for o in obs:
        kind, host = _host(o)
        ev = evidence(o)
        hostref = {"kind": kind, **_ref(host, "ip_address" if _loose(o) else "name")}
        known = bool(o.service_name or o.product)
        if known and (*_place(o), o.protocol, o.port) not in have_ports:
            ign = is_ignored(o, "service")
            if include_ignored or not ign:
                out.append({"id": f"service:{o.pk}", "kind": "service", "host": hostref,
                            "title": f"Add service {service_name(o)} ({o.protocol}/{o.port})",
                            "proposal": {"name": service_name(o), "protocol": o.protocol,
                                         "port": o.port, "ip_address": str(o.ip_address_id)},
                            "confidence": o.confidence, "ignored": ign, "evidence": [ev]})
        if not o.product or _loose(o):
            continue
        app = apps.get(o.product.strip().lower()) or apps.get(slugify(o.product))
        if app is None or (app.pk, o.device_id, o.virtual_machine_id) not in installs:
            ign = is_ignored(o, "software")
            if include_ignored or not ign:
                label = f"{o.product} {o.version}".strip()
                out.append({"id": f"software:{o.pk}", "kind": "software", "host": hostref,
                            "title": f"Add installed software {label}",
                            "proposal": {"application": _ref(app),
                                         "application_name": o.product[:128],
                                         "version": o.version[:64]},
                            "confidence": o.confidence, "ignored": ign, "evidence": [ev]})
        else:
            here = installs[(app.pk, o.device_id, o.virtual_machine_id)]
            svcs = have_ports.get((o.device_id, o.virtual_machine_id, o.protocol, o.port), [])
            if len(here) == 1 and len(svcs) == 1 and svcs[0][0] not in {
                    x.pk for x in here[0].services.all()}:
                ign = is_ignored(o, "join")
                if include_ignored or not ign:
                    label = f"{app.name} {here[0].version}".strip()
                    out.append({"id": f"join:{o.pk}", "kind": "join", "host": hostref,
                                "title": f"Link {label} to {svcs[0][1]} ({o.protocol}/{o.port})",
                                "proposal": {"application": _ref(app), "version": here[0].version,
                                             "name": svcs[0][1], "protocol": o.protocol,
                                             "port": o.port, "service": str(svcs[0][0]),
                                             "install": str(here[0].pk)},
                                "confidence": o.confidence, "ignored": ign, "evidence": [ev]})
        if vulnerabilities_on and o.cpe and app is not None and app.pk not in mapped \
                and not (app.cpe_template or app.purl_template):
            parts = o.cpe.split(":")
            if len(parts) >= 5 and parts[2] in ("a", "o"):
                ident = ":".join(parts[:5])
                key = (app.pk, ident)
                ign = is_ignored(o, "cpe")
                if not include_ignored and ign:
                    continue
                row = cpe_rows.get(key)
                if row is None:
                    row = {"id": f"cpe:{app.pk}:{ident}", "kind": "cpe", "host": None,
                           "title": f"Map {app.name} to {ident}",
                           "proposal": {"application": _ref(app), "identifier": ident},
                           "confidence": o.confidence, "ignored": ign, "evidence": []}
                    cpe_rows[key] = row
                    out.append(row)
                row["evidence"].append(ev)
                row["ignored"] = row["ignored"] and ign
    rank = {"high": 0, "medium": 1, "low": 2}
    out.sort(key=lambda r: (KINDS.index(r["kind"]), rank.get(r["confidence"], 3), r["title"]))
    return out


# ─── accepting ───────────────────────────────────────────────────────────────


class Refused(Exception):
    """Why a finding was not accepted, for the user who tried."""


class Already(Refused):
    """What the finding proposes is there: nothing is left to do."""


def row_host(tenant, row):
    """The device, VM or address of a finding, or None."""
    from api.models import Device, IPAddress, VirtualMachine

    model = {"device": Device, "ip_address": IPAddress}.get(row["host"]["kind"], VirtualMachine)
    return model.objects.filter(tenant=tenant, pk=row["host"]["id"]).first()


def _check_created(user, tenant, slug, obj, what):
    """The caller may add this exact object (row and site scope included)."""
    from auth_api import rbac

    if user.is_superuser:
        return
    if not rbac.can_act_on(user, tenant, slug, "add", obj):
        raise Refused(f"You may not add {what} on this host.")


def accept_service(request, tenant, o) -> dict:
    from api.models import Service

    kind, host = _host(o)
    if _on_port(tenant, kind, host, o.protocol, o.port).exists():
        raise Already("There already is a service on this port.")
    svc = Service(tenant=tenant, name=service_name(o), protocol=o.protocol, ports=[o.port],
                  **{"ip_address": o.ip_address, kind: host})
    svc.save()
    _check_created(request.user, tenant, "service", svc, "services")
    linked = None if _loose(o) else _join(request.user, tenant, o, kind, host, svc)
    return {"kind": "service", "id": str(svc.pk), "name": str(svc), "made": [svc],
            "was": {"services": [str(svc.pk)]} if linked is not None else {}}


def _join(user, tenant, o, kind, host, svc):
    """Link ``svc`` to the software seen on its port, when that is clear. The
    install, or None. The links it has stay."""
    from api.models import InstalledSoftware
    from auth_api import rbac

    from .accepting import restamp

    app = _application(tenant, o.product) if o.product else None
    here = [] if app is None else list(InstalledSoftware.objects.filter(
        tenant=tenant, application=app, **{kind: host})[:2])
    if len(here) != 1 or here[0].services.filter(pk=svc.pk).exists() or not (
            user.is_superuser or rbac.can_act_on(user, tenant, "installedsoftware", "change",
                                                 here[0])):
        return None
    here[0].add_service(svc)
    restamp(tenant, here[0])
    return here[0]


def accept_join(request, tenant, o) -> dict:
    """Link the install and the service that are both on the port of ``o``."""
    kind, host = _host(o)
    svcs = [] if _loose(o) else list(
        _on_port(tenant, kind, host, o.protocol, o.port)[:2])
    if len(svcs) != 1:
        raise Refused("There is no longer exactly one service on this port.")
    inst = _join(request.user, tenant, o, kind, host, svcs[0])
    if inst is None:
        raise Refused("You may not change this software, or it is linked by now.")
    return {"kind": "join", "id": str(inst.pk), "name": str(inst), "made": [inst],
            "was": {"services": [str(svcs[0].pk)]}}


def application_for(user, tenant, name) -> tuple:
    """``(application, created)``: the tenant's application of that name, made
    with its end-of-life product when it has none."""
    from api.models import Application
    from auth_api import rbac
    from compliance.eol import clear_product

    app = _application(tenant, name)
    if app is not None:
        return app, False
    if not user.is_superuser and (
            not rbac.has_action(user, tenant, "application", "add")
            or rbac.site_scope(user, tenant, "application", "add") is not None):
        raise Refused(f"You need permission to add the application {name}.")
    base = slugify(name)[:120] or "application"
    slug, n = base, 1
    while Application.objects.filter(tenant=tenant, slug=slug).exists():
        n += 1
        slug = f"{base}-{n}"
    eol = clear_product(tenant.pk, name[:128], base)
    app = Application(tenant=tenant, name=name[:128], slug=slug,
                      eol_source=eol.source if eol else "", eol_product=eol.name if eol else "")
    app.save()
    return app, True


def accept_software(request, tenant, o) -> dict:
    from api.models import InstalledSoftware

    kind, host = _host(o)
    if _loose(o):
        raise Refused("The address has no device or VM.")
    if not o.product:
        raise Refused("Nothing to add.")
    user = request.user
    app, created = application_for(user, tenant, o.product)
    if InstalledSoftware.objects.filter(tenant=tenant, application=app, **{kind: host}).exists():
        raise Already("The host already has this application.")
    svcs = _services_of(tenant, o, kind, host)
    inst = InstalledSoftware(tenant=tenant, application=app, version=o.version[:64],
                             version_source="banner" if o.version else "",
                             purl=package_url(o.banner)[:255],
                             source="discovery", last_seen=o.last_seen, **{kind: host})
    inst.save()
    if svcs:
        inst.set_services(svcs)
    _check_created(user, tenant, "installedsoftware", inst, "software")
    out = {"kind": "software", "id": str(inst.pk), "name": f"{app.name} {inst.version}".strip(),
           "made": [app, inst] if created else [inst],
           "was": {"services": [str(x.pk) for x in svcs]} if svcs else {}}
    if created:
        out["application"] = {"id": str(app.pk), "name": app.name}
    return out
