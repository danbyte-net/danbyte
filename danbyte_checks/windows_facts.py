"""The antivirus and the .NET of a Windows host - Django-free, shared by the core
and Outposts.

A second fixed PowerShell script, run in the login of the first
(:mod:`danbyte_checks.inventory_windows`): together they would not fit the 8191
characters cmd.exe takes. It reads and changes nothing. Where each value comes from:

.NET Framework
    ``Release`` under ``NET Framework Setup\\NDP\\v4\\Full`` and ``Install`` under
    ``v3.5`` (learn.microsoft.com, "Determine which .NET Framework versions are
    installed").
.NET
    The folders ``shared\\<runtime>\\<version>`` and ``sdk\\<version>``, what
    ``dotnet --list-runtimes`` lists, under ``Program Files\\dotnet`` and the
    ``InstallLocation`` of the 32-bit registry view (dotnet/designs,
    "install-locations"). A folder left behind by an uninstall has no
    ``<runtime>.deps.json`` or ``dotnet.dll``.
Antivirus programs
    ``root/SecurityCenter2``, the list of Windows Security. **Only it can say that
    there is none**, and Windows Server has none. Else the file system drivers in the
    load order group *FSFilter Anti-Virus* (the group Microsoft gives to antivirus),
    named by the company Microsoft allotted the driver to. They say that one is
    installed, never that it is on.
Microsoft Defender Antivirus
    ``MSFT_MpComputerStatus``; for an account that WMI refuses, its process
    ``MsMpEng`` and its settings in the registry. Its service key is on every
    Windows: it says "part of Windows" and nothing about being on.

Three answers are kept apart: found, looked and found none, could not look.
"""
from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

SCRIPT = (
    "$ErrorActionPreference='Stop';"
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    "$st=@{};function W($n,$b){try{$r=@(& $b);$st[$n]='ok';$r}catch{"
    "$st[$n]=[string]$_.FullyQualifiedErrorId+'|'+[string]$_.CategoryInfo.Category}};"
    "$L=[Microsoft.Win32.Registry]::LocalMachine;function K($p){$L.OpenSubKey($p)};"
    "function V($p,$n){$k=K $p;if($k){$k.GetValue($n)}};"
    "$fw=@(W framework {$p='SOFTWARE\\Microsoft\\NET Framework Setup\\NDP\\';"
    "@{release=(V ($p+'v4\\Full') 'Release');v35=(V ($p+'v3.5') 'Install')}});"
    # A folder that isn't there is an answer, one that may not be opened is none.
    "function D($p){try{[IO.Directory]::GetDirectories($p)}"
    "catch [IO.DirectoryNotFoundException]{}};"
    "$dn=@(W dotnet {$ro=@(,@(($env:ProgramFiles+'\\dotnet'),[string]$env:PROCESSOR_ARCHITECTURE));"
    "if(${env:ProgramFiles(x86)}){$ro+=,@((${env:ProgramFiles(x86)}+'\\dotnet'),'x86')};"
    "$b=[Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine','Registry32')"
    ".OpenSubKey('SOFTWARE\\dotnet\\Setup\\InstalledVersions');"
    "if($b){foreach($a in $b.GetSubKeyNames()){"
    "$p=[string]$b.OpenSubKey($a).GetValue('InstallLocation');"
    "if($p -match '^[A-Za-z]:\\\\'){$ro+=,@($p.TrimEnd('\\'),$a)}}};"
    "foreach($r in $ro){foreach($f in @(D ($r[0]+'\\shared'))+@($r[0]+'\\sdk')){"
    "$n=Split-Path $f -Leaf;$w=$(if($n -eq 'sdk'){'dotnet.dll'}else{$n+'.deps.json'});"
    "foreach($v in @(D $f)){if([IO.Directory]::GetFiles($v,$w).Count){"
    "@{kind=$n;version=(Split-Path $v -Leaf);arch=$r[1]}}}}}});"
    # Windows Server has no Security Center.
    "$sc=@();if((V 'SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion' 'InstallationType') -ne 'Client')"
    "{$st['center']='server'}else{$sc=@(W center {"
    "Get-CimInstance -Namespace root/SecurityCenter2 AntiVirusProduct|%{"
    "@{name=[string]$_.displayName;state=[string]$_.productState}}})};"
    "$mp=@(W status {Get-CimInstance -Namespace root/Microsoft/Windows/Defender "
    "MSFT_MpComputerStatus|%{$u=$_.AntivirusSignatureLastUpdated;"
    "@{mode=[string]$_.AMRunningMode;enabled=$_.AntivirusEnabled;"
    "live=$_.RealTimeProtectionEnabled;"
    "signatures=$(if($u){$u.ToUniversalTime().ToString('o')})}}});"
    "$s='SYSTEM\\CurrentControlSet\\Services';$d='SOFTWARE\\Microsoft\\Windows Defender\\';"
    "$q='SOFTWARE\\Policies\\Microsoft\\Windows ';$t='Real-Time Protection';"
    "$se=@(W service {[bool](K ($s+'\\WinDefend'))});"
    "$pr=@(W process {[bool](Get-Process|?{$_.ProcessName -eq 'MsMpEng'})});"
    "$po=@(W settings {@{"
    "passive=(V ($q+'Advanced Threat Protection') 'ForceDefenderPassiveMode');"
    "off=@((V ($d+$t) 'DisableRealtimeMonitoring'),"
    "(V ($q+'Defender\\'+$t) 'DisableRealtimeMonitoring')) -contains 1}});"
    # Not through V: a function takes an array apart.
    "$si=@(W signatures {$k=K ($d+'Signature Updates');if($k){"
    "$b=$k.GetValue('SignaturesLastUpdated');"
    "if($b -is [byte[]] -and $b.Length -eq 8){[string][BitConverter]::ToInt64($b,0)}}});"
    # Start 4 is a driver that is switched off.
    "$dr=@(W drivers {$r=K $s;foreach($n in $r.GetSubKeyNames()){"
    "try{$k=$r.OpenSubKey($n)}catch{$k=$null};if($k){"
    "if($k.GetValue('Group') -eq 'FSFilter Anti-Virus' -and $k.GetValue('Start') -ne 4)"
    "{[string]$k.GetValue('ImagePath')+'|'+$n};$k.Close()}}});"
    "@{schema=1;parts=$st;framework=$fw;dotnet=$dn;center=$sc;status=$mp;"
    "service=$se;process=$pr;settings=$po;signatures=$si;drivers=$dr}"
    "|ConvertTo-Json -Depth 4 -Compress"
)
ENCODED = base64.b64encode(SCRIPT.encode("utf-16-le")).decode("ascii")
POWERSHELL_ARGS = ("-NoProfile", "-NonInteractive", "-EncodedCommand", ENCODED)
COMMAND = "powershell " + " ".join(POWERSHELL_ARGS)

