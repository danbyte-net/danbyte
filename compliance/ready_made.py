"""Ready-made rules (#616): common programs and open ports, to pick from.

Nothing here is ever added by itself. Who picks an entry gets an ordinary tag rule, and
with *Not allowed* a compliance rule beside it, to change as they like.

**A name is only here with a source.** ``source`` says where it was found:

* ``winget:Id`` - the manifest in github.com/microsoft/winget-pkgs. It gives the name in
  Windows' own list (``DisplayName``) where a packager wrote it down: ``sure``. Else only
  the package name, which should be the same and sometimes is not: not ``sure``.
* ``installer:url`` - the program's own installer, in its public source code.
* ``read`` - read by Danbyte on a Windows PC.
* ``debian`` - the package lists of Debian and Ubuntu.
* ``iana`` - the port list of IANA.

Names are whole names. ``*`` stands only where a version follows, and a publisher where
the name is an everyday word. ``compliance.tests_ready_made`` checks every entry against
names that look alike; ``scripts/ready_made_names.py`` refreshes those.
"""
from __future__ import annotations

from dataclasses import dataclass

#: ``(key, label, tag)``
GROUPS = (
    ("remote", "Remote access", "remote-access"),
    ("ai", "AI tools", "ai-tools"),
    ("games", "Games", "gaming"),
    ("sharing", "File sharing", "file-sharing"),
    ("cloud", "Cloud storage", "cloud-storage"),
    ("vpn", "VPN", "vpn"),
    ("nettools", "Network tools", "network-tools"),
    ("database", "Databases", "database"),
    ("web", "Web servers", "web-server"),
    ("infra", "Mail, DNS and DHCP", "network-service"),
    ("virtual", "Virtual machines and containers", "virtualization"),
    ("monitoring", "Monitoring agents", "monitoring-agent"),
    ("backup", "Backup", "backup"),
    ("old", "Out of support", "out-of-support"),
    ("ports", "Open ports", "open-port"),
)
TAG = {key: tag for key, _label, tag in GROUPS}


@dataclass(frozen=True)
class Entry:
    key: str
    group: str
    name: str
    #: Names in Windows' list of programs, and of Linux packages.
    windows: tuple[str, ...] = ()
    linux: tuple[str, ...] = ()
    #: Only for ``windows``, where the name alone could be something else.
    publisher: str = ""
    port: int | None = None
    source: str = ""
    #: The Windows name was seen in Windows' own list, not only derived.
    sure: bool = True
    #: Often installed for one user only: Danbyte doesn't see it then.
    one_user: bool = False

    @property
    def tag(self) -> str:
        return TAG[self.group]

    def condition(self) -> dict:
        """What a rule made from it looks for."""
        def has(field, **match):
            return {"kind": "has", "field": field, "negated": False, "match": match}

        if self.port:
            return has("port", ports=[self.port], protocol="tcp")
        if self.windows and self.publisher:
            on_windows = has("package", names=list(self.windows), publisher=self.publisher)
            if not self.linux:
                return on_windows
            return {"kind": "group", "op": "or",
                    "terms": [on_windows, has("package", names=list(self.linux))]}
        return has("package", names=[*self.windows, *self.linux])


def _w(package: str) -> str:
    return f"winget:{package}"


def _likely(key, group, name, windows, package, linux=(), publisher="", one_user=False):
    return Entry(key, group, name, windows, linux, publisher, source=_w(package), sure=False,
                 one_user=one_user)


def _linux(key, group, name, *packages):
    return Entry(key, group, name, linux=packages, source="debian")


def _port(key, name, port):
    return Entry(key, "ports", name, port=port, source="iana")


