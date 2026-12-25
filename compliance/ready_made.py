"""Ready-made rules (#616): questions people ask of their hosts, to switch on.

Each :class:`Use` becomes **one** rule. Nothing here is ever added by itself. Who
switches one on gets an ordinary tag rule, and with *Not allowed* a compliance rule
beside it, to change as they like.

**A name is only here with a proof.** ``proof`` says where it was found:

* ``read`` - read by Danbyte on a Windows PC.
* ``file:Id`` - in the maker's own installer, the one winget names with its SHA-256. It
  was opened, never run.
* ``source:url`` - in the installer's public source code.
* ``winget:Id`` - the name in Windows' own list (``DisplayName``) in the manifest at
  github.com/microsoft/winget-pkgs.
* ``docs:url`` - the maker's documentation.
* ``repo`` - the package lists of Debian, Ubuntu, Red Hat's rebuilds, or the maker.
* ``iana`` - the port list of IANA.

A name that is only likely stays out. So do programs that hide themselves from Windows'
list, and those mostly installed for one user: Danbyte sees neither.

Names are whole names. ``*`` stands only where a version follows, and a publisher where
the name is an everyday word. ``compliance.tests_ready_made`` checks every program against
names that look alike; ``scripts/ready_made_names.py`` refreshes those.

This file imports nothing of Danbyte, so that the script can read it.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date

#: Names in one condition, as :data:`compliance.installed.MAX_NAMES`.
NAMES_AT_ONCE = 20
#: A version from this file is proposed for so long.
KEEP_VERSIONS = 183


@dataclass(frozen=True)
class Program:
    """One line of a use that can be ticked: a program, a Windows role, open ports."""

    key: str
    label: str
    #: Names in Windows' list of programs, and of Linux packages.
    windows: tuple[str, ...] = ()
    linux: tuple[str, ...] = ()
    #: Only for ``windows``, where the name alone could be something else.
    publisher: str = ""
    #: Windows roles; ``else_ports`` are all open where the roles were not read.
    roles: tuple[str, ...] = ()
    else_ports: tuple[int, ...] = ()
    #: One of these is open.
    ports: tuple[int, ...] = ()
    #: Or all that these say.
    parts: tuple[Program, ...] = ()
    proof: str = ""
    ticked: bool = True
    #: Often installed for one user only: Danbyte doesn't see it then.
    one_user: bool = False
    #: .NET of this kind, as in :data:`compliance.installed._DOTNET`.
    dotnet: str = ""
    #: Versions: the product in the end-of-life data, and releases of it that only old
    #: systems get.
    eol: str = ""
    eol_not: tuple[str, ...] = ()
    #: Else a version from the maker's list of faults, and the day it was looked up.
    version: str = ""
    looked_up: date | None = None
    #: The version is a year in the name: ``{year: name}``.
    years: tuple[tuple[int, str], ...] = ()

    def all(self) -> Iterator[Program]:
        yield from (p for part in self.parts for p in part.all())
        if not self.parts:
            yield self

    def looks_for(self) -> list[str]:
        out = []
        for p in self.all():
            out += [f"{n} by {p.publisher}" if p.publisher else n for n in p.windows]
            out += [*p.linux, *p.roles, *(n for _y, n in p.years),
                    *(f"Port {n}" for n in p.ports), *([p.label] if p.dotnet else ())]
            if p.else_ports:
                out.append("Ports " + ", ".join(map(str, p.else_ports)))
        return out


def _has(field: str, negated=False, **match) -> dict:
    return {"kind": "has", "field": field, "negated": negated, "match": match}


def _any(terms: list) -> dict:
    return terms[0] if len(terms) == 1 else {"kind": "group", "op": "or", "terms": terms}


def _one_of(programs) -> list[dict]:
    """The conditions for "one of these is there", as few as possible."""
    names, own, roles, ports = [], [], [], []
    for p in (q for program in programs for q in program.all()):
        if p.publisher:
            own.append(_has("package", names=list(p.windows), publisher=p.publisher))
        for n in (*(() if p.publisher else p.windows), *p.linux):
            if n.lower() not in {x.lower() for x in names}:
                names.append(n)
        ports += [n for n in p.ports if n not in ports]
        if p.else_ports:
            roles.append(_has("windows_role", names=list(p.roles),
                              else_ports=list(p.else_ports)))
    plain = [r for program in programs for q in program.all() if not q.else_ports
             for r in q.roles]
    out = [_has("package", names=names[i:i + NAMES_AT_ONCE])
           for i in range(0, len(names), NAMES_AT_ONCE)] + own + roles
    if plain:
        out.append(_has("windows_role", names=plain))
    if ports:
        out.append(_has("port", ports=ports, protocol="tcp"))
    return out


def _older(program: Program, version: str) -> dict | None:
    if program.years:
        year = re.match(r"\d{4}", version)
        names = [n for y, n in program.years if year and y < int(year[0])]
        return _has("package", names=names) if names else None
    if program.dotnet == "framework":
        # 3.5 stays beside a newer one and is still supported: only the newest counts.
        return _has("dotnet", True, kind="framework", version={"cmp": "gte", "value": version})
    if program.dotnet:
        return _has("dotnet", kind=program.dotnet, version={"cmp": "lt", "value": version})
    return _has("package", names=[*program.windows, *program.linux],
                version={"cmp": "lt", "value": version})


@dataclass(frozen=True)
class Options:
    """What was chosen in a use."""

    programs: tuple[str, ...] = ()
    #: ``{program: version}``
    versions: tuple[tuple[str, str], ...] = ()
    roles: tuple[str, ...] = ()
    names: tuple[str, ...] = ()
    days: int | None = None


@dataclass(frozen=True)
class Use:
    key: str
    name: str
    about: str
    tag: str
    color: str
    #: ``programs``: one of them is there. ``versions``: one is older than its version.
    #: ``missing``: what was picked is not there. ``days``: something is older than some
    #: days, ``fixed``: nothing to choose; both say it in ``asks``. ``eol``: the
    #: end-of-life check.
    kind: str = "programs"
    programs: tuple[Program, ...] = ()
    #: The place whose device roles it is about.
    place: str = ""
    days: int | None = None
    asks: Callable[[int | None], dict] | None = None
    #: What the days are of.
    of: str = ""
    #: For the (i).
    info: str = ""

    def condition(self, chosen: Options) -> dict | None:
        """What its rule looks for; None when nothing was chosen."""
        if self.asks:
            return self.asks(chosen.days or self.days)
        if self.kind == "missing":
            return _has("package", True, names=list(chosen.names)) if chosen.names else None
        picked = [p for p in self.programs if p.key in chosen.programs]
        if self.kind == "versions":
            versions = dict(chosen.versions)
            terms = [t for p in picked if versions.get(p.key)
                     and (t := _older(p, versions[p.key]))]
        else:
            terms = _one_of(picked)
        if not terms or (self.place and not chosen.roles):
            return None
        if not self.place:
            return _any(terms)
        return {"kind": "group", "op": "and", "terms": [
            {"kind": "cmp", "field": "role", "cmp": "in", "values": list(chosen.roles)},
            _any(terms)]}

    def chosen_in(self, condition) -> Options:
        """The options a rule's condition was made with, as far as it has any."""
        leaves = list(_leaves(condition))
        has = [n for n in leaves if n.get("kind") == "has"]
        matches = [n["match"] for n in has]
        roles = next((tuple(n["values"]) for n in leaves
                      if n.get("field") == "role" and "values" in n), ())
        if self.asks:
            return Options(days=next((d for m in matches for d in (
                m.get("days"), m.get("signatures")) if d), None) if self.days else None)
        if self.kind == "missing":
            return Options(names=tuple(n for m in matches for n in m.get("names") or ()))
        if self.kind == "versions":
            versions = {}
            for p in self.programs:
                for m in matches:
                    version = (m.get("version") or {}).get("value", "")
                    if p.years:
                        version = next((str(y) for y in range(1990, 2100) if (
                            t := _older(p, str(y))) and t["match"] == m), "")
                    elif p.dotnet:
                        if m.get("kind") != p.dotnet:
                            continue
                    elif m.get("names") != [*p.windows, *p.linux]:
                        continue
                    if version:
                        versions[p.key] = version
            return Options(tuple(versions), tuple(versions.items()), roles)
        there = {(kind, str(v).lower(), m.get("publisher", ""))
                 for m in matches for kind in ("names", "ports") for v in m.get(kind) or ()}
        return Options(tuple(
            p.key for p in self.programs
            if all((kind, str(v).lower(), who) in there for q in p.all() for kind, v, who in (
                *(("names", n, q.publisher) for n in q.windows),
                *(("names", n, "") for n in (*q.linux, *q.roles)),
                *(("ports", n, "") for n in q.ports)))), roles=roles)