#: Seconds the script may take. The programs are read by then: they are kept.
TIMEOUT = 45.0
MAX_ROWS = 500
MAX_ANTIVIRUS = 50

DEFENDER = "Microsoft Defender Antivirus"
#: ``passive``: beside another antivirus, which does the work.
ON, OFF, PASSIVE, UNKNOWN = "on", "off", "passive", ""
STATES = (ON, OFF, PASSIVE, UNKNOWN)
#: The parts of the answer the core keeps (:data:`inventory_windows.PARTS`).
PARTS = ("framework", "dotnet", "antivirus", "defender")

#: What of a row has a source of its own.
SOURCE_KEYS = ("name", "state", "signatures")

#: Lowest ``Release`` of each .NET Framework (Microsoft's table of minimum values).
FRAMEWORK = ((533320, "4.8.1"), (528040, "4.8"), (461808, "4.7.2"), (461308, "4.7.1"),
             (460798, "4.7"), (394802, "4.6.2"), (394254, "4.6.1"), (393295, "4.6"),
             (379893, "4.5.2"), (378675, "4.5.1"), (378389, "4.5"))
#: Folder of a runtime -> what Microsoft calls it.
KINDS = {"microsoft.netcore.app": ".NET Runtime",
         "microsoft.aspnetcore.app": "ASP.NET Core Runtime",
         "microsoft.windowsdesktop.app": ".NET Desktop Runtime",
         "sdk": ".NET SDK"}
FRAMEWORK_NAME = ".NET Framework"
PUBLISHER = "Microsoft Corporation"

