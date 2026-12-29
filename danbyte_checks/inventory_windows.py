"""Windows inventory - Django-free, shared by the core and Outposts.

Discovery phase B2-win (#451). One fixed PowerShell script reads what a
Windows host has: the OS product, edition, version, build and UBR
(``HKLM\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion``), the installed
hotfixes (CIM ``Win32_QuickFixEngineering``, what ``Get-HotFix`` reads; the
servicing packages in the registry when CIM refuses the account), the
architecture, the installed programs from the Uninstall registry keys (64-bit and 32-bit
views) and, on Windows Server, the installed roles and features (CIM
``Win32_ServerFeature``). It prints one compact JSON document, which says of
each part whether it could be read: over SSH and WinRM Windows treats the
account as remote, and by default only administrators may ask WMI from
remote, so a standard account is refused there and must not read as "none".

The script is a constant. Nothing a user typed is ever placed in it and no
command line is composed from data: PowerShell is started as
``powershell -NoProfile -NonInteractive -EncodedCommand <base64>`` with the
base64 of the constant script (UTF-16LE, as PowerShell wants it), so the
command line holds only ``[A-Za-z0-9+/=]`` and there is nothing for a
remote shell (cmd.exe or PowerShell) to expand. The same script runs over
SSH and over WinRM.

Telling Windows from Linux over SSH uses only fixed commands, in order:
``cat /etc/os-release`` and ``cat /usr/lib/os-release`` (the Linux reader,
:mod:`danbyte_checks.inventory`); when both fail, ``cmd /c ver``, which a
Windows host answers ``Microsoft Windows [Version 10.0.20348.2340]``. Only
an answer of that exact shape runs the PowerShell script.

The parser is strict: a document that is not the expected shape is refused,
strings are stripped of control characters and capped, and at most
:data:`MAX_PROGRAMS` programs are kept.
"""
from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

from . import windows_facts

#: The script, kept short: the encoded form must fit cmd.exe's 8191
#: character command line. PowerShell 5.1 (Windows Server 2016 and later).
SCRIPT = (
    "$ErrorActionPreference='Stop';"
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    "$cv=Get-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion';"
    # Each part says 'ok', or which error kept it from being read.
    "$st=@{};function W($n,$b){try{$r=@(& $b);$st[$n]='ok';$r}catch{"
    "$st[$n]=[string]$_.FullyQualifiedErrorId+'|'+[string]$_.CategoryInfo.Category}};"
    "$os=W os {Get-CimInstance Win32_OperatingSystem};"
    "$ar=W environment {(Get-ItemProperty "
    "'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Session Manager\\Environment')"
    ".PROCESSOR_ARCHITECTURE};"
    "$hf=@(W hotfixes {Get-CimInstance Win32_QuickFixEngineering|ForEach-Object{"
    "[pscustomobject]@{id=[string]$_.HotFixID;description=[string]$_.Description;"
    "installed_on=[string]$_.InstalledOn}}});"
    # Only when CIM did not answer: 112 is Installed, 128 Permanent.
    "$pk=@();if($st['hotfixes'] -ne 'ok'){$pk=@(W packages {"
    "$k=[Microsoft.Win32.Registry]::LocalMachine.OpenSubKey("
    "'SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Component Based Servicing\\Packages');"
    "if(-not $k){throw 'NoPackagesKey'};"
    "foreach($n in @($k.GetSubKeyNames() -match '^Package_for_(KB|RollupFix)')){"
    "$s=$k.OpenSubKey($n);if($s){if(@(112,128) -contains $s.GetValue('CurrentState')){"
    "[pscustomobject]@{name=[string]$n;high=$s.GetValue('InstallTimeHigh');"
    "low=$s.GetValue('InstallTimeLow')}};$s.Close()}}})};"
    "$pr=@();$pe=@();foreach($v in @(@('HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*','x64'),"
    "@('HKLM:\\SOFTWARE\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*','x86'))){"
    "$a=$v[1];$pr+=@(Get-ItemProperty $v[0] -ErrorAction SilentlyContinue -ErrorVariable +pe|Where-Object{"
    "$_.DisplayName -and -not $_.SystemComponent -and -not $_.ParentKeyName}|ForEach-Object{"
    "[pscustomobject]@{name=[string]$_.DisplayName;version=[string]$_.DisplayVersion;"
    "publisher=[string]$_.Publisher;arch=$a}})};"
    "$st['programs']=$(if(@($pe|Where-Object{[string]$_.CategoryInfo.Category -eq 'PermissionDenied'}).Count)"
    "{'|PermissionDenied'}else{'ok'});"
    # The class exists on Windows Server only.
    "$fe=@();if([string]$cv.InstallationType -ne 'Client'){$fe=@(W features {"
    "Get-CimInstance Win32_ServerFeature|ForEach-Object{"
    "[pscustomobject]@{id=$_.ID;name=[string]$_.Name}}})};"
    "[pscustomobject]@{schema=2;product_name=[string]$cv.ProductName;"
    "edition_id=[string]$cv.EditionID;display_version=[string]$cv.DisplayVersion;"
    "release_id=[string]$cv.ReleaseId;current_build=[string]$cv.CurrentBuildNumber;"
    "ubr=$cv.UBR;installation_type=[string]$cv.InstallationType;"
    "caption=$(if($os){[string]$os.Caption}else{''});"
    "version=$(if($os){[string]$os.Version}else{''});"
    "architecture=$(if($os){[string]$os.OSArchitecture}else{''});"
    "environment_architecture=[string]$ar;parts=$st;"
    "hotfixes=$hf;packages=$pk;programs=$pr;features=$fe}|ConvertTo-Json -Depth 4 -Compress"
)

