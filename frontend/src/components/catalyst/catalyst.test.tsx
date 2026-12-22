// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react"
import { toast } from "sonner"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type {
  CatalystChange,
  CatalystConnection,
  CatalystPlace,
  CatalystPlaces,
} from "@/lib/api"
import { catalystSummary } from "@/components/columns/catalyst-columns"
import { mountWithRouter } from "@/components/prtg/prtg-test-utils"
import { INTEGRATION_CARDS } from "@/components/settings/integration-catalog"
import { CatalystConnectionDetail } from "@/routes/catalyst.$id"
import { CatalystChangeDialog } from "./change-dialog"
import { CatalystConnectionDialog } from "./connection-dialog"
import { CatalystReview } from "./review"
import { defaultSpots } from "./setup-steps"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: {}, canDo: () => true, humanIds: false }),
}))
Element.prototype.scrollIntoView = () => {}
Element.prototype.hasPointerCapture = () => false

const CONN: CatalystConnection = {
  id: "c1",
  name: "Campus",
  address: "catalyst.example.com",
  credentials_set: true,
  verify_ssl: true,
  sync_mode: "review",
  enabled: true,
  open_review: null,
  version: "2.3.7.9-70301",
  vrf_mode: "pinned",
  vrf_name: "Global",
  last_sync_skipped: [],
  poll_interval_minutes: 360,
  grace_days: 7,
  setup_at: "2026-12-22T10:00:00Z",
  groups: [{ key: "access", role: null }],
  read_interfaces: true,
  last_sync_at: null,
  last_sync_status: "",
  last_sync_error: "",
  last_sync_counts: {},
  last_full_at: null,
  queued_at: null,
  retry_at: null,
  unfinished: false,
  last_test_at: "2026-12-22T10:00:00Z",
  last_test_status: "partial",
  last_test_error: "",
  last_test_checks: [
    {
      key: "interfaces",
      label: "Interfaces",
      status: "not_allowed",
      rows: null,
      detail: "The account may not read this.",
    },
  ],
  created_at: "",
  updated_at: "",
}

const change = (n: number, over: Partial<CatalystChange> = {}) =>
  ({
    id: `x${n}`,
    connection: "c1",
    kind: "new",
    kind_display: "New device",
    name: `sw-${n}`,
    device: null,
    site: { id: "s1", name: "HQ" },
    info: { model: "C9300-24P", kind: "Access" },
    notes: [],
    reason: "",
    matched_by: "",
    waits_for: "",
    missing_since: null,
    proposed_status: null,
    values: {},
    entries: [],
    candidates: [],
    stack: null,
    interface_count: 0,
    interfaces: null,
    version: `v${n}`,
    needs_choice: false,
    ignored: false,
    error: "",
    created_at: "",
    updated_at: "",
    ...over,
  }) satisfies CatalystChange

const body = (path: string) =>
  apiMock.mock.calls
    .filter(([p]) => p.startsWith(path))
    .map(([, init]) => JSON.parse(String(init?.body)))

beforeEach(() => apiMock.mockReset())
afterEach(cleanup)

describe("the import setup", () => {
  const place = (
    id: string,
    type: string,
    parent: string,
    devices: number,
    match: CatalystPlace["match"] = null
  ): CatalystPlace => ({
    id,
    name: id,
    path: id,
    parent,
    type,
    match,
    devices,
  })
  const data: CatalystPlaces = {
    counted: true,
    note: "",
    truncated: false,
    places: [
      place("dk", "area", "", 9),
      place("hq", "building", "dk", 5, { id: "s1", name: "HQ" }),
      place("barn", "building", "dk", 4),
      place("empty", "building", "dk", 0),
    ],
  }

  it("starts from matching sites and new ones for buildings in use", () => {
    expect(defaultSpots(data)).toEqual({
      hq: { name: "hq", site: "s1", create: false },
      barn: { name: "barn", site: null, create: true },
    })
  })

  it("lets a matched area cover its buildings", () => {
    const [dk, , ...rest] = data.places
    expect(
      defaultSpots({
        ...data,
        places: [{ ...dk, match: { id: "s2", name: "DK" } }, ...rest],
      })
    ).toEqual({ dk: { name: "dk", site: "s2", create: false } })
  })

  it("creates nothing by itself when devices were not counted", () => {
    expect(Object.keys(defaultSpots({ ...data, counted: false }))).toEqual([
      "hq",
    ])
  })
})