#: Drivers of the group by the company Microsoft allotted them to
#: (learn.microsoft.com, "Allocated filter altitudes", read 2026-12-24). Others in the
#: group are left out: anti-cheat drivers of games are in it too.
DRIVERS = {file: company for company, files in {
    "AhnLab": "v3flt2k v3mifint v3ift2k", "Avast": "aswmonflt", "AVG": "avgmfx64 avgmfx86",
    "Avira": "avgntflt",
    "Bitdefender": "gemma atc trufos avc3 avckf vlflt gzflt hbflt ignis bddevflt",
    "Cisco": "immunetprotect immunetselfprotect ciscosam", "Comodo": "cmdguard cmdccav",
    "CrowdStrike": "csagent", "Cynet": "cdrv", "Deep Instinct": "deepinsfs",
    "Doctor Web": "dwshield dwshield64 spiderg3 dwprot", "Emsisoft": "a2acc a2acc64 eppfilebackup",
    "ESET": "eamonm", "F-Secure": "fsgk",
    "Fortinet": "fortishield fortimon2 fortirmon fortiaptfilter",
    "G Data": "miniicpt hookcentre pkticpt", "HarfangLab": "hlprotect", "Huorong": "sysdiag",
    "K7": "k7sentry", "Kaspersky": "klif klam klhk klbg", "Malwarebytes": "mbam flightrecorder",
    "McAfee": "mfehidk mfencoas epdrv mfesec", "Palo Alto Networks": "cyvrfsfd",
    "Panda": "psinfile psinproc", "Qihoo 360": "360avflt", "Quick Heal": "catflt",
    "SentinelOne": "sentinelmonitor", "Sophos": "sophosed savonaccess",
    "Symantec": "srtsp srtsp64 eectrl virtualagent",
    "Trend Micro": "tmpreflt tmevtmgr tmeyes tmesflt fileflt tmkmsnsr",
    "Webroot": "wrcore wrcore.x64 wrcore.x86 wrkrn ssfmonm",
}.items() for file in files.split()}

_VERSION = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,6}(?:-[0-9A-Za-z.-]{1,60})?$")
_ARCH = {"amd64": "x64", "x64": "x64", "x86": "x86"}
_IS_DEFENDER = re.compile(r"^(?:Microsoft|Windows) Defender(?: Antivirus)?$", re.IGNORECASE)
#: "Microsoft .NET SDK 11.0.100 (x64) from Visual Studio": the installer writes a
#: version of its own (44.11.32122) beside it.
_IN_NAME = re.compile(
    r"^Microsoft (?:\.NET(?: Core)?(?! Framework)|ASP\.NET Core|Windows Desktop)\b"
    r".*?(?<![\d.])(\d{1,3}\.\d{1,3}\.\d{1,5}(?:-[0-9A-Za-z.]+)?)(?![\d.]*\d)", re.IGNORECASE)


@dataclass
class Facts:
    #: ``[{name, version, arch}]``, the .NET that is there.
    dotnet: list[dict] = field(default_factory=list)
    #: ``[{name, builtin, state, signatures_at, sources}]``.
    antivirus: list[dict] = field(default_factory=list)
    #: ``{part: {state, source, error}}`` for :data:`PARTS`.
    parts: dict = field(default_factory=dict)


def version_in_name(name: str) -> str:
    """The .NET version a program of the Uninstall list has in its name, or blank."""
    m = _IN_NAME.match(name or "")
    return m[1] if m else ""


def _kind_in_name(name: str) -> str:
    low = name.lower()
    if " sdk " in low:
        return KINDS["sdk"]
    if low.startswith("microsoft windows desktop runtime"):
        return KINDS["microsoft.windowsdesktop.app"]
    if low.startswith("microsoft asp.net core") and ("shared framework" in low
                                                     or "runtime" in low):
        return KINDS["microsoft.aspnetcore.app"]
    if re.match(r"microsoft \.net(?: core)? runtime\b", low):
        return KINDS["microsoft.netcore.app"]
    return ""


def listed_twice(name: str, dotnet: list[dict]) -> bool:
    """Whether a program of the Uninstall list is one of ``dotnet``."""
    kind, version = _kind_in_name(name), version_in_name(name)
    return bool(kind and version) and any(
        d["name"] == f"{kind} {version}" for d in dotnet)


# ─── the answer ──────────────────────────────────────────────────────────────


