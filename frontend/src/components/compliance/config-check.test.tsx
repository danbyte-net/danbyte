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
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ApiError } from "@/lib/api"
import type { ConfigFound } from "@/lib/api"
import { RuleResult } from "@/components/columns/compliance-columns"

import { ruleSummary } from "./compliance-shared"
import { ConfigCheckFields, TryOnDevice, configFields } from "./config-check"
import { ConfigState, FoundLines, asConfig } from "./config-lines"
import { namesPlatform, suits, withoutEmptyPlatform } from "./rule-form"

const api = vi.hoisted(() => vi.fn())
const copied = vi.hoisted(() => vi.fn(async () => true))
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<object>()), api }))
vi.mock("@/lib/clipboard", () => ({ copyWithToast: copied }))
vi.mock("@/components/device-picker", () => ({
  DevicePicker: ({ value }: { value: string | null }) => (
    <span data-testid="device">{value ?? "none"}</span>
  ),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  Link: ({ children }: { children: ReactNode }) => <a>{children}</a>,
}))

const FOUND: ConfigFound = {
  state: "failed",
  detail: "2 lines missing, 1 line not allowed",
  source: "oxidized",
  config_at: "2026-12-29T07:12:00Z",
  missing: [
    { in: ["interface Gi1/0/7"], line: "spanning-tree portfast" },
    { in: ["interface Gi1/0/7"], line: "storm-control broadcast level 1" },
  ],
  missing_count: 2,
  extra: [{ in: [], line: "ip http server", n: 412 }],
  extra_count: 1,
  absent: [],
  blocks: null,
  present: [{ in: [], line: "ntp server 192.0.2.1", n: 3 }],
  present_count: 1,
  in_scope: true,
}

const wrap = (ui: ReactNode) =>
  render(
    <QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>
  )

beforeEach(() => {
  api.mockReset()
  copied.mockClear()
})
afterEach(cleanup)

describe("the lines", () => {
  it("writes a parent once above its own", () => {
    expect(asConfig(FOUND.missing).map((r) => r.text)).toEqual([
      "interface Gi1/0/7",
      " spanning-tree portfast",
      " storm-control broadcast level 1",
    ])
  })

  it("goes on under a line that was just written", () => {
    expect(
      asConfig([
        { in: [], line: "a" },
        { in: ["a"], line: "b" },
        { in: ["a", "c"], line: "d" },
        { in: [], line: "e" },
      ]).map((r) => r.text)
    ).toEqual(["a", " b", " c", "  d", "e"])
  })

  it("copies what is missing, with the line it stands under", () => {
    wrap(<FoundLines found={FOUND} />)
    fireEvent.click(screen.getByRole("button", { name: "Copy missing lines" }))
    expect(copied).toHaveBeenCalledWith(
      "interface Gi1/0/7\n spanning-tree portfast\n storm-control broadcast level 1\n",
      "Copied"
    )
    expect(api).not.toHaveBeenCalled()
  })

  it("says when it copies only some", () => {
    wrap(<FoundLines found={{ ...FOUND, missing_count: 40 }} />)
    expect(screen.getByRole("button").textContent).toBe("Copy these 2 lines")
    expect(screen.getByText("and 38 more")).toBeTruthy()
  })

  it("has no copy for patterns", () => {
    wrap(<FoundLines found={FOUND} patterns />)
    expect(screen.queryByRole("button")).toBeNull()
  })
})

describe("the result", () => {
  it("never reads not known as passed", () => {
    render(<ConfigState state="unknown" />)
    expect(screen.getByText("Not known")).toBeTruthy()
    expect(screen.queryByText("Passed")).toBeNull()
  })

  it("is not known on the rule too", () => {
    render(
      <RuleResult
        rule={{
          id: "r",
          severity: "warning",
          object_type: "device",
          violations: 0,
          unknown: 12,
          check_type: "config",
        }}
      />
    )
    expect(screen.getByText("12 not known")).toBeTruthy()
    expect(screen.queryByText("OK")).toBeNull()
  })
})