ENTRIES: tuple[Entry, ...] = (
    # ── Remote access ──
    _likely("teamviewer", "remote", "TeamViewer", ("TeamViewer", "TeamViewer Host"),
            "TeamViewer.TeamViewer"),
    _likely("anydesk", "remote", "AnyDesk", ("AnyDesk",), "AnyDesk.AnyDesk"),
    Entry("rustdesk", "remote", "RustDesk", ("RustDesk",), ("rustdesk",),
          source="installer:https://github.com/rustdesk/rustdesk/blob/master/src/platform/"
                 "windows.rs"),
    _likely("splashtop", "remote", "Splashtop", ("Splashtop Streamer", "Splashtop Business"),
            "Splashtop.SplashtopStreamer"),
    Entry("realvnc", "remote", "RealVNC",
          ("RealVNC Server *", "VNC Server *", "RealVNC Viewer *", "VNC Viewer *"),
          source=_w("RealVNC.VNCServer")),
    _likely("tightvnc", "remote", "TightVNC", ("TightVNC",), "GlavSoft.TightVNC",
            linux=("tightvncserver",)),
    _likely("ultravnc", "remote", "UltraVNC", ("UltraVNC",), "uvncbvba.UltraVNC"),
    _likely("tigervnc", "remote", "TigerVNC", ("TigerVNC",), "TigerVNC.TigerVNC",
            linux=("tigervnc-standalone-server",)),
    Entry("parsec", "remote", "Parsec", ("Parsec",), publisher="Parsec",
          source=_w("Parsec.Parsec")),
    _likely("nomachine", "remote", "NoMachine", ("NoMachine",), "NoMachine.NoMachine"),
    _likely("chrome-remote-desktop", "remote", "Chrome Remote Desktop",
            ("Chrome Remote Desktop Host",), "Google.ChromeRemoteDesktopHost"),
    _likely("supremo", "remote", "Supremo", ("Supremo",), "Nanosystems.Supremo",
            publisher="Nanosystems"),
    Entry("hoptodesk", "remote", "HopToDesk", ("HopToDesk",), source=_w("HopToDesk.HopToDesk")),
    _likely("hamachi", "remote", "Hamachi", ("Hamachi",), "LogMeIn.Hamachi"),
    _linux("xrdp", "remote", "xrdp", "xrdp"),
    _linux("x11vnc", "remote", "x11vnc", "x11vnc"),
    # ── AI tools ──
    Entry("copilot", "ai", "Microsoft Copilot", ("Copilot", "Microsoft Copilot"),
          publisher="Microsoft", source="read"),
    Entry("github-copilot", "ai", "GitHub Copilot", ("GitHub Copilot CLI", "GitHub Copilot"),
          source="read"),
    Entry("ollama", "ai", "Ollama", ("Ollama version *", "Ollama"),
          source="installer:https://github.com/ollama/ollama/blob/main/app/ollama.iss",
          one_user=True),
    _likely("lm-studio", "ai", "LM Studio", ("LM Studio",), "ElementLabs.LMStudio",
            one_user=True),
    _likely("cursor", "ai", "Cursor", ("Cursor",), "Anysphere.Cursor", publisher="Anysphere",
            one_user=True),
    _likely("claude", "ai", "Claude", ("Claude",), "Anthropic.Claude", publisher="Anthropic",
            one_user=True),
    _likely("gpt4all", "ai", "GPT4All", ("GPT4All",), "nomic.gpt4all"),
    # ── Games ──
    Entry("steam", "games", "Steam", ("Steam",), ("steam", "steam-installer"), source="read"),
    _likely("epic-games", "games", "Epic Games", ("Epic Games Launcher",),
            "EpicGames.EpicGamesLauncher"),
    _likely("gog-galaxy", "games", "GOG Galaxy", ("GOG GALAXY",), "GOG.Galaxy"),
    _likely("ea-app", "games", "EA app", ("EA app",), "ElectronicArts.EADesktop",
            publisher="Electronic Arts"),
    _likely("ubisoft-connect", "games", "Ubisoft Connect", ("Ubisoft Connect",),
            "Ubisoft.Connect"),
    _likely("minecraft", "games", "Minecraft Launcher", ("Minecraft Launcher",),
            "Mojang.MinecraftLauncher"),
    _likely("geforce-now", "games", "GeForce NOW", ("NVIDIA GeForce NOW",),
            "Nvidia.GeForceNow", one_user=True),
    _linux("lutris", "games", "Lutris", "lutris"),
    # ── File sharing ──
    Entry("qbittorrent", "sharing", "qBittorrent", ("qBittorrent",),
          ("qbittorrent", "qbittorrent-nox"),
          source="installer:https://github.com/qbittorrent/qBittorrent/blob/master/dist/"
                 "windows/installer.nsh"),
    Entry("transmission", "sharing", "Transmission", ("Transmission 3.*", "Transmission 4.*"),
          ("transmission-gtk", "transmission-qt", "transmission-daemon"), source=_w("Transmission.Transmission")),
    Entry("deluge", "sharing", "Deluge", ("Deluge 1.*", "Deluge 2.*"), ("deluge", "deluged"),
          source=_w("DelugeTeam.Deluge")),
    _likely("biglybt", "sharing", "BiglyBT", ("BiglyBT",), "BiglySoftware.BiglyBT"),
    _likely("soulseek", "sharing", "Soulseek", ("SoulseekQt",), "Soulseek.SoulseekQt"),
    _likely("emule", "sharing", "eMule", ("eMule",), "eMule.eMule", linux=("amule",)),
    _likely("frostwire", "sharing", "FrostWire", ("FrostWire",), "FrostWire.FrostWire"),
    _linux("ktorrent", "sharing", "KTorrent", "ktorrent"),
    _linux("rtorrent", "sharing", "rTorrent", "rtorrent"),
    # ── Cloud storage ──
    _likely("dropbox", "cloud", "Dropbox", ("Dropbox",), "Dropbox.Dropbox"),
    _likely("google-drive", "cloud", "Google Drive", ("Google Drive",), "Google.GoogleDrive"),
    _likely("box", "cloud", "Box", ("Box",), "Box.Box", publisher="Box"),
    _likely("nextcloud", "cloud", "Nextcloud", ("Nextcloud",), "Nextcloud.NextcloudDesktop",
            linux=("nextcloud-desktop",)),
    _likely("owncloud", "cloud", "ownCloud", ("ownCloud",), "ownCloud.ownCloudDesktop",
            linux=("owncloud-client",)),
    _likely("mega", "cloud", "MEGA", ("MEGAsync",), "Mega.MEGASync"),
    _likely("pcloud", "cloud", "pCloud", ("pCloud Drive",), "pCloudAG.pCloudDrive"),
    _linux("syncthing", "cloud", "Syncthing", "syncthing"),
    _linux("rclone", "cloud", "rclone", "rclone"),
    # ── VPN ──
    Entry("openvpn", "vpn", "OpenVPN", ("OpenVPN 2.*", "OpenVPN Connect"), ("openvpn",),
          source=_w("OpenVPNTechnologies.OpenVPN")),
    _likely("wireguard", "vpn", "WireGuard", ("WireGuard",), "WireGuard.WireGuard",
            linux=("wireguard-tools",)),
    _likely("tailscale", "vpn", "Tailscale", ("Tailscale",), "Tailscale.Tailscale"),
    _likely("zerotier", "vpn", "ZeroTier", ("ZeroTier One",), "ZeroTier.ZeroTierOne"),
    _likely("nordvpn", "vpn", "NordVPN", ("NordVPN",), "NordSecurity.NordVPN"),
    _likely("expressvpn", "vpn", "ExpressVPN", ("ExpressVPN",), "ExpressVPN.ExpressVPN"),
    _likely("surfshark", "vpn", "Surfshark", ("Surfshark",), "Surfshark.Surfshark"),
    Entry("proton-vpn", "vpn", "Proton VPN", ("Proton VPN",), source=_w("Proton.ProtonVPN")),
    Entry("mullvad", "vpn", "Mullvad VPN", ("Mullvad VPN 20*",),
          source=_w("MullvadVPN.MullvadVPN")),
    Entry("netbird", "vpn", "NetBird", ("NetBird",), source=_w("Netbird.Netbird")),
    _likely("tor", "vpn", "Tor", ("Tor Browser",), "TorProject.TorBrowser",
            linux=("tor", "torbrowser-launcher"), one_user=True),
    _linux("strongswan", "vpn", "strongSwan", "strongswan"),
    # ── Network tools ──
    Entry("wireshark", "nettools", "Wireshark", ("Wireshark *",), ("wireshark", "tshark"),
          source="installer:https://github.com/wireshark/wireshark/blob/master/packaging/nsis/"
                 "wireshark-common.nsh"),
    Entry("nmap", "nettools", "Nmap", ("Nmap *",), ("nmap", "zenmap"), publisher="Nmap",
          source="installer:https://github.com/nmap/nmap/blob/master/mswin32/nsis/Nmap.nsi"),
    Entry("putty", "nettools", "PuTTY", ("PuTTY release *",), ("putty",),
          source=_w("PuTTY.PuTTY")),
    _likely("advanced-ip-scanner", "nettools", "Advanced IP Scanner",
            ("Advanced IP Scanner",), "Famatech.AdvancedIPScanner"),
    _likely("angry-ip-scanner", "nettools", "Angry IP Scanner", ("Angry IP Scanner",),
            "angryziber.AngryIPScanner"),
    _likely("softperfect-scanner", "nettools", "SoftPerfect Network Scanner",
            ("SoftPerfect Network Scanner",), "SoftPerfect.NetworkScanner"),
    _linux("john", "nettools", "John the Ripper", "john"),
    _linux("hashcat", "nettools", "hashcat", "hashcat"),
    _linux("aircrack", "nettools", "Aircrack-ng", "aircrack-ng"),
    _linux("sqlmap", "nettools", "sqlmap", "sqlmap"),
    _linux("masscan", "nettools", "masscan", "masscan"),
    # ── Databases ──
    _likely("postgresql", "database", "PostgreSQL", ("PostgreSQL 1*",),
            "PostgreSQL.PostgreSQL.16", publisher="PostgreSQL",
            linux=("postgresql-16", "postgresql-17")),
    Entry("mysql", "database", "MySQL", ("MySQL Server *",), ("mysql-server-8.0",),
          source=_w("Oracle.MySQL")),
    Entry("mariadb", "database", "MariaDB", ("MariaDB 1*",), ("mariadb-server",),
          source=_w("MariaDB.Server")),
    Entry("mongodb", "database", "MongoDB", ("MongoDB * SSL (64 bit)",),
          source=_w("MongoDB.Server")),
    _linux("redis", "database", "Redis or Valkey", "redis-server", "valkey-server"),
    # ── Web servers ──
    _likely("xampp", "web", "XAMPP", ("XAMPP", "XAMPP 8.*"), "ApacheFriends.Xampp.8.2"),
    _linux("apache", "web", "Apache", "apache2"),
    _linux("nginx", "web", "nginx", "nginx"),
    _linux("lighttpd", "web", "lighttpd", "lighttpd"),
    _linux("haproxy", "web", "HAProxy", "haproxy"),
    _linux("squid", "web", "Squid", "squid"),
    _linux("tomcat", "web", "Tomcat", "tomcat10", "tomcat11"),
    # ── Mail, DNS and DHCP ──
    _linux("bind", "infra", "BIND", "bind9"),
    _linux("dhcp", "infra", "DHCP server", "isc-dhcp-server", "kea-dhcp4-server"),
    _linux("postfix", "infra", "Postfix", "postfix"),
    _linux("dovecot", "infra", "Dovecot", "dovecot-core"),
    _linux("samba", "infra", "Samba", "samba"),
    _linux("openldap", "infra", "OpenLDAP", "slapd"),
    _linux("mosquitto", "infra", "Mosquitto MQTT", "mosquitto"),
    # ── Virtual machines and containers ──
    Entry("virtualbox", "virtual", "VirtualBox",
          ("Oracle VM VirtualBox *", "Oracle VirtualBox *"), ("virtualbox",),
          source=_w("Oracle.VirtualBox")),
    _likely("docker", "virtual", "Docker", ("Docker Desktop",), "Docker.DockerDesktop",
            linux=("docker.io",)),
    _likely("podman", "virtual", "Podman", ("Podman", "Podman Desktop"), "RedHat.Podman",
            linux=("podman",)),
    _likely("multipass", "virtual", "Multipass", ("Multipass",), "Canonical.Multipass"),
    _linux("libvirt", "virtual", "KVM and libvirt", "libvirt-daemon-system"),
    # ── Monitoring agents ──
    _likely("zabbix-agent", "monitoring", "Zabbix agent", ("Zabbix Agent *",),
            "Zabbix.Agent.2", linux=("zabbix-agent", "zabbix-agent2")),
    _likely("wazuh-agent", "monitoring", "Wazuh agent", ("Wazuh Agent",), "Wazuh.WazuhAgent"),
    _likely("datadog-agent", "monitoring", "Datadog agent", ("Datadog Agent",),
            "Datadog.Agent"),
    _likely("splunk-forwarder", "monitoring", "Splunk forwarder", ("UniversalForwarder",),
            "Splunk.UniversalForwarder"),
    Entry("winlogbeat", "monitoring", "Winlogbeat", ("Beats winlogbeat *",),
          source=_w("Elastic.Winlogbeat")),
    _linux("node-exporter", "monitoring", "Prometheus node exporter",
           "prometheus-node-exporter"),
    _linux("nrpe", "monitoring", "Nagios NRPE", "nagios-nrpe-server"),
    _linux("net-snmp", "monitoring", "SNMP daemon", "snmpd"),
    # ── Backup ──
    _likely("veeam-agent", "backup", "Veeam Agent", ("Veeam Agent for Microsoft Windows",),
            "Veeam.VeeamAgent"),
    Entry("urbackup", "backup", "UrBackup", ("UrBackup (remove only)",),
          source=_w("UrBackup.UrBackup.Client")),
    _likely("duplicati", "backup", "Duplicati", ("Duplicati", "Duplicati 2"),
            "Duplicati.Duplicati"),
    _linux("borg", "backup", "BorgBackup", "borgbackup"),
    _linux("restic", "backup", "restic", "restic"),
    _linux("bacula", "backup", "Bacula client", "bacula-fd"),
    # ── Out of support ──
    # Ended 2020-01-01: https://www.python.org/doc/sunset-python-2/
    Entry("python2", "old", "Python 2.7", ("Python 2.7.*",),
          source="installer:https://github.com/python/cpython/blob/2.7/Tools/msi/msi.py"),
    # ── Open ports ──
    _port("telnet", "Telnet", 23),
    _port("ftp", "FTP", 21),
    _port("rdp", "Remote Desktop", 3389),
    _port("vnc", "VNC", 5900),
    _port("mssql", "Microsoft SQL Server", 1433),
    _port("mysql-port", "MySQL port", 3306),
    _port("postgresql-port", "PostgreSQL port", 5432),
    _port("mongodb-port", "MongoDB port", 27017),
    _port("redis-port", "Redis port", 6379),
    _port("memcached-port", "Memcached port", 11211),
    _port("docker-port", "Docker API without TLS", 2375),
    _port("mqtt-port", "MQTT without TLS", 1883),
    _port("ldap-port", "LDAP without TLS", 389),
)
BY_KEY = {e.key: e for e in ENTRIES}