def _leaves(node) -> Iterator[dict]:
    if not isinstance(node, dict):
        return
    if node.get("kind") == "group":
        for t in node.get("terms") or ():
            yield from _leaves(t)
    else:
        yield node


# ─── the programs ────────────────────────────────────────────────────────────

_RED, _AMBER, _BLUE, _GREEN, _PURPLE = "#ef4444", "#f59e0b", "#3b82f6", "#22c55e", "#a855f7"
_GITHUB = "source:https://github.com/"

REMOTE = (
    Program("teamviewer", "TeamViewer", ("TeamViewer", "TeamViewer Host"),
            proof="file:TeamViewer.TeamViewer"),
    Program("chrome-remote-desktop", "Chrome Remote Desktop", ("Chrome Remote Desktop Host",),
            proof="file:Google.ChromeRemoteDesktopHost"),
    Program("realvnc", "RealVNC", ("RealVNC Server *", "VNC Server *", "RealVNC Viewer *",
                                   "VNC Viewer *"), proof="winget:RealVNC.VNCServer"),
    Program("ultravnc", "UltraVNC", ("UltraVNC",), proof="file:uvncbvba.UltraVNC"),
    # The name in the installer is "TigerVNC 1.16.2 (build)".
    Program("tigervnc", "TigerVNC", ("TigerVNC *",),
            ("tigervnc-standalone-server", "tigervnc-server"),
            proof=_GITHUB + "TigerVNC/tigervnc/blob/master/release/tigervnc.iss.in"),
    Program("tightvnc", "TightVNC", linux=("tightvncserver",), proof="repo"),
    Program("rustdesk", "RustDesk", ("RustDesk",), ("rustdesk",),
            proof=_GITHUB + "rustdesk/rustdesk/blob/master/src/platform/windows.rs"),
    Program("splashtop", "Splashtop Streamer", ("Splashtop Streamer",),
            proof="winget:Splashtop.SplashtopStreamer"),
    Program("supremo", "Supremo", ("Supremo",), publisher="Nanosystems",
            proof="file:Nanosystems.Supremo"),
    Program("hoptodesk", "HopToDesk", ("HopToDesk",), proof="winget:HopToDesk.HopToDesk"),
    Program("parsec", "Parsec", ("Parsec",), publisher="Parsec", proof="winget:Parsec.Parsec"),
    Program("xrdp", "xrdp", linux=("xrdp",), proof="repo"),
    Program("x11vnc", "x11vnc", linux=("x11vnc",), proof="repo"),
)
AI = (
    Program("copilot", "Microsoft Copilot", ("Copilot", "Microsoft Copilot"),
            publisher="Microsoft", proof="read"),
    Program("github-copilot", "GitHub Copilot", ("GitHub Copilot CLI", "GitHub Copilot"),
            proof="read"),
    Program("cursor", "Cursor", ("Cursor",), publisher="Anysphere",
            proof="file:Anysphere.Cursor", one_user=True),
)
GAMES = (
    Program("steam", "Steam", ("Steam",), ("steam", "steam-installer"), proof="read"),
    Program("epic-games", "Epic Games", ("Epic Games Launcher",),
            proof="file:EpicGames.EpicGamesLauncher"),
    Program("gog-galaxy", "GOG Galaxy", ("GOG GALAXY",), proof="file:GOG.Galaxy"),
    Program("minecraft", "Minecraft Launcher", ("Minecraft Launcher",),
            proof="file:Mojang.MinecraftLauncher"),
    Program("lutris", "Lutris", linux=("lutris",), proof="repo"),
)
SHARING = (
    Program("qbittorrent", "qBittorrent", ("qBittorrent",), ("qbittorrent", "qbittorrent-nox"),
            proof=_GITHUB + "qbittorrent/qBittorrent/blob/master/dist/windows/installer.nsh"),
    Program("transmission", "Transmission", ("Transmission 3.*", "Transmission 4.*"),
            ("transmission-gtk", "transmission-qt", "transmission-daemon"),
            proof="winget:Transmission.Transmission"),
    Program("deluge", "Deluge", ("Deluge 1.*", "Deluge 2.*"), ("deluge", "deluged"),
            proof="winget:DelugeTeam.Deluge"),
    Program("frostwire", "FrostWire", ("FrostWire *",), proof="file:FrostWire.FrostWire"),
    Program("soulseek", "Soulseek", ("SoulseekQt version *",), proof="file:Soulseek.SoulseekQt"),
    Program("ktorrent", "KTorrent", linux=("ktorrent",), proof="repo"),
    Program("rtorrent", "rTorrent", linux=("rtorrent",), proof="repo"),
    Program("dropbox", "Dropbox", ("Dropbox",), proof="file:Dropbox.Dropbox"),
    Program("box", "Box", ("Box",), publisher="Box", proof="file:Box.Box"),
    Program("mega", "MEGA", ("MEGAsync",), proof="file:Mega.MEGASync"),
    Program("syncthing", "Syncthing", linux=("syncthing",), proof="repo"),
    Program("rclone", "rclone", linux=("rclone",), proof="repo"),
    # Often the company's own.
    Program("nextcloud", "Nextcloud", ("Nextcloud",), ("nextcloud-desktop",),
            proof="file:Nextcloud.NextcloudDesktop", ticked=False),
)
VPN = (
    Program("proton-vpn", "Proton VPN", ("Proton VPN",), proof="winget:Proton.ProtonVPN"),
    Program("mullvad", "Mullvad VPN", ("Mullvad VPN 20*",), proof="winget:MullvadVPN.MullvadVPN"),
    Program("nordvpn", "NordVPN", ("NordVPN",), proof="file:NordSecurity.NordVPN"),
    Program("ivpn", "IVPN", ("IVPN Client",), proof="file:IVPN.IVPN"),
    Program("tailscale", "Tailscale", ("Tailscale",), ("tailscale",),
            proof="file:Tailscale.Tailscale"),
    Program("netbird", "NetBird", ("NetBird",), ("netbird",), proof="winget:Netbird.Netbird"),
    # Both hide their package and add a second entry of the same name that is shown.
    Program("hamachi", "Hamachi", ("Hamachi",), publisher="LogMeIn", proof="file:LogMeIn.Hamachi"),
    Program("zerotier", "ZeroTier", ("ZeroTier One",),
            proof=_GITHUB + "zerotier/ZeroTierOne/blob/dev/ext/installfiles/windows/"
                            "ZeroTier%20One.aip"),
    Program("tor", "Tor", linux=("tor",), proof="repo"),
)
SCANNING = (
    Program("nmap", "Nmap", ("Nmap *",), ("nmap", "zenmap"), publisher="Nmap",
            proof=_GITHUB + "nmap/nmap/blob/master/mswin32/nsis/Nmap.nsi"),
    Program("advanced-ip-scanner", "Advanced IP Scanner", ("Advanced IP Scanner",),
            proof="file:Famatech.AdvancedIPScanner"),
    Program("angry-ip-scanner", "Angry IP Scanner", ("Angry IP Scanner",),
            proof="file:angryziber.AngryIPScanner"),
    Program("softperfect-scanner", "SoftPerfect Network Scanner",
            ("SoftPerfect Network Scanner version *",), proof="file:SoftPerfect.NetworkScanner"),
    Program("masscan", "masscan", linux=("masscan",), proof="repo"),
    Program("john", "John the Ripper", linux=("john",), proof="repo"),
    Program("hashcat", "hashcat", linux=("hashcat",), proof="repo"),
    Program("aircrack", "Aircrack-ng", linux=("aircrack-ng",), proof="repo"),
    Program("sqlmap", "sqlmap", linux=("sqlmap",), proof="repo"),
    Program("wireshark", "Wireshark", ("Wireshark *",), ("wireshark", "tshark", "wireshark-cli"),
            proof=_GITHUB + "wireshark/wireshark/blob/master/packaging/nsis/"
                            "wireshark-common.nsh", ticked=False),
)
_SQL_YEARS = tuple((y, f"Microsoft SQL Server {name} (64-bit)") for y, name in (
    (2008, "2008"), (2008, "2008 R2"), (2012, "2012"), (2014, "2014"), (2016, "2016"),
    (2017, "2017"), (2019, "2019"), (2022, "2022"), (2025, "2025")))
