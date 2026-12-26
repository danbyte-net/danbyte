"""Whether the maker still fixes the OS of a host, as two fields of a condition (#616):
*OS support*, and whether extended support is still sold for that release.

Both are worked out from the platform: the dates entered on it, else its end-of-life data
(:mod:`compliance.eol`). A tenant has few platforms and many hosts, so the platforms are
read once and a condition is a list of their ids. Nothing is stored that would be wrong
tomorrow.

A host without a platform, or with one nobody knows the dates of, is not checked. It is
never "old". ``unknown`` can be asked for by name.
"""
from __future__ import annotations

from datetime import date
from functools import cached_property

from django.db.models import Q
from django.utils import timezone

from core.expressions import FieldDef, leaves

SUPPORT, EXTENDED = "os_support", "extended_support"
KEYS = (SUPPORT, EXTENDED)
TYPES = ("device", "virtualmachine")
CHOICES = (("supported", "Supported"), ("ending", "Ending soon"), ("eol", "Ended"),
           ("unknown", "Unknown"))
HELP = {
    SUPPORT: "Whether the maker still fixes the operating system. Uses the dates on the "
             "platform. Without a date it is unknown.",
    EXTENDED: "Whether the maker still sells extended support for this release today. It "
              "doesn't say that you have bought it.",
}
OFF = "End-of-life data is off"


class Platforms:
    """The platforms of one tenant with what is known of their support, read when a
    condition first asks."""

    def __init__(self, tenant):
        self.tenant = tenant

    @cached_property
    def on(self) -> bool:
        return self._cfg.enabled

    @cached_property
    def _cfg(self):
        from .eol import load_config

        return load_config()

    @cached_property
    def rows(self) -> dict:
        """``{platform id: (platform, status, end)}``."""
        from api.models import Platform

        from .eol import date_status, effective_of

        out = {}
        if self.tenant is None or not self.on:
            return out
        for p in Platform.objects.filter(tenant=self.tenant).select_related("eol_mapping"):
            e = effective_of(p, self._cfg)
            out[p.pk] = (p, date_status(
                e.end, self._cfg.warning_days, eol_reached=e.eol_reached), e.end)
        return out

    @cached_property
    def extended(self) -> dict:
        """``{platform id: extended support until}`` of the releases in the catalog, None
        for one without."""
        from .eol import _product_key, find_release, mapping_of
        from .models import EolProduct

        maps = {pk: m for pk, (p, _s, _e) in self.rows.items() if (m := mapping_of(p))}
        asked = {_product_key(m.source, m.product, m.tenant_id) for m in maps.values()}
        q = Q(pk__in=[])
        for source, name, tenant in asked:
            q |= Q(source=source, name=name, tenant_id=tenant)
        products = {_product_key(p.source, p.name, p.tenant_id): p
                    for p in EolProduct.objects.filter(q)} if asked else {}
        out = {}
        for pk, m in maps.items():
            release = find_release(products.get(_product_key(
                m.source, m.product, m.tenant_id)), m.cycle)
            if release is not None:
                until = release.get("extended_until")
                out[pk] = date.fromisoformat(until) if until else None
        return out

    # ── as conditions ──

    def both(self, node: dict, settle: bool | None = None) -> tuple[Q, Q]:
        """``(true, false)`` on the hosts. ``settle`` says which of the two a host is
        whose OS is unknown, instead of neither."""
        if not self.on:   # nobody knows of any host
            return Q(pk__in=[]), Q(pk__in=[])
        negated = node["cmp"] in ("not_in", "!=")
        if node["field"] == SUPPORT:
            known = {pk: s in node["values"] for pk, (_p, s, _e) in self.rows.items()
                     if s != "unknown"}
            unknown = True if "unknown" in node["values"] else None
        else:
            today = timezone.localdate()
            wanted = node["value"] == "true"
            known = {pk: (until is not None and until > today) == wanted
                     for pk, until in self.extended.items()}
            unknown = None
        yes = Q(platform__in=[pk for pk, hit in known.items() if hit])
        no = Q(platform__in=[pk for pk, hit in known.items() if not hit])
        rest = Q(platform__isnull=True) | ~Q(platform__in=list(known))
        if unknown:
            yes |= rest
        if negated:
            yes, no = no, yes
        if not unknown and settle is not None:
            yes, no = (yes | rest, no) if settle else (yes, no | rest)
        return yes, no

    # ── in words ──

    def _says(self, platform_id, key: str) -> tuple[str, bool]:
        """``(what is known, whether that is anything)``."""
        if not self.on:
            return OFF, False
        if platform_id not in self.rows:
            return "No platform", False
        platform, status, end = self.rows[platform_id]
        if key == SUPPORT:
            if status == "unknown":
                return f"{platform.name} has no end of support", False
            when = f" {end.isoformat()}" if end else ""
            word = {"eol": "support ended", "ending": "support ends",
                    "supported": "supported until" if end else "supported"}[status]
            return f"{platform.name}, {word}{when}", True
        if platform_id not in self.extended:
            return f"{platform.name} has no end-of-life data", False
        until = self.extended[platform_id]
        if until is None:
            return "no extended support", True
        word = "until" if until > timezone.localdate() else "ended"
        return f"extended support {word} {until.isoformat()}", True