ENCODED = base64.b64encode(SCRIPT.encode("utf-16-le")).decode("ascii")
#: The argv for PowerShell (WinRM runs it as a command with these
#: arguments); joined with spaces for SSH, where it stays free of anything
#: a shell would expand.
POWERSHELL_ARGS = ("-NoProfile", "-NonInteractive", "-EncodedCommand", ENCODED)
POWERSHELL = "powershell " + " ".join(POWERSHELL_ARGS)

#: Every command this module sends over SSH. Constants only.
COMMANDS: dict[str, str] = {
    "ver": "cmd /c ver",
    "powershell": POWERSHELL,
    "facts": windows_facts.COMMAND,
}

MAX_PROGRAMS = 20_000
MAX_HOTFIXES = 2_000
MAX_FEATURES = 1_000
MAX_TEXT = 200

#: What became of a part of the answer.
READ, REFUSED, UNREAD, NOT_APPLICABLE = "read", "refused", "failed", "not_applicable"
PART_STATES = (READ, REFUSED, UNREAD, NOT_APPLICABLE)
#: Where it was read: WMI's CIM classes, or the registry.
CIM, REGISTRY = "cim", "registry"
#: The second script (:mod:`windows_facts`) also reads folders, the keys of the
#: services and whether a process runs.
FILES, SERVICES, PROCESS = "files", "services", "process"
SOURCES = ("", CIM, REGISTRY, FILES, SERVICES, PROCESS)
PARTS = ("hotfixes", "features", "architecture", "programs", *windows_facts.PARTS)

#: The word before the number is in the language of the host ("Version",
#: "version", "Versión", or bytes that are not UTF-8).
_VER = re.compile(
    r"Microsoft Windows \[[^\[\]\d\n]{1,40}?(\d{1,3})\.(\d{1,3})\.(\d{1,6})(?:\.(\d{1,7}))?\]")
#: What Microsoft's own SSH server says of itself before the login.
_SSH_BANNER = re.compile(r"^SSH-2\.0-OpenSSH_for_Windows(?:_|$)")
_KB = re.compile(r"^KB\d{4,8}$", re.IGNORECASE)
_BUILD = re.compile(r"^\d{1,6}$")
#: ``Package_for_KB5044281~31bf3856ad364e35~amd64~~26100.1.3``, and the monthly
#: cumulative update, which names its build and no KB number:
#: ``Package_for_RollupFix~31bf3856ad364e35~amd64~~26100.2033.1.8``.
_PACKAGE = re.compile(
    r"^Package_for_(?:(KB\d{4,8})|RollupFix~[^~]*~[^~]*~[^~]*~(\d{4,6}\.\d{1,7})\.)", re.IGNORECASE)
#: WBEM_E_ACCESS_DENIED and E_ACCESSDENIED, or a .NET exception by its name.
_REFUSED = re.compile(r"0x80041003|0x80070005|SecurityException|UnauthorizedAccess", re.IGNORECASE)
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


class WindowsParseError(ValueError):
    """The host's answer is not the expected shape."""


@dataclass
class Program:
    name: str
    version: str = ""
    publisher: str = ""
    #: ``x64`` (the native Uninstall key) or ``x86`` (WOW6432Node).
    arch: str = ""