describe("the review", () => {
  it("accepts what is ready in batches, sites first, and what was left", async () => {
    const rows = [
      ...Array.from({ length: 60 }, (_, n) => change(n)),
      change(100, { kind: "site", name: "HQ" }),
      change(101, { needs_choice: true }),
      change(102, { kind: "missing" }),
    ]
    let first = true
    apiMock.mockImplementation((path = "") => {
      if (path.includes("counts"))
        return Promise.resolve({ open: 63, ignored: 0 })
      if (path.includes("accept-selected")) {
        const left = first ? ["x7"] : []
        first = false
        return Promise.resolve({
          accepted: 1,
          needs_choice: 0,
          failed: [],
          left,
        })
      }
      return Promise.resolve({ count: rows.length, next: null, results: rows })
    })
    mountWithRouter(() => <CatalystReview id="c1" canChange />)
    fireEvent.click(
      await screen.findByRole("button", { name: "Accept 61 ready" })
    )
    fireEvent.click(await screen.findByRole("button", { name: "Accept" }))
    await waitFor(() =>
      expect(body("/api/catalyst-changes/accept-selected/")).toHaveLength(2)
    )
    const sent = body("/api/catalyst-changes/accept-selected/")
    expect(sent[0].ids).toHaveLength(50)
    expect(sent[0].ids[0]).toBe("x100")
    expect(sent[1].ids).toHaveLength(12)
    expect(sent[1].ids.at(-1)).toBe("x7")
    expect(sent.flatMap((s) => s.ids)).not.toContain("x101")
    expect(sent.flatMap((s) => s.ids)).not.toContain("x102")
  })

  it("leads from the message to the rows that need a choice", async () => {
    const warned = vi.spyOn(toast, "warning")
    const rows = [
      change(1, { name: "sw-ready" }),
      change(2, { name: "sw-no-site", needs_choice: true }),
    ]
    apiMock.mockImplementation((path = "") =>
      Promise.resolve(
        path.includes("accept-selected")
          ? { accepted: 0, needs_choice: 1, failed: [], left: [] }
          : { count: rows.length, next: null, results: rows }
      )
    )
    mountWithRouter(() => <CatalystReview id="c1" canChange />)
    fireEvent.click(
      await screen.findByRole("button", { name: "Accept 1 ready" })
    )
    fireEvent.click(await screen.findByRole("button", { name: "Accept" }))
    await waitFor(() => expect(warned).toHaveBeenCalled())
    const { action } = warned.mock.calls[0][1] as {
      action: { label: string; onClick: () => void }
    }
    expect(action.label).toBe("Show")
    action.onClick()
    await waitFor(() => expect(screen.queryByText("sw-ready")).toBeNull())
    expect(screen.getByText("sw-no-site")).toBeTruthy()
  })

  it("sends the status picked for a missing device", async () => {
    const row = change(1, {
      kind: "missing",
      device: { id: "d1", name: "sw-1" },
      proposed_status: { id: "st1", name: "Offline", color: "#ef4444" },
    })
    apiMock.mockImplementation((path = "") =>
      Promise.resolve(
        path.includes("/accept/")
          ? { detail: "ok" }
          : path.startsWith("/api/statuses/")
            ? { count: 0, next: null, results: [] }
            : row
      )
    )
    mountWithRouter(() => (
      <CatalystChangeDialog id="x1" canChange onClose={vi.fn()} />
    ))
    fireEvent.click(await screen.findByRole("button", { name: "Unlink" }))
    await waitFor(() =>
      expect(body("/api/catalyst-changes/x1/accept/")).toEqual([
        { version: "v1", status_id: "st1" },
      ])
    )
  })

  it("turns an unclear match into a new device", async () => {
    const row = change(1, {
      kind: "ambiguous",
      needs_choice: true,
      reason: "A device has this management address, but at another site.",
    })
    apiMock.mockImplementation((path = "") =>
      Promise.resolve(
        path.includes("/pick/")
          ? { ...row, kind: "new", reason: "", version: "v2" }
          : path.startsWith("/api/catalyst-changes/")
            ? row
            : { count: 0, next: null, results: [] }
      )
    )
    mountWithRouter(() => (
      <CatalystChangeDialog id="x1" canChange onClose={vi.fn()} />
    ))
    fireEvent.click(
      await screen.findByRole("button", { name: "Add as new device" })
    )
    expect(await screen.findByRole("button", { name: "Accept" })).toBeTruthy()
    expect(body("/api/catalyst-changes/x1/pick/")).toEqual([
      { device_id: null },
    ])
  })

  it("says in one line what a change does", () => {
    expect(
      catalystSummary(
        change(1, {
          interface_count: 30,
          stack: { size: 3, member: 2, master: false, name: "sw" },
        })
      )
    ).toBe("C9300-24P · member 2 of 3 · 30 interfaces")
  })
})

describe("the connection", () => {
  it("asks for the password again when the address changes", async () => {
    mountWithRouter(() => (
      <CatalystConnectionDialog connection={CONN} onOpenChange={vi.fn()} />
    ))
    await screen.findByRole("button", { name: "Save changes" })
    const password = document.querySelector("input[type=password]")
    expect(password).toHaveProperty("placeholder", "Unchanged")
    fireEvent.change(screen.getByDisplayValue("catalyst.example.com"), {
      target: { value: "other.example.com" },
    })
    expect(password).toHaveProperty("placeholder", "")
    fireEvent.submit(document.querySelector("form")!)
    expect(body("/api/catalyst-connections/")).toEqual([])
  })

  it("shows what the account may not read, with the answer", async () => {
    apiMock.mockResolvedValue({ open: 0, ignored: 0 })
    mountWithRouter(() => <CatalystConnectionDetail conn={CONN} />)
    expect(
      await screen.findByText("The account may not read this.")
    ).toBeTruthy()
    expect(screen.getByText("Partial access")).toBeTruthy()
    expect(
      screen
        .getByRole("link", { name: "Download diagnostics" })
        .getAttribute("href")
    ).toBe("/api/catalyst-connections/c1/diagnostics/")
  })

  it("has its own switch", () => {
    expect(INTEGRATION_CARDS.map((c) => c.key)).toContain("catalyst_enabled")
  })
})
