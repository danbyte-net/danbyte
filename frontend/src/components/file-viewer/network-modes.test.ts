import { describe, expect, it } from "vitest"

import {
  highlightFromName,
  highlightLines,
  pickHighlight,
  sniffHighlight,
  tokenize,
} from "./highlight"
import type { BuiltinHighlight } from "./highlight"
import { sniffNetwork } from "./network-modes"

/** The style of the first token whose text is `text` on any line. */
function styleOf(
  lang: BuiltinHighlight,
  src: string,
  text: string
): string | undefined {
  for (const line of tokenize(lang, src))
    for (const [tok, style] of line) if (tok === text) return style
  return undefined
}

const CISCO = `!
hostname core-sw1
!
interface GigabitEthernet1/0/1
 description uplink to "dist" 10.9.9.9
 switchport mode trunk
 no shutdown
 ip address 10.0.0.1 255.255.255.0
 ipv6 address 2001:db8::1/64
!
banner motd ^C
Authorised use only 10.1.1.1
^C
router ospf 1
 network 10.0.0.0 0.0.0.255 area 0
end`

describe("cisco", () => {
  it("colours commands, interfaces, addresses and comments", () => {
    expect(styleOf("cisco", CISCO, "!")).toBe("comment")
    expect(styleOf("cisco", CISCO, "interface")).toBe("keyword")
    expect(styleOf("cisco", CISCO, "GigabitEthernet1/0/1")).toBe("typeName")
    expect(styleOf("cisco", CISCO, "10.0.0.1")).toBe("address")
    expect(styleOf("cisco", CISCO, "2001:db8::1/64")).toBe("address")
    expect(styleOf("cisco", CISCO, "no")).toBe("modifier")
    expect(styleOf("cisco", CISCO, "router")).toBe("keyword")
    expect(styleOf("cisco", CISCO, "1")).toBe("number")
  })
  it("reads a description and a banner as text", () => {
    expect(styleOf("cisco", CISCO, 'uplink to "dist" 10.9.9.9')).toBe("string")
    expect(styleOf("cisco", CISCO, "Authorised use only 10.1.1.1")).toBe(
      "string"
    )
    // After the banner closes, commands colour again.
    expect(styleOf("cisco", CISCO, "ospf")).toBeUndefined()
    expect(styleOf("cisco", CISCO, "network")).toBe("keyword")
  })
})

const JUNOS = `## Last commit: 2026-11-01 by admin
system {
    host-name edge-1; /* the edge
    router */
    name-server 9.9.9.9;
}
interfaces {
    ge-0/0/0 {
        unit 0 {
            family inet address 192.0.2.1/24;
        }
    }
    inactive: ae0;
}
set interfaces xe-0/0/1 description "to core"
delete protocols ospf`

describe("junos", () => {
  it("colours stanzas, braces, comments and set commands", () => {
    expect(styleOf("junos", JUNOS, "## Last commit: 2026-11-01 by admin")).toBe(
      "comment"
    )
    expect(styleOf("junos", JUNOS, "system")).toBe("propertyName")
    expect(styleOf("junos", JUNOS, "{")).toBe("bracket")
    expect(styleOf("junos", JUNOS, "/* the edge")).toBe("comment")
    expect(styleOf("junos", JUNOS, "router */")).toBe("comment")
    expect(styleOf("junos", JUNOS, "ge-0/0/0")).toBe("typeName")
    expect(styleOf("junos", JUNOS, "192.0.2.1/24")).toBe("address")
    expect(styleOf("junos", JUNOS, "inactive:")).toBe("modifier")
    expect(styleOf("junos", JUNOS, "set")).toBe("keyword")
    expect(styleOf("junos", JUNOS, "delete")).toBe("modifier")
    expect(styleOf("junos", JUNOS, '"to core"')).toBe("string")
  })
})

const FORTI = `#config-version=FGT60F-7.2.5
config system interface
    edit "port1"
        set ip 10.0.0.1 255.255.255.0
        set allowaccess ping https
        set status enable
    next
end
config vpn certificate local
    edit "c"
        set certificate "-----BEGIN CERTIFICATE-----
MIIB
-----END CERTIFICATE-----"
    next
end`

describe("fortios", () => {
  it("colours config blocks, set keys and values", () => {
    expect(styleOf("fortios", FORTI, "#config-version=FGT60F-7.2.5")).toBe(
      "comment"
    )
    expect(styleOf("fortios", FORTI, "config")).toBe("keyword")
    expect(styleOf("fortios", FORTI, "interface")).toBe("heading")
    expect(styleOf("fortios", FORTI, '"port1"')).toBe("string")
    expect(styleOf("fortios", FORTI, "ip")).toBe("propertyName")
    expect(styleOf("fortios", FORTI, "10.0.0.1")).toBe("address")
    expect(styleOf("fortios", FORTI, "enable")).toBe("bool")
    expect(styleOf("fortios", FORTI, "next")).toBe("keyword")
  })
  it("keeps a quoted value open across lines", () => {
    expect(styleOf("fortios", FORTI, "MIIB")).toBe("string")
  })
})