describe("the fields", () => {
  it("keeps blocks and patterns away until they are wanted", () => {
    const set = vi.fn()
    render(
      <ConfigCheckFields value={configFields()} onChange={set} errors={{}} />
    )
    expect(screen.getByLabelText("Must have these lines")).toBeTruthy()
    expect(screen.queryByText("Look in")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Blocks and patterns" }))
    expect(screen.getByText("Look in")).toBeTruthy()
    expect(screen.getByText("Lines are patterns")).toBeTruthy()
    expect(screen.queryByText("Blocks that start with")).toBeNull()
  })

  it("shows them on a rule that has them", () => {
    render(
      <ConfigCheckFields
        value={configFields({ config_block: "interface *" })}
        onChange={() => {}}
        errors={{}}
      />
    )
    expect(screen.getByDisplayValue("interface *")).toBeTruthy()
  })

  it("suits devices and virtual machines", () => {
    expect(suits("config", ["device", "virtualmachine"])).toBe(true)
    expect(suits("config", ["prefix"])).toBe(false)
  })

  it("knows when no platform is chosen", () => {
    const platform = {
      kind: "cmp" as const,
      field: "platform",
      cmp: "in" as const,
      values: ["p"],
    }
    expect(namesPlatform(null)).toBe(false)
    expect(namesPlatform({ ...platform, field: "role" })).toBe(false)
    expect(namesPlatform({ kind: "group", op: "and", terms: [platform] })).toBe(
      true
    )
  })

  it("doesn't ask for a platform that nobody picked", () => {
    const row = (field: string, values: string[]) => ({
      kind: "rule" as const,
      id: 1,
      field,
      cmp: "in" as const,
      value: "",
      values,
    })
    const tree = {
      kind: "group" as const,
      id: 0,
      op: "and" as const,
      items: [row("platform", []), row("platform", ["p"]), row("role", [])],
    }
    expect(withoutEmptyPlatform(tree).items).toEqual(tree.items.slice(1))
  })

  it("is put in words", () => {
    const rule = {
      check_type: "config",
      field: "",
      pattern: "",
      tag: "",
      cf_key: "",
    }
    expect(
      ruleSummary({ ...rule, config_has: "a\n\nb\n", config_has_not: "c" })
    ).toBe("configuration must have 2 lines, must not have 1 line")
    expect(
      ruleSummary({ ...rule, config_has: "a", config_block: "interface *" })
    ).toBe("each interface * must have 1 line")
  })
})

describe("trying it", () => {
  const body = { check_type: "config", config_has: "x", config_has_not: "" }
  const form = (b = body, onProblem = vi.fn()) => (
    <TryOnDevice
      body={b}
      types={["device"]}
      first={{ device: "d1" }}
      onProblem={onProblem}
    />
  )

  it("starts with the first in scope and shows the lines", async () => {
    api.mockResolvedValue(FOUND)
    wrap(form())
    expect(screen.getByTestId("device").textContent).toBe("d1")
    fireEvent.click(screen.getByRole("button", { name: "Try" }))
    await screen.findByText("Failed")
    const [path, init] = api.mock.calls[0] as [string, RequestInit]
    expect(path).toBe("/api/compliance-rules/try-config/")
    expect(JSON.parse(init.body as string)).toEqual({
      rule: body,
      object_type: "device",
      object_id: "d1",
    })
    for (const title of ["Missing", "Not allowed", "Found"])
      expect(screen.getByText(title)).toBeTruthy()
    expect(screen.getByText("412")).toBeTruthy()
    expect(screen.getByRole("status").textContent).toContain("Oxidized,")
  })

  it("has no old answer beside a changed rule", async () => {
    api.mockResolvedValue(FOUND)
    const qc = new QueryClient()
    const at = (b: typeof body) => (
      <QueryClientProvider client={qc}>{form(b)}</QueryClientProvider>
    )
    const { rerender } = render(at(body))
    fireEvent.click(screen.getByRole("button", { name: "Try" }))
    await screen.findByText("Failed")
    rerender(at({ ...body, config_has: "y" }))
    expect(screen.queryByText("Failed")).toBeNull()
  })

  it("hands a problem of the rule to its fields", async () => {
    const said = vi.fn()
    api.mockRejectedValue(new ApiError(400, { config_has: ["Line 1"] }))
    wrap(form(body, said))
    fireEvent.click(screen.getByRole("button", { name: "Try" }))
    await waitFor(() => expect(said).toHaveBeenCalled())
  })

  it("needs a line", () => {
    wrap(form({ ...body, config_has: " " }))
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "Try" }).disabled
    ).toBe(true)
  })
})
