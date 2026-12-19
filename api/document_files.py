"""Which files a document upload may be, and how a stored one is served (#545).

An allow-list, fail closed: a file's extension must be built in or on the
tenant's own list (``TenantSettings.document_extra_extensions``), and never one
of :data:`REFUSED_EXTENSIONS` - executables, scripts and markup a browser runs -
whatever a tenant lists. Every download is an attachment with ``nosniff``; a
type outside :data:`DOWNLOAD_TYPES` goes out as ``application/octet-stream``.

Certificates (``crt``/``cer``/``pem``) are built in for public certificates
only: a file holding a private key is refused (:func:`holds_private_key`). Key
stores (``key``, ``p12``, ``pfx``, ``jks``) are not built in; a tenant that
really keeps them here can list them.
"""
from __future__ import annotations

import os
import re

#: The largest file a document may be.
DOCUMENT_MAX_BYTES = 50 * 1024 * 1024  # 50 MB

BUILTIN_EXTENSIONS = frozenset({
    # documents and text
    "pdf", "txt", "text", "csv", "md", "rst", "log", "json", "yaml", "yml", "rtf",
    "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "odp",
    # images
    "png", "jpg", "jpeg", "gif", "webp", "bmp", "tiff",
    # archives
    "zip", "tar", "gz", "tgz", "7z",
    # network and system configuration (LANCOM lcf, MikroTik rsc, …)
    "lcf", "cfg", "conf", "cnf", "rsc", "ini", "xml", "toml",
    # packet captures
    "pcap", "pcapng",
    # diagrams
    "vsd", "vsdx", "drawio",
    # mail
    "eml", "msg",
    # public certificates
    "crt", "cer", "pem",
})

#: Never accepted, even when a tenant lists them: run by an OS, a shell, an
#: interpreter or a browser.
REFUSED_EXTENSIONS = frozenset({
    "exe", "dll", "msi", "msp", "bat", "cmd", "com", "scr", "pif", "cpl", "msc",
    "lnk", "reg", "hta", "vbs", "vbe", "js", "jse", "mjs", "cjs", "wsf", "wsh",
    "ps1", "psm1", "psd1", "sh", "bash", "zsh", "csh", "ksh", "py", "pyc", "pl",
    "rb", "php", "phtml", "php3", "php4", "php5", "phar", "cgi", "asp", "aspx",
    "jsp", "jar", "class", "war", "html", "htm", "xhtml", "shtml", "mht", "mhtml",
    "svg", "svgz", "xsl", "xslt", "swf", "apk", "app", "appimage", "dmg", "pkg",
    "deb", "rpm", "so", "dylib", "elf", "ocx", "sys", "drv", "gadget", "inf",
    "application", "appref-ms", "url", "desktop", "scf", "chm",
})

#: Cap on a tenant's own list.
MAX_EXTRA_EXTENSIONS = 50

_EXT = re.compile(r"^[a-z0-9]{1,16}$")

#: Content types a download keeps; anything else is application/octet-stream.
DOWNLOAD_TYPES = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "bmp": "image/bmp",
    "tiff": "image/tiff",
    "txt": "text/plain; charset=utf-8",
    "log": "text/plain; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
}

_CERT_EXTENSIONS = frozenset({"crt", "cer", "pem"})
_PRIVATE_KEY = re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")


def extension_of(name: str) -> str:
    """The lowercase extension of ``name`` without its dot, or ``""``."""
    return os.path.splitext(name or "")[1].lstrip(".").lower()


def clean_extra_extensions(value) -> list[str]:
    """A tenant's extra extensions, normalised (lowercase, no dot, sorted,
    unique). Raises ``ValueError`` naming what is wrong."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("A list of file extensions.")
    out: set[str] = set()
    for raw in value:
        if not isinstance(raw, str):
            raise ValueError("A list of file extensions.")
        ext = raw.strip().lstrip(".").lower()
        if not ext:
            continue
        if not _EXT.match(ext):
            raise ValueError(f"'{raw}' is not a file extension: letters and digits only.")
        if ext in REFUSED_EXTENSIONS:
            raise ValueError(f"'.{ext}' files can't be allowed.")
        out.add(ext)
    if len(out) > MAX_EXTRA_EXTENSIONS:
        raise ValueError(f"At most {MAX_EXTRA_EXTENSIONS} extensions.")
    return sorted(out)


def extra_extensions(tenant) -> frozenset[str]:
    """The tenant's own extensions as stored, minus any refused one (a row
    written before a type joined the refused list stays closed)."""
    if tenant is None:
        return frozenset()
    from core.models import TenantSettings

    tenant_id = getattr(tenant, "pk", tenant)
    stored = (
        TenantSettings.objects.filter(tenant_id=tenant_id)
        .values_list("document_extra_extensions", flat=True)
        .first()
    ) or []
    return frozenset(
        e for e in stored
        if isinstance(e, str) and _EXT.match(e) and e not in REFUSED_EXTENSIONS
    )


def allowed_extensions(tenant) -> frozenset[str]:
    """Every extension a document upload in ``tenant`` may have."""
    return (BUILTIN_EXTENSIONS | extra_extensions(tenant)) - REFUSED_EXTENSIONS


def holds_private_key(upload) -> bool:
    """True when a certificate upload carries a private key."""
    if extension_of(upload.name) not in _CERT_EXTENSIONS:
        return False
    pos = upload.tell() if hasattr(upload, "tell") else None
    try:
        upload.seek(0)
        found = False
        tail = b""
        for chunk in upload.chunks():
            buf = tail + chunk
            if _PRIVATE_KEY.search(buf):
                found = True
                break
            tail = buf[-64:]
        return found
    finally:
        upload.seek(pos or 0)


def download_type(name: str) -> str:
    """The content type a stored file is served with."""
    return DOWNLOAD_TYPES.get(extension_of(name), "application/octet-stream")