const ROS = `# 2026-11-01 by RouterOS 7.16
/interface bridge
add name=bridge1 comment="lan bridge"
/ip address
add address=192.168.88.1/24 interface=ether2 \\
    network=192.168.88.0
set [ find default-name=ether1 ] disabled=no`

describe("routeros", () => {
  it("colours paths, commands and key=value pairs", () => {
    expect(styleOf("routeros", ROS, "# 2026-11-01 by RouterOS 7.16")).toBe(
      "comment"
    )
    expect(styleOf("routeros", ROS, "/interface")).toBe("heading")
    expect(styleOf("routeros", ROS, "bridge")).toBe("heading")
    expect(styleOf("routeros", ROS, "add")).toBe("keyword")
    expect(styleOf("routeros", ROS, "name")).toBe("propertyName")
    expect(styleOf("routeros", ROS, "=")).toBe("operator")
    expect(styleOf("routeros", ROS, '"lan bridge"')).toBe("string")
    expect(styleOf("routeros", ROS, "192.168.88.1/24")).toBe("address")
    expect(styleOf("routeros", ROS, "ether2")).toBe("typeName")
    expect(styleOf("routeros", ROS, "\\")).toBe("operator")
    expect(styleOf("routeros", ROS, "[")).toBe("bracket")
    expect(styleOf("routeros", ROS, "no")).toBe("bool")
  })
})

const LANCOM = `(LANCOM 1793VA 10.80.0123)
[Setup]
# a comment
Name=branch-1
lang English
set /Setup/IP-Router/IP-Routing-Table 10.0.0.0 255.0.0.0 yes
flash yes`

describe("lancom", () => {
  it("colours headers, sections, keys, commands and paths", () => {
    expect(styleOf("lancom", LANCOM, "(LANCOM 1793VA 10.80.0123)")).toBe("meta")
    expect(styleOf("lancom", LANCOM, "[Setup]")).toBe("heading")
    expect(styleOf("lancom", LANCOM, "# a comment")).toBe("comment")
    expect(styleOf("lancom", LANCOM, "Name")).toBe("propertyName")
    expect(styleOf("lancom", LANCOM, "set")).toBe("keyword")
    expect(styleOf("lancom", LANCOM, "/Setup/IP-Router/IP-Routing-Table")).toBe(
      "heading"
    )
    expect(styleOf("lancom", LANCOM, "10.0.0.0")).toBe("address")
    expect(styleOf("lancom", LANCOM, "yes")).toBe("bool")
  })
})

describe("picking a network language", () => {
  it("sniffs each OS from its text", () => {
    expect(sniffNetwork(CISCO)).toBe("cisco")
    expect(sniffNetwork(JUNOS)).toBe("junos")
    expect(sniffNetwork("set system host-name r1\n")).toBe("junos")
    expect(sniffNetwork(FORTI)).toBe("fortios")
    expect(sniffNetwork("config firewall policy\n")).toBe("fortios")
    expect(sniffNetwork(ROS)).toBe("routeros")
    expect(sniffNetwork("/ip firewall filter\nadd chain=input\n")).toBe(
      "routeros"
    )
    expect(sniffNetwork(LANCOM)).toBe("lancom")
    expect(sniffNetwork("cd /Setup/TCP-IP\n")).toBe("lancom")
  })
  it("leaves other text alone", () => {
    expect(sniffNetwork("hostname r1")).toBeNull()
    // An FRR config stays the generic network mode.
    expect(
      sniffNetwork("frr version 9\ninterface eth0\n ip address 10.0.0.1/24")
    ).toBeNull()
    expect(sniffNetwork('{"a": 1}')).toBeNull()
  })
  it("goes by the file name first", () => {
    expect(highlightFromName("branch.lcf")).toBe("lancom")
    expect(highlightFromName("chr.rsc")).toBe("routeros")
    expect(highlightFromName("run.sh")).toBe("shell")
    expect(highlightFromName("Dockerfile")).toBe("dockerfile")
    expect(highlightFromName("site.conf")).toBeNull()
    expect(pickHighlight({ name: "sw1.cfg", text: CISCO })).toBe("cisco")
    expect(pickHighlight({ name: "fw.conf", text: FORTI })).toBe("fortios")
    expect(pickHighlight({ name: "a.json", text: CISCO })).toBe("json")
    expect(sniffHighlight(JUNOS)).toBe("junos")
  })
})

describe("highlightLines", () => {
  it("keeps every character, in runs", () => {
    const lines = highlightLines("cisco", CISCO)
    expect(lines.map((runs) => runs.map(([t]) => t).join(""))).toEqual(
      CISCO.split("\n")
    )
    expect(lines[3]).toContainEqual(["GigabitEthernet1/0/1", "typeName"])
  })
})