_SQL_DOCS = "docs:https://learn.microsoft.com/sql/sql-server/install/uninstall-an-existing-instance"
DATABASES = (
    Program("sql-server", "SQL Server", tuple(n for _y, n in _SQL_YEARS), proof=_SQL_DOCS),
    Program("mysql", "MySQL", ("MySQL Server *",),
            ("mysql-server", "mysql-server-8.0", "mysql8.4-server"), proof="winget:Oracle.MySQL"),
    Program("mariadb", "MariaDB", ("MariaDB 1*",), ("mariadb-server",),
            proof="winget:MariaDB.Server"),
    Program("mongodb", "MongoDB", ("MongoDB * SSL (64 bit)",), ("mongodb-org-server",),
            proof="winget:MongoDB.Server"),
    Program("postgresql", "PostgreSQL", linux=(
        "postgresql-server", "postgresql-14", "postgresql-15", "postgresql-16",
        "postgresql-17"), proof="repo"),
    Program("redis", "Redis or Valkey", linux=("redis-server", "redis", "valkey-server",
                                               "valkey"), proof="repo"),
)
WEB = (
    Program("iis", "IIS", roles=("Web Server (IIS)",),
            proof="docs:https://learn.microsoft.com/windows-server/administration/server-core/"
                  "server-core-roles-and-services"),
    Program("apache", "Apache", linux=("apache2", "httpd"), proof="repo"),
    Program("nginx", "nginx", linux=("nginx",), proof="repo"),
    Program("lighttpd", "lighttpd", linux=("lighttpd",), proof="repo"),
    Program("caddy", "Caddy", linux=("caddy",), proof="repo"),
    Program("haproxy", "HAProxy", linux=("haproxy",), proof="repo"),
    Program("tomcat", "Tomcat", linux=("tomcat10", "tomcat11", "tomcat"), proof="repo"),
)
DNS_DHCP = (
    Program("windows-dns", "DNS on Windows Server", roles=("DNS Server",), proof=WEB[0].proof),
    Program("windows-dhcp", "DHCP on Windows Server", roles=("DHCP Server",),
            proof=WEB[0].proof),
    # Not dnsmasq: on Red Hat it comes along with libvirt.
    Program("dns", "BIND, Unbound, PowerDNS", linux=("bind9", "bind", "unbound", "pdns-server"),
            proof="repo"),
    Program("dhcp", "ISC DHCP, Kea",
            linux=("isc-dhcp-server", "dhcp-server", "kea-dhcp4-server", "kea"), proof="repo"),
)


