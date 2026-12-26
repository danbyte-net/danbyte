// @vitest-environment jsdom
import type { ReactNode } from "react"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { CompliancePackRule, CompliancePlace } from "@/lib/api"

import { RulePackStart, canPick, defaultPicks, openPlaces } from "./rule-pack"
import { answered, answers } from "./what-is-what"

const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<object>()), api }))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: {}, canDo: () => true }),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  Link: ({ children }: { children: ReactNode }) => <a>{children}</a>,
}))
vi.mock("@/components/filter-expression", async (orig) => ({
  ...(await orig<object>()),
  RefPills: ({ values }: { values: string[] }) => <i>{values.join(",")}</i>,
}))

afterEach(() => {
  cleanup()
  api.mockReset()
})

const place = (
  key: string,
  patch: Partial<CompliancePlace> = {}
): CompliancePlace => ({
  key,
  name: key,
  about: "",
  ref: { model: "devicerole", api: "", badge: "color", noun: "device role" },
  ask: true,
  can_lack: true,
  state: "guess",
  ids: ["r1"],
  refs: {},
  count: { n: 24, of: "device" },
  rules: [],
  ...patch,
})

const uplinks: CompliancePackRule = {
  key: "switch-uplinks",
  name: "Access switches have two uplinks",
  description: "",
  severity: "warning",
  object_types: ["device"],
  object_type_label: "Device",
  state: "new",
  suggested: false,
  rule_id: null,
  update: null,
  in_scope: null,
  failing: null,
  not_checked: null,
  error: "No access switch role",
  needs: ["access", "core"],
  places: ["access", "core"],
}

describe("what is what", () => {
  it("sends a guess that was shown, and nothing that is kept already", () => {
    const places = [
      place("access"),
      place("core", { state: "chosen" }),
      place("active", { ask: false }),
      place("empty", { state: "missing", ids: [] }),
    ]
    expect(answers(places, {})).toEqual({
      access: { ids: ["r1"], none: false },
    })
    expect(
      answers(places, {
        core: { ids: ["r2"], none: false },
        empty: { ids: [], none: true },
      })
    ).toEqual({
      access: { ids: ["r1"], none: false },
      core: { ids: ["r2"], none: false },
      empty: { ids: [], none: true },
    })
    expect(answered(places, {})).toBe(false)
    expect(answered(places, { empty: { ids: [], none: true } })).toBe(true)
  })

  it("asks only for the rules that are ticked", () => {
    expect(canPick(uplinks)).toBe(true)
    expect(canPick({ ...uplinks, needs: [] })).toBe(false)
    expect(defaultPicks([uplinks]).size).toBe(0)
    expect(openPlaces([uplinks], new Set())).toEqual([])
    expect(openPlaces([uplinks], new Set([uplinks.key]))).toEqual([
      "access",
      "core",
    ])
  })

  it("goes from the rule to its roles and back to the list", async () => {
    let said = false
    const places = [place("access"), place("core"), place("active")]
    api.mockImplementation((url: string, init?: { body?: string }) => {
      if (url.includes("/places/")) {
        if (!init) return Promise.resolve({ places })
        const sent = JSON.parse(init.body!) as { dry_run: boolean }
        if (!sent.dry_run) said = true
        return Promise.resolve({ places, changes: [], clashes: {} })
      }
      return Promise.resolve({
        key: "data-quality",
        name: "Data quality",
        rules: [
          said
            ? { ...uplinks, needs: [], error: null, failing: 3, in_scope: 24 }
            : uplinks,
        ],
      })
    })
    render(
      <QueryClientProvider client={new QueryClient()}>
        <RulePackStart />
      </QueryClientProvider>
    )
    fireEvent.click(await screen.findByRole("button", { name: "Choose roles" }))
    expect(await screen.findByText("access")).toBeTruthy()
    // Only what this rule needs.
    expect(screen.queryByText("active")).toBeNull()
    expect(screen.getAllByText("Guessed by name")).toHaveLength(2)
    expect(screen.getAllByText("24 devices")).toHaveLength(2)
    fireEvent.click(screen.getByRole("button", { name: "Save" }))
    // Back on the list, with the rule ticked and counted.
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Add 1 rule" })).toBeTruthy()
    )
    expect(screen.getByText("3")).toBeTruthy()
    const saved = api.mock.calls
      .map(([, init]) => (init as { body?: string } | undefined)?.body)
      .filter((b) => b?.includes('"dry_run":false'))
    expect(saved).toHaveLength(1)
    expect(JSON.parse(saved[0]!)).toEqual({
      dry_run: false,
      places: {
        access: { ids: ["r1"], none: false },
        core: { ids: ["r1"], none: false },
      },
    })
  })
})