def failed(error: str) -> Facts:
    """The script gave no answer: nothing is known, which is not "none"."""
    from .inventory_windows import UNREAD, _part

    return Facts(parts={p: _part(UNREAD, "", error[:64]) for p in PARTS})


def _filetime(text) -> str:
    text = str(text or "")
    if not re.fullmatch(r"\d{1,19}", text):
        return ""
    return _plausible(int(text) / 10**7 - 11_644_473_600)


def _iso(text) -> str:
    # .NET writes seven decimals; Python reads six.
    m = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?Z", str(text or ""))
    try:
        return _plausible(datetime.fromisoformat(m[1] + "+00:00").timestamp()) if m else ""
    except ValueError:
        return ""


def time_from(text) -> str:
    """A ``signatures_at`` that came over the wire, or blank."""
    try:
        at = datetime.fromisoformat(text) if isinstance(text, str) and len(text) < 40 else None
        return _plausible(at.timestamp()) if at and at.tzinfo else ""
    except (ValueError, OverflowError):
        return ""


def _plausible(seconds: float) -> str:
    """A time, or blank for one nobody can mean: before 2000, or after tomorrow."""
    if not 946_684_800 <= seconds <= datetime.now(UTC).timestamp() + 86_400:
        return ""
    return datetime.fromtimestamp(int(seconds), UTC).isoformat()


def _dotnet(doc: dict) -> list[dict]:
    from .inventory_windows import _list, _text

    rows: dict[tuple, dict] = {}

    def add(kind, version, arch=""):
        name = f"{kind} {version}"
        rows[(name, arch)] = {"name": name, "version": version, "arch": arch}

    for f in _list(doc.get("framework"))[:1]:
        if not isinstance(f, dict):
            continue
        release = f.get("release")
        if isinstance(release, int) and not isinstance(release, bool):
            version = next((v for low, v in FRAMEWORK if release >= low), "")
            if version:
                add(FRAMEWORK_NAME, version)
        if f.get("v35") == 1:
            add(FRAMEWORK_NAME, "3.5")
    for d in _list(doc.get("dotnet"))[:MAX_ROWS]:
        if not isinstance(d, dict):
            continue
        kind = KINDS.get(_text(d.get("kind"), 64).lower())
        version = _text(d.get("version"), 80)
        if kind and _VERSION.match(version):
            add(kind, version, _ARCH.get(_text(d.get("arch"), 8).lower(), ""))
    return sorted(rows.values(), key=lambda r: (r["name"], r["arch"]))


def _center_state(raw) -> str:
    """On or off from ``productState``: 0x1000 is set while it protects (266240 is on,
    262144 off). Snoozed and expired have other values there: not known."""
    raw = str(raw or "")
    if not raw.isdecimal() or len(raw) > 10:
        return UNKNOWN
    return {0: OFF, 1: ON}.get(int(raw) >> 12 & 0xF, UNKNOWN)


def _status_state(s: dict) -> str:
    """What ``MSFT_MpComputerStatus`` says. Windows Server 2016 has no running mode."""
    mode = str(s.get("mode") or "").strip().lower()
    enabled, live = s.get("enabled"), s.get("live")
    if "passive" in mode or "edr block" in mode:
        return PASSIVE
    if enabled is False or mode == "not running":
        return OFF
    if enabled is True and isinstance(live, bool):
        return ON if live else OFF
    return UNKNOWN


def _one(doc, key):
    from .inventory_windows import _list

    return next(iter(_list(doc.get(key))), None)


