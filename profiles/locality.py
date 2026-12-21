"""Where a device profile may be used, under enhanced site separation.

A profile is global or local to one site, like the other catalogs. What a
profile writes onto a device or VM - its parent's sections, its platform,
its tags and custom-field values - must exist wherever the profile can be
assigned, so:

* a global profile names only global rows: a global parent, platform, tags
  and custom fields;
* a local profile names global rows or its own site's;
* a profile's child profiles are usable wherever it is (a global profile's
  children may be anything, a local one's are local to the same site);
* a local profile is assigned only to devices and VMs at its site.

With separation off none of this is checked, as with every other catalog.
"""
from __future__ import annotations


def enforced(tenant) -> bool:
    from core.effective_settings import separation_enabled

    return tenant is not None and separation_enabled(tenant)


def _usable(obj, site_id) -> bool:
    owner = getattr(obj, "owning_site_id", None)
    return owner is None or owner == site_id


def _where(site_id) -> str:
    return "a global profile" if site_id is None else "this site's profile"


def problems(tenant, site_id, *, parent=None, platform=None, tags=(), cf_keys=(),
             profile=None) -> dict[str, str]:
    """Field errors for a profile at ``site_id`` (None = global) naming these
    rows; ``profile`` is the saved profile when it exists, for its children
    and assignments. Empty when all is well or separation is off."""
    from customization.models import CustomField

    if not enforced(tenant):
        return {}
    out: dict[str, str] = {}
    if parent is not None and not _usable(parent, site_id):
        out["parent_id"] = f"{parent.name} is local to another site; {_where(site_id)} " \
            "can't inherit from it."
    if platform is not None and not _usable(platform, site_id):
        out["platform_id"] = f"{platform.name} is local to another site."
    bad = sorted(t.name for t in tags if not _usable(t, site_id))
    if bad:
        out["add_tag_ids"] = (
            f"Site-local tags cannot go on a global profile: {', '.join(bad)}."
            if site_id is None else f"Local to another site: {', '.join(bad)}."
        )
    if cf_keys:
        foreign = sorted(
            CustomField.objects.filter(tenant=tenant, key__in=list(cf_keys))
            .exclude(owning_site__isnull=True).exclude(owning_site_id=site_id)
            .values_list("key", flat=True)
        )
        if foreign:
            out["cf_values"] = f"Local to another site: {', '.join(foreign)}."
    if profile is not None and profile.pk is not None and site_id is not None:
        children = list(profile.children.exclude(owning_site_id=site_id)
                        .values_list("name", flat=True)[:5])
        if children:
            out["owning_site_id"] = (
                "Child profiles are not local to that site: " + ", ".join(children) + ".")
        else:
            elsewhere = _assigned_elsewhere(profile, site_id)
            if elsewhere:
                out["owning_site_id"] = (
                    f"Assigned to {elsewhere} object{'s' if elsewhere != 1 else ''} "
                    "at other sites: unassign them first.")
    return out


def _assigned_elsewhere(profile, site_id) -> int:
    from django.db.models import Q

    at_site = Q(device__site_id=site_id) | Q(virtual_machine__site_id=site_id)
    return profile.assignments.exclude(at_site).count()


def stored(profile) -> dict:
    """The rows a saved profile names, for :func:`problems`."""
    return {
        "parent": profile.parent,
        "platform": profile.platform,
        "tags": list(profile.add_tags.all()),
        "cf_keys": list((profile.cf_values or {}).keys()),
    }


def host_problem(profile, host) -> str | None:
    """Why ``profile`` can't go on ``host``: a local profile stays at its
    site. None when it may."""
    if profile.owning_site_id is None or not enforced(profile.tenant):
        return None
    if getattr(host, "site_id", None) == profile.owning_site_id:
        return None
    return f"{profile.name} is local to site {profile.owning_site.name}."