def _port(key, label, *ports, proof="iana", ticked=True):
    return Program(key, label, ports=ports, proof=proof, ticked=ticked)


def _together(key, label, programs):
    return Program(key, label, parts=tuple(p for p in programs if p.ticked))


_DOTNET_DOCS = "docs:https://learn.microsoft.com/dotnet/core/install/how-to-detect-installed-versions"

OLDER = (
    # Nobody publishes when a release of these ends.
    Program("edge", "Microsoft Edge", ("Microsoft Edge",), proof="file:Microsoft.Edge"),
    Program("chrome", "Google Chrome", ("Google Chrome",), proof="file:Google.Chrome",
            eol="chrome"),
    # 115 is only still made for Windows 7 and 8.
    Program("firefox", "Mozilla Firefox", ("Mozilla Firefox (*",), proof="winget:Mozilla.Firefox",
            eol="firefox", eol_not=("115",)),
    Program("java", "Java", ("Java 8 Update *", "Eclipse Temurin JRE*"),
            proof="winget:Oracle.JavaRuntimeEnvironment"),
    Program("python", "Python", ("Python 3.*", "Python 2.7.*"), proof="winget:Python.Python.3.14",
            eol="python", one_user=True),
    Program("openssl", "OpenSSL for Windows", ("OpenSSL *",),
            proof="winget:ShiningLight.OpenSSL.Light", eol="openssl"),
    Program("putty", "PuTTY", ("PuTTY release *",), proof="winget:PuTTY.PuTTY",
            version="0.85", looked_up=date(2026, 12, 24)),
    Program("winscp", "WinSCP", ("WinSCP *",),
            proof=_GITHUB + "winscp/winscp/blob/master/deployment/winscpsetup.iss"),
    Program("7zip", "7-Zip", ("7-Zip 1*", "7-Zip 2*", "7-Zip 9.*"), proof="winget:7zip.7zip",
            version="26.06", looked_up=date(2026, 12, 24)),
    Program("sql-server", "SQL Server", years=_SQL_YEARS, proof=_SQL_DOCS, eol="mssqlserver"),
)