def _lines(platforms: Platforms, object_type: str, nodes, hosts, known: bool) -> dict:
    from .fields import model_for

    keys = [k for k in KEYS if any(n["field"] == k for n in nodes)]
    out = {}
    for pk, platform in model_for(object_type).objects.filter(
            pk__in=list(hosts)).values_list("pk", "platform"):
        said = [platforms._says(platform, k) for k in keys]
        said = list(dict.fromkeys(text for text, sure in said if sure == known))
        if said:
            out[pk] = ", ".join(said)
    return out


def found(tenant, object_type: str, nodes, hosts) -> dict:
    """``{host id: "Debian 11, support ended 2024-08-14"}``."""
    return _lines(Platforms(tenant), object_type, nodes, hosts, True)


def why_not(tenant, object_type: str, nodes, hosts) -> dict:
    """``{host id: why nobody can tell}``."""
    return _lines(Platforms(tenant), object_type, nodes, hosts, False)


def notes(tenant, object_type: str, nodes, base) -> list[str]:
    """Plain lines about ``base``, the hosts the reader may see."""
    platforms = Platforms(tenant)
    if not platforms.on:
        return [f"{OFF}, so the support of an OS is not checked."]
    many = "devices" if object_type == "device" else "virtual machines"
    one = "device" if object_type == "device" else "virtual machine"

    def line(n, what):
        return [f"{n:,} {one if n == 1 else many} {'has' if n == 1 else 'have'} {what}."] \
            if n else []

    dated = [pk for pk, (_p, s, _e) in platforms.rows.items() if s != "unknown"]
    return line(base.filter(platform__isnull=True).count(), "no platform") + (
        line(base.filter(platform__isnull=False).exclude(platform__in=dated).count(),
             "a platform without an end of support")
        if any(n["field"] == SUPPORT for n in nodes) else []) + (
        line(base.filter(platform__isnull=False).exclude(
            platform__in=list(platforms.extended)).count(),
             "a platform without end-of-life data")
        if any(n["field"] == EXTENDED for n in nodes) else [])


def fields(platforms: Platforms, object_type: str) -> list[FieldDef]:
    if object_type not in TYPES:
        return []
    return [
        FieldDef(key=SUPPORT, label="OS support", kind="choice", choices=CHOICES,
                 ops=("in", "not_in"), both=platforms.both, text=False, help=HELP[SUPPORT]),
        FieldDef(key=EXTENDED, label="Extended support available", kind="bool",
                 ops=("=", "!="), both=platforms.both, text=False, help=HELP[EXTENDED]),
    ]


# ─── what changed ────────────────────────────────────────────────────────────


def _asks(rule) -> bool:
    return any(node.get("field") in KEYS
               for ast in (getattr(rule, "scope", None), rule.condition)
               for _p, node in leaves(ast))


def dates_changed(tenant_id=None) -> None:
    """New end-of-life data or settings: check the rules that set tags by it again, of one
    tenant or of all. The passing of a date itself is for the nightly run."""
    from .auto_tags import SETS_TAGS, request_rule
    from .models import ComplianceRule, TagRule

    which = {} if tenant_id is None else {"tenant": tenant_id}
    for rule in (*TagRule.objects.filter(enabled=True, **which),
                 *ComplianceRule.objects.filter(SETS_TAGS, enabled=True, **which).distinct()):
        if _asks(rule):
            request_rule(rule)


def _platform_changed(tenant_id, platform_id) -> None:
    """The dates of one platform, its name, or what it is mapped to."""
    from .auto_tags import at_commit, flush, tenants_asking
    from .fields import model_for

    if not tenants_asking(lambda node: node.get("field") in (*KEYS, "platform_name"),
                          tenant=tenant_id):
        return
    due = set()
    for t in TYPES:
        due |= {(tenant_id, t, pk) for pk in model_for(t).objects.filter(
            tenant=tenant_id, platform=platform_id).values_list("pk", flat=True)}
    if due:
        at_commit("_tags_due", due, flush)


def connect() -> None:
    from django.db.models.signals import post_delete, post_save

    from api.models import Platform

    from .models import EolMapping, EolSettings

    def platform(sender, instance, raw=False, created=False, **kwargs):
        if not raw and not created:
            _platform_changed(instance.tenant_id, instance.pk)

    def mapping(sender, instance, raw=False, **kwargs):
        if not raw and instance.platform_id:
            _platform_changed(instance.tenant_id, instance.platform_id)

    def settings(sender, instance, raw=False, created=False, **kwargs):
        if not raw and not created:
            dates_changed()

    post_save.connect(platform, sender=Platform, weak=False, dispatch_uid="os-support-platform")
    for signal in (post_save, post_delete):
        signal.connect(mapping, sender=EolMapping, weak=False,
                       dispatch_uid=f"os-support-mapping-{signal is post_save}")
    post_save.connect(settings, sender=EolSettings, weak=False,
                      dispatch_uid="os-support-settings")