@dataclass
class WindowsFacts:
    product_name: str = ""
    edition: str = ""
    display_version: str = ""
    caption: str = ""
    version: str = ""
    build: str = ""
    ubr: int | None = None
    installation_type: str = ""
    architecture: str = ""
    hotfixes: list[dict] = field(default_factory=list)
    features: list[str] = field(default_factory=list)
    #: The numbers of ``features``, in the same order: the names are in the language of
    #: the host. None when they were not read, or by a script from before.
    feature_ids: list[int] | None = None
    programs: list[Program] = field(default_factory=list)
    #: ``windows_facts.Facts.antivirus``.
    antivirus: list[dict] = field(default_factory=list)
    truncated: bool = False
    #: ``{part: {state, source, error}}``; empty for an answer that did not say.
    parts: dict = field(default_factory=dict)

    @property
    def full_build(self) -> str:
        """``10.0.20348.2340``: major.minor from the version, build, UBR."""
        if not self.build:
            return ""
        head = nt_version(self.version, self.build)
        if not head:
            return ""
        return f"{head}.{self.build}" + (f".{self.ubr}" if self.ubr is not None else "")


#: NT versions of the builds before Windows 10 (build 10240), for a host
#: whose CIM version string was not read: Windows Server 2012 is 6.2.9200,
#: 2012 R2 6.3.9600 (Microsoft's fixed builds are written so too).
_OLD_NT = {"9200": "6.2", "9600": "6.3"}


def nt_version(version: str, build: str) -> str:
    """The NT ``major.minor`` of a Windows host: from its version string
    (CIM's ``Version``, ``6.3.9600``) when it names this build, else from
    the build - ``10.0`` from Windows 10 / Server 2016 (build 10240) on,
    ``6.2`` / ``6.3`` for Server 2012 / 2012 R2, blank for anything else."""
    if not (build or "").isdecimal():
        return ""
    parts = (version or "").split(".")
    if len(parts) >= 2 and parts[0].isdecimal() and parts[1].isdecimal() and \
            (len(parts) < 3 or parts[2] == build):
        return f"{int(parts[0])}.{int(parts[1])}"
    if int(build) >= 10240:
        return "10.0"
    return _OLD_NT.get(str(int(build)), "")


def parse_ver(text: str) -> str | None:
    """The version in ``cmd /c ver`` output (``10.0.20348.2340``), or None
    when the answer is not a Windows one."""
    m = _VER.search(text or "")
    if not m:
        return None
    return ".".join(g for g in m.groups() if g is not None)


def is_windows_ssh(banner) -> bool:
    """Whether the SSH server's version line is that of OpenSSH for Windows."""
    if isinstance(banner, bytes):
        banner = banner.decode("ascii", errors="replace")
    return isinstance(banner, str) and bool(_SSH_BANNER.match(banner))


def _text(value, cap: int = MAX_TEXT) -> str:
    if value is None:
        return ""
    if not isinstance(value, (str, int, float)):
        return ""
    return _CTRL.sub("", str(value)).strip()[:cap]