def parse(text: str) -> Facts:
    """The script's JSON document, or :func:`failed` for anything else."""
    from .inventory_windows import (
        CIM,
        FILES,
        NOT_APPLICABLE,
        READ,
        REGISTRY,
        SERVICES,
        UNREAD,
        _list,
        _part,
        _state,
        _text,
    )

    try:
        doc = json.loads((text or "").lstrip("\ufeff").strip())
    except ValueError:
        return failed("NoAnswer")
    if not isinstance(doc, dict) or doc.get("schema") != 1:
        return failed("NoAnswer")
    said = doc.get("parts") if isinstance(doc.get("parts"), dict) else {}
    st = {k: _state(said.get(k)) for k in (
        "framework", "dotnet", "center", "status", "service", "process", "settings",
        "signatures", "drivers")}
    ok = {k: v[0] == READ for k, v in st.items()}

    def part(key, source):
        return _part(st[key][0], source if ok[key] else "", st[key][1])

    out = Facts(dotnet=_dotnet(doc))
    out.parts = {"framework": part("framework", REGISTRY), "dotnet": part("dotnet", FILES),
                 "antivirus": _part(NOT_APPLICABLE) if said.get("center") == "server"
                 else part("center", CIM)}

    others: dict[str, dict] = {}
    listed = None
    for p in _list(doc.get("center"))[:MAX_ANTIVIRUS] if ok["center"] else ():
        name = _text(p.get("name"), 128) if isinstance(p, dict) else ""
        if not name:
            # Something is there that has no name: the list can't say "none".
            out.parts["antivirus"] = _part(UNREAD, "", "NoName")
            continue
        state = _center_state(p.get("state"))
        if _IS_DEFENDER.match(name):
            listed = state
            continue
        have = others.get(name.lower())
        # An update can leave the old entry beside the new one.
        if have is None or state == ON:
            others[name.lower()] = {
                "name": name, "builtin": False, "state": state, "signatures_at": "",
                "sources": {"name": CIM, **({"state": CIM} if state else {})}}
    if not ok["center"]:
        for d in _list(doc.get("drivers"))[:MAX_ROWS]:
            path, _sep, key = _text(d).rpartition("|")
            file = re.split(r"[\\/]", path)[-1].strip('" ').lower().removesuffix(".sys")
            company = DRIVERS.get(file) or DRIVERS.get(key.lower())
            if company:
                others[company.lower()] = {
                    "name": company, "builtin": False, "state": UNKNOWN, "signatures_at": "",
                    "sources": {"name": SERVICES}}

    out.antivirus = sorted(others.values(), key=lambda r: r["name"].lower())
    defender = _defender(doc, ok, listed, bool(others))
    if ok["service"] or defender:
        out.parts["defender"] = _part(READ, defender["sources"].get("state", REGISTRY)
                                      if defender else REGISTRY, st["status"][1])
    else:
        out.parts["defender"] = part("service", REGISTRY)
    if defender:
        out.antivirus.insert(0, defender)
    return out


def _defender(doc: dict, ok: dict, listed: str | None, others: bool) -> dict | None:
    """The row of Defender, or None when it isn't on this Windows (a server without the
    feature) or nobody knows."""
    from .inventory_windows import CIM, PROCESS, REGISTRY

    status = _one(doc, "status") if ok["status"] else None
    status = status if isinstance(status, dict) else None
    there = _one(doc, "service") if ok["service"] else None
    if there is not True and status is None and listed is None:
        return None
    sources = {"name": REGISTRY if there is True else CIM}
    state = _status_state(status) if status else UNKNOWN
    if state or listed:
        state = state or listed
        sources["state"] = CIM
    elif ok["process"]:
        running, settings = _one(doc, "process"), _one(doc, "settings")
        if running is False:
            state, sources["state"] = OFF, PROCESS
        elif running is True and ok["settings"] and isinstance(settings, dict):
            # It also runs beside another antivirus, passive: then nobody can say.
            if settings.get("off") is True:
                state, sources["state"] = OFF, REGISTRY
            elif not others and ok["drivers"] and settings.get("passive") != 1:
                state, sources["state"] = ON, PROCESS
    at = _iso(status.get("signatures")) if status else ""
    if at:
        sources["signatures"] = CIM
    elif ok["signatures"]:
        at = _filetime(_one(doc, "signatures"))
        if at:
            sources["signatures"] = REGISTRY
    return {"name": DEFENDER, "builtin": True, "state": state, "signatures_at": at,
            "sources": sources}


def summary(antivirus: list[dict], parts: dict) -> str:
    """``found``, ``none`` (looked, nothing there but a Defender that is off),
    ``unknown`` (could not look), or blank when the read didn't ask."""
    if "antivirus" not in (parts or {}):
        return ""
    if any(not a["builtin"] or a["state"] in (ON, PASSIVE) for a in antivirus):
        return "found"
    # A Defender of unknown state may be the one that is on.
    if parts["antivirus"]["state"] == "read" and all(a["state"] for a in antivirus):
        return "none"
    return "unknown"


__all__ = ["COMMAND", "Facts", "POWERSHELL_ARGS", "SCRIPT", "failed", "listed_twice", "parse",
           "summary", "version_in_name"]
