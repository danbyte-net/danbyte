// @vitest-environment jsdom
import type { ReactNode } from "react"
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { NATRule } from "@/lib/api"
import type { HostAddress, HostAddresses } from "@/lib/host-addresses"
import { TooltipProvider } from "@/components/ui/tooltip"
import { natAddressRows } from "./nat-addresses"

vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  Link: ({
    to,
    params,
    children,
  }: {
    to: string
    params: { id: string }
    children?: ReactNode
  }) => <a href={to.replace("$id", params.id)}>{children}</a>,
}))

afterEach(cleanup)

const rule = (id: string) =>
  ({
    id,
    name: `rule ${id}`,
    internal_ip: { id: "in", ip_address: "10.77.1.4/24" },
  }) as unknown as NATRule

const nat = (id: string, address: string, isPublic: boolean): HostAddress => ({
  kind: "nat",
  id,
  address,
  public: isPublic,
  rule_id: `r-${id}`,
})

const DATA: HostAddresses = {
  addresses: [
    { ...nat("p", "10.77.1.4", false), kind: "primary", rule_id: null },
    nat("a", "203.0.113.10", true),
    nat("b", "203.0.113.11", true),
    nat("c", "192.168.9.9", false),
  ],
  nat_rules: [rule("r-a"), rule("r-b"), rule("r-c")],
}

describe("natAddressRows", () => {
  it("has a row for the public ones and one for the rest", () => {
    const rows = natAddressRows(DATA)
    expect(rows.map((r) => [r.label, r.copy])).toEqual([
      ["Public IP", undefined],
      ["External IP", "192.168.9.9"],
    ])
    render(<TooltipProvider>{rows[0].value}</TooltipProvider>)
    const links = screen.getAllByRole("link").map((a) => a.getAttribute("href"))
    expect(links).toEqual([
      "/ips/a",
      "/nat-rules/r-a",
      "/ips/b",
      "/nat-rules/r-b",
    ])
  })

  it("has the DNS name of the outside address below it", () => {
    const named = {
      ...rule("r-a"),
      external_ip: { id: "a", ip_address: "x", dns_name: "vm.example.com" },
    }
    const rows = natAddressRows({
      ...DATA,
      nat_rules: [named, rule("r-b"), rule("r-c")],
    })
    expect(rows.map((r) => r.label)).toEqual([
      "Public IP",
      "Public DNS name",
      "External IP",
    ])
    expect(rows[1].copy).toBe("vm.example.com")
  })

  it("has none without a rule", () => {
    expect(natAddressRows(undefined)).toEqual([])
    expect(
      natAddressRows({ addresses: DATA.addresses, nat_rules: [] })
    ).toEqual([])
  })
})
