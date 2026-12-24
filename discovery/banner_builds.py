"""What a banner says about who built a program.

A banner shows the upstream version. A distribution fixes faults without
moving it, so the version alone says nothing about them. Debian and Ubuntu put
their package's revision in the SSH banner, though
(``SSH-2.0-OpenSSH_8.4p1 Debian-5+deb11u7``): with that the package version is
known, and the distribution's own advisories can answer.
"""
from __future__ import annotations

import re
from urllib.parse import quote

_SSH = re.compile(
    r"^SSH-2\.0-OpenSSH_(?P<version>[0-9][0-9A-Za-z.]{0,20}) "
    r"(?P<distro>Debian|Ubuntu)-(?P<revision>[0-9][0-9A-Za-z.+~]{0,40})\s*$")
_DEBIAN_RELEASE = re.compile(r"\+?deb(\d{1,3})u\d+$")
#: dpkg compares the epoch first, and no banner shows it. Debian's and
#: Ubuntu's openssh have had this one since 2003.
_OPENSSH_EPOCH = "1:"


def package_url(banner: str) -> str:
    """The package behind an SSH banner of Debian or Ubuntu, or ""."""
    m = _SSH.match((banner or "").strip())
    if m is None:
        return ""
    distro, revision = m["distro"].lower(), m["revision"]
    version = f"{_OPENSSH_EPOCH}{m['version']}-{revision}"
    url = f"pkg:deb/{distro}/openssh@{quote(version, safe='')}"
    release = _DEBIAN_RELEASE.search(revision) if distro == "debian" else None
    return url + (f"?distro=debian-{release[1]}" if release else "")


def tracked() -> dict:
    """``{product key: releases}`` of the packages banners named, in tenants
    with Discovery on: what the advisory fetch asks for as well."""
    from api.models import InstalledSoftware
    from vulnerabilities.identifiers import distro_release, purl_key, purl_qualifiers

    from .gate import active_tenant_ids

    out: dict = {}
    for purl in InstalledSoftware.objects.filter(
            tenant_id__in=active_tenant_ids(), version_source="banner",
            purl__startswith="pkg:deb/").values_list("purl", flat=True).distinct():
        kind, product = purl_key(purl)
        release = distro_release(kind, product.partition("/")[0],
                                 purl_qualifiers(purl).get("distro"))
        out.setdefault(("purl", "", kind, product), set()).add(release)
    return out
