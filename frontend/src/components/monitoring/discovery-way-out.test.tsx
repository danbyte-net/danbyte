// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import type { DiscoveryWhy } from "@/lib/api"
import { DiscoveryWayOut } from "@/components/monitoring/discovery-way-out"

const { me } = vi.hoisted(() => ({ me: { may: true } }))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ can: () => me.may, canDo: () => me.may, canManage: me.may }),
}))
vi.mock("@/lib/docs", () => ({ docsUrl: (page: string) => `/docs/${page}` }))
vi.mock("@/lib/datetime", () => ({
  useDateFormat: () => ({ formatDateTime: () => "noon" }),
}))
vi.mock("@tanstack/react-router", () => ({
  Link: ({
    to,
    hash,
    search,
    children,
  }: {
    to: string
    hash?: string
    search?: object
    children: React.ReactNode
  }) => (
    <a
      href={`${to}${search ? `?${new URLSearchParams({ ...search })}` : ""}${hash ? `#${hash}` : ""}`}
    >
      {children}
    </a>
  ),
}))
afterEach(cleanup)

const show = (why: DiscoveryWhy, may: boolean) => {
  me.may = may
  const { container } = render(
    <DiscoveryWayOut why={why} engine="Edge" prefixId="p1" />
  )
  const said = {
    text: container.textContent,
    links: [...container.querySelectorAll("a")].map((a) =>
      a.getAttribute("href")
    ),
    code: container.querySelector("code")?.textContent,
  }
  cleanup()
  return said
}

const ENGINES = "/monitoring-engines"
const cases: [DiscoveryWhy, string[], string][] = [
  [
    { code: "off" },
    ["/settings/monitoring#address-discovery"],
    "Ask your administrator to turn on address discovery.",
  ],
  [
    { code: "denied" },
    ["/monitoring/policies?scope=deny"],
    "Ask your administrator to change the deny subnet.",
  ],
  [
    { code: "outpost_down" },
    [ENGINES],
    "Ask your administrator to check the Outpost.",
  ],
  [
    { code: "outpost_ssh" },
    [ENGINES],
    "Ask your administrator to choose another Outpost for this prefix.",
  ],
  [
    { code: "outpost_old", release: "0.2" },
    [ENGINES],
    "Ask your administrator to update the Outpost.",
  ],
  [
    { code: "failing" },
    ["/jobs"],
    "Ask your administrator to look at the Jobs page.",
  ],
]

it.each(cases)("$code: links who can, sends others on", (why, links, ask) => {
  expect(show(why, true).links).toEqual(links)
  const other = show(why, false)
  expect(other.links).toEqual([])
  expect(other.text).toContain(ask)
})

it("sends a large prefix to its child prefixes, and to the limit if it is one", () => {
  const children = "/prefixes/$id?tab=children"
  const why: DiscoveryWhy = { code: "too_large", length: 16, limit: 22 }
  expect(show({ ...why, limit_is_set: true }, true).links).toEqual([
    "/settings/monitoring#address-discovery",
    children,
  ])
  expect(show({ ...why, limit_is_set: false }, true).links).toEqual([children])
  expect(show({ ...why, limit_is_set: true }, false).links).toEqual([children])
  expect(show({ code: "no_addresses" }, false).text).toContain(
    "Turn auto-discover off for this prefix."
  )
})

it("tells only an administrator of the installation what to run", () => {
  const restart = "systemctl --user restart danbyte-scheduler"
  const services = "/settings/updates#services"
  const off = show({ code: "job_off", restart, services: true }, true)
  expect(off.text).toContain("Remove discover from DANBYTE_SCHEDULER_OFF")
  expect(off.links).toEqual([
    "/docs/reference/settings/#periodic-jobs",
    services,
  ])
  expect(off.code).toBe(restart)
  const down = show({ code: "scheduler_down", restart, services: false }, true)
  expect(down.links).toEqual([
    "/docs/getting-started/run-the-server/#scheduler-not-running",
  ])
  // Tenant administrators can't: the server gives them no command.
  for (const [code, what] of [
    ["job_off", "turn on the discovery job"],
    ["scheduler_down", "start the scheduler"],
  ] as const) {
    const said = show({ code }, true)
    expect(said.links).toEqual([])
    expect(said.text).toContain(`Ask your administrator to ${what}.`)
    expect(said.text).not.toContain("DANBYTE_")
  }
})