_ONE_USER = "Programs that somebody installed only for themselves are not seen."
_ROLES_OF_SERVERS = "On Windows Server its role counts. "

USES: tuple[Use, ...] = (
    Use("use-no-antivirus", "No antivirus is on", "There is none, or it is off.",
        "no-antivirus", _RED, "fixed", asks=lambda _days: _has("antivirus", True, on=True),
        info="Windows Server has no list of antivirus programs. A server where Danbyte finds "
             "none is not checked."),
    Use("use-old-signatures", "Old antivirus signatures",
        "The antivirus is on, but its signatures are older than the days you set.",
        "old-signatures", _AMBER, "days", days=7, of="The signatures",
        asks=lambda days: _has("antivirus", on=True, signatures=days),
        info="Counted on the day the host was read. Not every antivirus says how old they are."),
    Use("use-old-programs", "Programs older than a version",
        "Chrome, Firefox, Java, PuTTY and others. You set the versions.",
        "update-needed", _AMBER, "versions", OLDER,
        info="The proposed version is the oldest one that is still supported, or the first "
             "without the faults its maker lists. " + _ONE_USER),
    Use("use-old-dotnet", ".NET older than a version",
        ".NET and .NET Framework. You set the versions.", "old-dotnet", _AMBER, "versions",
        (Program("runtime", ".NET", dotnet="runtime", proof=_DOTNET_DOCS, eol="dotnet"),
         Program("framework", ".NET Framework", dotnet="framework", proof=_DOTNET_DOCS,
                 eol="dotnetfx")),
        info="A PC can have several versions of .NET. The rule finds the PC if one of them is "
             "too old. For .NET Framework it looks only at the newest one."),
    Use("use-no-updates", "No recent Windows update",
        "The newest update on the host is older than the days you set.",
        "not-updated", _AMBER, "days", days=60, of="The newest update",
        asks=lambda days: _has("last_update", days=days)),
    Use("use-os-eol", "Operating system out of support",
        "Its maker no longer fixes it. Uses the end-of-life data of the platform.",
        "out-of-support", _RED, "eol"),
    Use("use-remote-control", "Remote control programs",
        "TeamViewer, RustDesk, Splashtop, VNC and others.", "remote-control", _RED,
        programs=REMOTE),
    Use("use-ai", "AI tools", "Copilot, GitHub Copilot and Cursor.", "ai-tool", _PURPLE,
        programs=AI, info=_ONE_USER + " Many AI tools are."),
    Use("use-games", "Games", "Steam, Epic Games, Minecraft and others.", "gaming", _PURPLE,
        programs=GAMES),
    Use("use-file-sharing", "File sharing and private cloud storage",
        "qBittorrent, Transmission, Dropbox and others.", "file-sharing", _AMBER,
        programs=SHARING),
    Use("use-private-vpn", "Private VPN", "Proton VPN, Mullvad, NordVPN and others.",
        "private-vpn", _AMBER, programs=VPN),
    Use("use-scanning", "Scanning and password tools",
        "Nmap, John the Ripper, hashcat and others.", "scan-tool", _AMBER, programs=SCANNING),
    Use("use-plain-login", "Logins without encryption", "Telnet or FTP is open.",
        "plain-login", _RED,
        programs=(_port("telnet", "Telnet, port 23", 23), _port("ftp", "FTP, port 21", 21))),
    Use("use-remote-desktop", "Remote desktop is open", "RDP or VNC answers on the network.",
        "remote-desktop", _AMBER, programs=(
            _port("rdp", "Remote Desktop, port 3389", 3389), _port("vnc", "VNC, port 5900", 5900))),
    Use("use-open-database", "Database is open", "A database answers on the network.",
        "open-database", _AMBER, programs=(
            _port("mssql", "SQL Server, port 1433", 1433),
            _port("oracle", "Oracle, port 1521", 1521),
            _port("mysql-port", "MySQL, port 3306", 3306),
            _port("postgresql-port", "PostgreSQL, port 5432", 5432),
            _port("redis-port", "Redis, port 6379", 6379),
            _port("elasticsearch", "Elasticsearch, port 9200", 9200),
            _port("memcached", "Memcached, port 11211", 11211),
            _port("mongodb-port", "MongoDB, port 27017", 27017))),
    Use("use-database-server", "Database server",
        "Has a database installed, or its port is open.", "database-server", _BLUE,
        programs=(*DATABASES, _port("open", "A database port is open", 1433, 1521, 3306, 5432,
                                    6379, 9200, 11211, 27017))),
    Use("use-web-server", "Web server", "IIS, Apache, nginx and others.", "web-server", _BLUE,
        programs=WEB, info=_ROLES_OF_SERVERS + "An open port 80 does not: printers and switches "
                                               "have one too."),
    Use("use-hypervisor", "Hypervisor or container host",
        "Hyper-V, Proxmox VE, libvirt, Docker or Podman.", "hypervisor", _BLUE, programs=(
            Program("hyper-v", "Hyper-V", roles=("Hyper-V",), proof=WEB[0].proof),
            Program("proxmox", "Proxmox VE", linux=("pve-manager",), proof="repo"),
            Program("libvirt", "KVM with libvirt",
                    linux=("libvirt-daemon-system", "libvirt-daemon-kvm"), proof="repo"),
            Program("docker", "Docker", linux=("docker-ce", "docker.io"), proof="repo"),
            Program("podman", "Podman", linux=("podman",), proof="repo"),
            Program("incus", "Incus", linux=("incus",), proof="repo"),
            Program("virtualbox", "VirtualBox",
                    ("Oracle VM VirtualBox *", "Oracle VirtualBox *"), ("virtualbox",),
                    proof="winget:Oracle.VirtualBox"))),
    Use("use-domain-controller", "Domain controller",
        "Has the Windows role for it. Where that wasn't read: Kerberos, LDAP and SMB are open.",
        "domain-controller", _BLUE, programs=(
            Program("ad-ds", "Active Directory Domain Services",
                    roles=("Active Directory Domain Services",), else_ports=(88, 389, 445),
                    proof="docs:https://learn.microsoft.com/troubleshoot/windows-server/"
                          "networking/service-overview-and-network-port-requirements"),)),
    Use("use-industrial", "Industrial device",
        "Modbus, S7, EtherNet/IP, DNP3 or OPC UA answers.", "industrial", _GREEN, programs=(
            _port("modbus", "Modbus, port 502", 502), _port("s7", "S7, port 102", 102),
            _port("ethernet-ip", "EtherNet/IP, port 44818", 44818),
            _port("dnp3", "DNP3, port 20000", 20000), _port("opc-ua", "OPC UA, port 4840", 4840)),
        info="These ports are not in a scan by default. Add them to a discovery profile."),
    Use("use-pc-on-server", "PC programs on a server",
        "Remote control, games, AI tools or file sharing.", "not-for-servers", _RED,
        place="servers", programs=(
            _together("remote", "Remote control programs", REMOTE),
            _together("ai", "AI tools", AI), _together("games", "Games", GAMES),
            _together("sharing", "File sharing and private cloud storage", SHARING))),
    Use("use-remote-scada", "Remote control on a SCADA machine",
        "The same programs, only on your SCADA machines.", "scada-remote-control", _RED,
        place="scada", programs=REMOTE),
    Use("use-server-on-pc", "Server program on a PC", "A database, web, DNS or DHCP server.",
        "server-on-pc", _AMBER, place="pcs", programs=(
            _together("databases", "Databases", DATABASES), _together("web", "Web servers", WEB),
            _together("dns-dhcp", "DNS and DHCP servers", DNS_DHCP))),
    Use("use-missing", "A program you need is missing",
        "Such as your backup or monitoring agent.", "program-missing", _AMBER, "missing"),
)
BY_KEY = {u.key: u for u in USES}
