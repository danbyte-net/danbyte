import { describe, expect, it } from "vitest"

import type { NATRule } from "@/lib/api"
import { ipNatRows, wholeAddressRules } from "./ip-nat"

const rule = (over: Partial<NATRule> = {}) =>
  ({
    id: "r",
    kind: "static",
    protocol: "any",
    external_ports: "",
    internal_ports: "",
    status: { id: "s", name: "Active", slug: "active" },
    external_ip: { id: "o", ip_address: "203.0.113.9/32", dns_name: "" },
    internal_ip: { id: "i", ip_address: "10.0.0.4/24", dns_name: "" },
    ...over,
  }) as unknown as NATRule

describe("wholeAddressRules", () => {
  it("leaves out ports, UDP and rules that are off", () => {
    const off = { id: "s", name: "Disabled", slug: "disabled" }
    expect(
      wholeAddressRules([
        rule(),
        rule({ external_ports: "443" }),
        rule({ protocol: "udp" as NATRule["protocol"] }),
        rule({ status: off as NATRule["status"] }),
      ])
    ).toHaveLength(1)
    expect(wholeAddressRules([rule({ status: null })])).toHaveLength(1)
  })
})

describe("ipNatRows", () => {
  it("names the other side of the rule", () => {
    const seen = (rows: ReturnType<typeof ipNatRows>) =>
      rows.map((r) => [r.label, r.copy])
    expect(seen(ipNatRows([rule()], []))).toEqual([
      ["Translated to", "10.0.0.4"],
    ])
    expect(seen(ipNatRows([], [rule()]))).toEqual([
      ["Address outside", "203.0.113.9"],
    ])
    expect(ipNatRows([], [])).toEqual([])
  })
})
