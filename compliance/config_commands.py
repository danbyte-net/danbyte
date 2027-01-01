"""Commands that stand once at their place in a configuration (#464).

``transport input telnet ssh`` is there where ``transport input ssh`` must be: the same
command with another value. ``ntp server 192.0.2.9`` beside a missing ``ntp server
192.0.2.1`` isn't: a device can have both. The text alone doesn't tell the two kinds
apart, so the commands of the first kind are listed here. One that isn't on the list has
no counterpart, which is the safe side: the heading is marked then. Put a command here
only when a second one always replaces the first.

FortiOS needs no list: a ``set`` under ``config`` or ``edit`` always replaces.
"""
from __future__ import annotations

#: Cisco IOS and NX-OS, Arista EOS. ``<>`` is any one word, and nothing more may follow
#: then: ``mtu 9000`` is one, and ``mtu inside 1500``, which stands once per interface
#: name, isn't.
_LINES = """
access-class <> in
access-class <> out
bandwidth <>
bgp router-id <>
channel-group
clock timezone
delay <>
duplex <>
errdisable recovery interval <>
exec-timeout
hostname <>
idle-timeout <>
ip access-group <> in
ip access-group <> out
ip mtu <>
ip ospf cost <>
ip ospf network <>
ip ospf priority <>
ip ssh authentication-retries <>
ip ssh time-out <>
ip ssh version <>
ipv6 mtu <>
ipv6 traffic-filter <> in
ipv6 traffic-filter <> out
load-interval <>
logging buffered
logging console <>
logging facility <>
logging monitor <>
logging trap <>
login authentication <>
mtu <>
privilege level <>
router-id <>
security passwords min-length <>
service-policy input <>
service-policy output <>
session-limit <>
spanning-tree guard <>
spanning-tree link-type <>
spanning-tree mode <>
spanning-tree port type <>
speed
switchport access vlan <>
switchport mode
switchport trunk allowed vlan
switchport trunk native vlan <>
switchport voice vlan <>
transport input
transport output
transport preferred <>
vrf forwarding <>
vrf member <>
vtp domain <>
vtp mode <>
vtp version <>
"""

#: Junos statements with one value, by the word before it.
_JUNOS = frozenset(
    "autonomous-system connection-limit domain-name hold-time "
    "host-name idle-timeout interface-mode link-mode max-sessions-per-connection "
    "minimum-length mtu native-vlan-id port-mode preference rate-limit root-login "
    "router-id speed time-zone".split())

#: Such a line changes the one before it: neither says what is there.
_CHANGES = frozenset({"add", "remove", "except"})

#: ``{first word: [the words of a command]}``, the longest first.
_BY_WORD: dict[str, list[list[str]]] = {}
for _line in sorted(_LINES.split("\n"), key=len, reverse=True):
    if _line:
        _BY_WORD.setdefault(_line.split()[0], []).append(_line.split())


def command_of(line: str, above: str = "", *, junos: bool = False) -> tuple[str, str]:
    """``(what the line starts with, its command)``, or two empty ones when it isn't a
    command that stands once. ``above``: the line it is under."""
    words = line.split(" ")
    if junos:
        if len(words) < 4 or words[0] != "set" or words[-2] not in _JUNOS \
                or '"' in line:
            return "", ""
        start = " ".join(words[:-1])
        return start, start
    if words[0] == "set":
        if len(words) < 3 or above.split(" ")[0] not in ("config", "edit"):
            return "", ""
        start = " ".join(words[:2])
        return start, start
    for command in _BY_WORD.get(words[0], ()):
        fixed = command.index("<>") if "<>" in command else len(command)
        if fixed == len(command):
            fits = len(words) > len(command)
        else:
            fits = len(words) == len(command)
        if fits and all(want in ("<>", have)
                        for want, have in zip(command, words, strict=False)):
            return " ".join(command[:fixed]), " ".join(command)
    return "", ""


def changes(line: str) -> bool:
    """``switchport trunk allowed vlan add 7`` and the like."""
    return not _CHANGES.isdisjoint(line.split(" "))