def _list(value) -> list:
    """ConvertTo-Json writes a one-element array as the bare element."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _state(said) -> tuple[str, str]:
    """``(state, short error)`` of one part, from what the script noted:
    ``ok``, or ``<FullyQualifiedErrorId>|<category>``. The category and the
    codes are the same in every language of Windows."""
    said = _text(said)
    if said == "ok":
        return READ, ""
    code = re.search(r"0x[0-9A-Fa-f]{8}", said) or re.search(r"[\w.]+", said)
    refused = said.endswith("|PermissionDenied") or bool(_REFUSED.search(said))
    return REFUSED if refused else UNREAD, (code[0] if code else "")[:64]


def _part(state: str, source: str = "", error: str = "") -> dict:
    return {"state": state, "source": source, "error": error}


def _parts(doc: dict, installation_type: str) -> dict:
    """What became of each part. A part read from the registry keeps the error CIM
    gave: that is why it was read there."""
    said = doc.get("parts")
    said = said if isinstance(said, dict) else {}
    state = {k: _state(said.get(k)) for k in (
        "os", "environment", "hotfixes", "packages", "programs", "features")}

    def either(cim, registry, found=True):
        if state[cim][0] == READ and found:
            return _part(READ, CIM)
        if state[registry][0] == READ:
            return _part(READ, REGISTRY, state[cim][1])
        return _part(state[cim][0], "", state[cim][1])

    out = {"hotfixes": either("hotfixes", "packages"),
           "programs": _part(state["programs"][0], REGISTRY, state["programs"][1])}
    # An empty answer is no answer here: every Windows has an architecture.
    if _text(doc.get("architecture"), 32) or _text(doc.get("environment_architecture"), 32):
        out["architecture"] = either("os", "environment",
                                     bool(_text(doc.get("architecture"), 32)))
    else:
        first = next((state[k] for k in ("os", "environment") if state[k][0] != READ),
                     (UNREAD, ""))
        out["architecture"] = _part(first[0], "", first[1])
    out["features"] = _part(NOT_APPLICABLE) if installation_type.lower() == "client" else \
        _part(state["features"][0], CIM if state["features"][0] == READ else "",
              state["features"][1])
    return out


#: Seconds between 1601, where a FILETIME starts, and 1970.
_FILETIME_EPOCH = 11_644_473_600


def _filetime(high, low) -> str:
    """The day in the two halves of a FILETIME (``2026-12-09``, UTC). Blank for
    anything that is no plausible day: a wrong date is worse than none."""
    if any(isinstance(v, bool) or not isinstance(v, int) for v in (high, low)):
        return ""
    seconds = ((high & 0xFFFFFFFF) << 32 | (low & 0xFFFFFFFF)) / 10**7 - _FILETIME_EPOCH
    now = datetime.now(UTC)
    if not 946_684_800 <= seconds <= now.timestamp() + 2 * 86_400:
        return ""
    return datetime.fromtimestamp(seconds, UTC).date().isoformat()


#: The words of a client's edition id, for a host that gave no product name.
_EDITIONS = {"professional": "Pro", "core": "Home", "enterprise": "Enterprise",
             "education": "Education"}
_CLIENT_NAME = re.compile(r"^(?:Microsoft )?Windows (?:10|11)\b\s*", re.IGNORECASE)


def product_label(name: str, *, build: str = "", edition: str = "", display_version: str = "",
                  installation_type: str = "") -> str:
    """What to call a Windows host: ``Windows 11 Pro 26H2``.

    The registry of Windows 11 still says "Windows 10" (``ProductName``), so a
    client is named by its build: 22000 is the first of Windows 11. The words
    after the number are the host's own. A server keeps its name, and so does
    anything before Windows 10. Giving it its own answer changes nothing."""
    name = _text(name, 128)
    kind = (installation_type or "").strip().lower()
    client = kind == "client" or not kind and "server" not in name.lower() and \
        not (edition or "").lower().startswith("server")
    if not client or not (build or "").isdecimal() or int(build) < 10240 or \
            name and not _CLIENT_NAME.match(name):
        return name
    words = _CLIENT_NAME.sub("", name) or _EDITIONS.get((edition or "").lower(), "")
    release = _text(display_version, 16)
    if release and release.lower() not in words.lower().split():
        words = f"{words} {release}"
    return " ".join(f"Windows {11 if int(build) >= 22000 else 10} {words}".split())[:128]


def _features(facts: WindowsFacts, rows: list) -> None:
    """The roles and features, with their numbers when every one has one."""
    found: dict[int, str] = {}
    names = set()
    for row in rows:
        number = row.get("id") if isinstance(row, dict) else None
        name = _text(row.get("name") if isinstance(row, dict) else row, 64)
        if is_feature_id(number):
            found.setdefault(number, name or f"#{number}")
        elif name:
            names.add(name)
    if names or facts.parts.get("features", {}).get("state") != READ:
        facts.features = sorted(names | set(found.values()))
        return
    order = sorted(found.items(), key=lambda kv: (kv[1], kv[0]))
    facts.features = [name for _number, name in order]
    facts.feature_ids = [number for number, _name in order]


def is_feature_id(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value < 2**31


def parse_inventory(text: str) -> WindowsFacts:
    """The script's JSON document. Raises :class:`WindowsParseError` when
    it is not one (wrong schema, no build)."""
    raw = (text or "").lstrip("﻿").strip()
    try:
        doc = json.loads(raw)
    except ValueError:
        raise WindowsParseError("The host's answer is not JSON.") from None
    if not isinstance(doc, dict) or doc.get("schema") not in (1, 2):
        raise WindowsParseError("The host's answer is not the inventory document.")
    build = _text(doc.get("current_build"), 16)
    if not _BUILD.match(build):
        raise WindowsParseError("The host reported no build number.")
    ubr = doc.get("ubr")
    ubr = ubr if isinstance(ubr, int) and not isinstance(ubr, bool) and 0 <= ubr < 10**7 \
        else None
    facts = WindowsFacts(
        product_name=_text(doc.get("product_name"), 128),
        edition=_text(doc.get("edition_id"), 64),
        display_version=_text(doc.get("display_version") or doc.get("release_id"), 16),
        caption=_text(doc.get("caption"), 128),
        version=_text(doc.get("version"), 32) if re.fullmatch(
            r"\d{1,3}\.\d{1,3}(\.\d{1,6})?", _text(doc.get("version"), 32)) else "",
        build=build, ubr=ubr,
        installation_type=_text(doc.get("installation_type"), 32),
        architecture=_text(doc.get("architecture"), 32)
        or _text(doc.get("environment_architecture"), 32),
    )
    if doc["schema"] == 2:
        facts.parts = _parts(doc, facts.installation_type)
    seen = set()
    for h in _list(doc.get("hotfixes"))[:MAX_HOTFIXES]:
        if not isinstance(h, dict):
            continue
        kb = _text(h.get("id"), 16)
        if not _KB.match(kb) or kb.upper() in seen:
            continue
        seen.add(kb.upper())
        facts.hotfixes.append({"id": kb.upper(), "description": _text(h.get("description"), 64),
                               "installed_on": _text(h.get("installed_on"), 32)})
    for p in _list(doc.get("packages"))[:MAX_HOTFIXES * 5]:
        m = _PACKAGE.match(_text(p.get("name"))) if isinstance(p, dict) else None
        key = (m[1] or m[2]).upper() if m else ""
        if not key or key in seen or len(facts.hotfixes) >= MAX_HOTFIXES:
            continue
        seen.add(key)
        when = _filetime(p.get("high"), p.get("low"))
        facts.hotfixes.append(
            {"id": key, "description": "", "installed_on": when} if m[1] else
            {"id": "", "build": key, "description": "Cumulative update", "installed_on": when})
    _features(facts, _list(doc.get("features"))[:MAX_FEATURES])
    programs: dict[tuple, Program] = {}
    for p in _list(doc.get("programs")):
        if not isinstance(p, dict):
            continue
        name = _text(p.get("name"), 128)
        if not name:
            continue
        arch = _text(p.get("arch"), 8)
        arch = arch if arch in ("x64", "x86") else ""
        programs[(name.lower(), arch)] = Program(
            name=name,
            version=windows_facts.version_in_name(name) or _text(p.get("version"), 128),
            publisher=_text(p.get("publisher"), 128), arch=arch)
    rows = sorted(programs.values(), key=lambda x: (x.name.lower(), x.arch))
    facts.truncated = len(rows) > MAX_PROGRAMS
    facts.programs = rows[:MAX_PROGRAMS]
    return facts


def add_facts(facts: WindowsFacts, more: windows_facts.Facts) -> None:
    """Put what the second script read beside the first: its .NET as programs, without
    the ones the list of programs has as well."""
    dotnet = [Program(d["name"], d["version"], windows_facts.PUBLISHER, d["arch"])
              for d in more.dotnet]
    facts.programs = (dotnet + [p for p in facts.programs if not windows_facts.listed_twice(
        p.name, more.dotnet)])[:MAX_PROGRAMS]
    facts.antivirus = more.antivirus
    facts.parts = {**facts.parts, **more.parts}


def os_facts(facts: WindowsFacts) -> dict:
    """The facts in the shape the core stores as the host's OS (the keys
    :func:`danbyte_checks.inventory.parse_os_release` gives, plus the
    Windows ones)."""
    return {
        "id": "windows",
        "id_like": [],
        "version_id": facts.full_build[:32],
        "version_codename": facts.display_version.lower()[:32],
        "pretty_name": product_label(
            facts.caption or facts.product_name, build=facts.build, edition=facts.edition,
            display_version=facts.display_version, installation_type=facts.installation_type),
        "name": "Windows",
        "windows": {
            "product_name": facts.product_name, "edition": facts.edition,
            "display_version": facts.display_version, "build": facts.build,
            "ubr": facts.ubr, "installation_type": facts.installation_type,
            "architecture": facts.architecture, "hotfixes": facts.hotfixes,
            "features": facts.features, "feature_ids": facts.feature_ids,
            "parts": facts.parts,
            "antivirus": facts.antivirus,
        },
    }
