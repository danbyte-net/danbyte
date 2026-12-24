"""The roles and features of Windows Server by their number (#616).

Windows gives their names in its own language, and the numbers are the same in all of
them. A rule holds the English name, and is matched by number where the table has it.

From Microsoft's list (learn.microsoft.com, "Win32_ServerFeature class", read
2026-12-24). Left out: roles that end before Windows Server 2012 R2, numbers the list
has for two things (297, 450), and .NET Framework, whose name changes with its version
under the same number. Those are matched by name.
"""
from __future__ import annotations

import re

#: Every Windows Server since 2012 has it: read by name, it tells the language.
STORAGE = "File and Storage Services"

ROLES: dict[int, str] = {
    2: "Web Server (IIS)", 5: "Fax Server", 6: "File and iSCSI Services",
    7: "Print and Document Services", 8: "Active Directory Federation Services",
    9: "Active Directory Lightweight Directory Services",
    10: "Active Directory Domain Services", 12: "DHCP Server", 13: "DNS Server",
    14: "Network Policy and Access Services", 16: "Active Directory Certificate Services",
    17: "Active Directory Rights Management Services", 18: "Remote Desktop Services",
    19: "Windows Deployment Services", 20: "Hyper-V", 33: "Failover Clustering",
    34: "Network Load Balancing", 38: "Wireless LAN Service", 40: "WINS Server",
    41: "Windows Process Activation Service", 42: "Remote Assistance",
    43: "Simple TCP/IP Services", 44: "Telnet Client", 45: "Telnet Server",
    47: "RPC over HTTP Proxy", 48: "SMTP Server", 49: "Message Queuing",
    51: "Windows Internal Database", 57: "Multipath I/O", 58: "TFTP Client",
    61: "BitLocker Drive Encryption", 63: "Internet Printing Client",
    67: "Remote Server Administration Tools", 69: "Group Policy Management",
    100: "Distributed File System", 101: "DFS Namespace", 102: "DFS Replication",
    104: "File Server Resource Manager (FSRM)", 130: "Remote Desktop Session Host",
    131: "Remote Desktop Licensing", 132: "Remote Desktop Gateway",
    133: "Remote Desktop Connection Broker", 134: "Remote Desktop Web Access",
    135: "Print Server", 140: "Web Server", 184: "FTP Server",
    200: "Certification Authority", 205: "Network Policy Server", 255: "File Server",
    316: "FTP Service", 322: "Remote Desktop Virtualization Host", 324: "BranchCache",
    338: "XPS Viewer", 340: "WoW64 Support", 404: "Windows Server Update Services",
    409: "IP Address Management (IPAM) Server", 417: "Windows PowerShell",
    431: "Server for NFS", 435: "iSCSI Target Server", 436: "Data Deduplication",
    438: "Client for NFS", 468: "Remote Access", 481: STORAGE, 482: "Storage Services",
    1003: "Microsoft Defender Antivirus",
}
#: Numbers of the same role in another release of Windows, or of its older name.
_ALSO = {"Windows Server Update Services": (21,), "File Server Resource Manager (FSRM)": (72,)}


def pattern(name: str) -> re.Pattern:
    """``Remote Desktop*``: ``*`` is any text, capitals make no difference."""
    return re.compile(".*".join(map(re.escape, re.split(r"\*+", name))), re.IGNORECASE)


def numbers(name: str) -> set[int]:
    """The numbers of the roles with this English name; none when it isn't known."""
    fits = pattern(name)
    return {n for number, english in ROLES.items() if fits.fullmatch(english)
            for n in (number, *_ALSO.get(english, ()))}
