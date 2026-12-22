// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react"
import { toast } from "sonner"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type {
  CatalystBayLine,
  CatalystChange,
  CatalystConnection,
  CatalystLink,
  CatalystPlace,
  CatalystPlaces,
  ImportAccepting,
} from "@/lib/api"
import { catalystSummary } from "@/components/columns/catalyst-columns"
import { mountWithRouter } from "@/components/prtg/prtg-test-utils"
import { useConnectionAccepting } from "@/components/integrations/accepting"
import { INTEGRATION_CARDS } from "@/components/settings/integration-catalog"
import { CatalystConnectionDetail } from "@/routes/catalyst.$id"
import { CatalystAcceptDialog } from "./accept-dialog"
import { CatalystChangeDialog } from "./change-dialog"
import { CatalystConnectionDialog } from "./connection-dialog"
import { choicesBody, startChoices } from "./module-choices"
import { CatalystLinksPanel } from "./panels"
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

const RUN: ImportAccepting = {
  id: "r1",
  state: "queued",
  waiting: "",
  total: 12,
  done: 0,
  counts: {},
  detail: "",
  cancelling: false,
  started_by: "ann",
  mine: true,
  created_at: "2026-12-22T10:00:00Z",
  started_at: null,
  finished_at: null,
  may_stop: true,
}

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
  read_modules: true,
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
    modules: null,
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
  it("hands many to the server, which counts along until the end", async () => {
    const warned = vi.spyOn(toast, "warning").mockClear()
    let rows = [
      ...Array.from({ length: 12 }, (_, n) => change(n)),
      change(101, { needs_choice: true }),
      change(102, { kind: "missing" }),
    ]
    const ids = Array.from({ length: 12 }, (_, n) => `x${n}`)
    let run: ImportAccepting | null = null
    apiMock.mockImplementation((path = "") => {
      if (path.includes("ids=1")) return Promise.resolve({ run, ids })
      if (path.includes("/accepting/")) return Promise.resolve({ run })
      if (path.includes("counts"))
        return Promise.resolve({ open: rows.length, ignored: 0 })
      if (path.includes("accept-selected")) {
        run = RUN
        return Promise.resolve({ run })
      }
      if (path.includes("module-models")) return Promise.resolve({ models: [] })
      return Promise.resolve({ count: rows.length, next: null, results: rows })
    })
    function Page() {
      const accepting = useConnectionAccepting("catalyst", "c1", {
        enabled: true,
        onReview: true,
      })
      return (
        <>
          <CatalystReview id="c1" canChange accepting={accepting.review} />
          {accepting.dialog}
        </>
      )
    }
    mountWithRouter(() => <Page />)
    fireEvent.click(
      await screen.findByRole("button", { name: "Accept 12 ready" })
    )
    const accept = await screen.findByRole("button", { name: "Accept" })
    await waitFor(() => expect(accept).toHaveProperty("disabled", false))
    fireEvent.click(accept)
    const button = await screen.findByRole("button", {
      name: "Accepting 0 of 12…",
    })
    const sent = body("/api/catalyst-changes/accept-selected/")
    expect(sent).toHaveLength(1)
    expect(sent[0].background).toBe(true)
    expect(sent[0].ids).toEqual(ids)
    expect(screen.queryByRole("button", { name: /ready$/ })).toBeNull()
    await waitFor(() =>
      expect(screen.getAllByText("Accepting…")).toHaveLength(12)
    )
    run = { ...RUN, state: "running", done: 5, counts: { accepted: 5 } }
    await screen.findByRole(
      "button",
      { name: "Accepting 5 of 12…" },
      { timeout: 4000 }
    )
    expect(screen.getAllByText("Accepting…")).toHaveLength(7)
    fireEvent.click(button)
    expect(
      await screen.findByText("Goes on when you close this or leave the page.")
    ).toBeTruthy()
    rows = rows.slice(12)
    run = {
      ...RUN,
      state: "done",
      done: 12,
      counts: { accepted: 11, needs_choice: 1 },
      may_stop: false,
    }
    await waitFor(
      () =>
        expect(warned.mock.calls[0]?.[0]).toBe(
          "Accepted 11. 1 needs a choice."
        ),
      { timeout: 4000 }
    )
    expect(screen.queryByText("Accepting…")).toBeNull()
  }, 15_000)

  it("shows another person's accept, without a way to stop it", async () => {
    const run = {
      ...RUN,
      state: "running",
      done: 3,
      mine: false,
      may_stop: false,
    }
    apiMock.mockImplementation((path = "") =>
      Promise.resolve(
        path.includes("ids=1")
          ? { run, ids: [] }
          : path.includes("/accepting/")
            ? { run }
            : { count: 0, next: null, results: [] }
      )
    )
    mountWithRouter(() => <CatalystReview id="c1" canChange={false} />)
    expect(
      await screen.findByRole("button", { name: "Accepting 3 of 12…" })
    ).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull()
  })

  it("shows only what an accept left, and everything again", async () => {
    const onLeft = vi.fn()
    const rows = [
      change(1, { name: "sw-new" }),
      // Compared again since: no longer failed.
      change(2, { name: "sw-left", needs_choice: true }),
    ]
    apiMock.mockImplementation((path = "") =>
      Promise.resolve(
        path.includes("left=r1")
          ? { left: ["x2", "x9"] }
          : path.includes("/accepting/")
            ? { run: null }
            : { count: rows.length, next: null, results: rows }
      )
    )
    mountWithRouter(() => (
      <CatalystReview id="c1" canChange accepting={{ left: "r1", onLeft }} />
    ))
    expect(await screen.findByText("sw-left")).toBeTruthy()
    await waitFor(() => expect(screen.queryByText("sw-new")).toBeNull())
    fireEvent.click(await screen.findByRole("button", { name: /Not accepted/ }))
    expect(onLeft).toHaveBeenCalledWith(undefined)
  })

  it("leads from the message to the rows that need a choice", async () => {
    const warned = vi.spyOn(toast, "warning").mockClear()
    let rows = [
      change(1, { name: "sw-ready" }),
      change(2, { name: "sw-no-site", needs_choice: true }),
    ]
    apiMock.mockImplementation((path = "") =>
      Promise.resolve(
        path.includes("accept-selected")
          ? { accepted: 0, needs_choice: 1, failed: [], left: [] }
          : path.includes("module-models")
            ? { models: [] }
            : { count: rows.length, next: null, results: rows }
      )
    )
    mountWithRouter(() => <CatalystReview id="c1" canChange />)
    fireEvent.click(
      await screen.findByRole("button", { name: "Accept 1 ready" })
    )
    const confirm = await screen.findByRole("button", { name: "Accept" })
    await waitFor(() => expect(confirm).toHaveProperty("disabled", false))
    rows = [change(1, { name: "sw-ready", needs_choice: true }), rows[1]]
    fireEvent.click(confirm)
    await waitFor(() => expect(warned).toHaveBeenCalled())
    const { action } = warned.mock.calls[0][1] as {
      action: { label: string; onClick: () => void }
    }
    expect(action.label).toBe("Show")
    action.onClick()
    // What was asked for and is still there, not all that need a choice.
    await waitFor(() => expect(screen.queryByText("sw-no-site")).toBeNull())
    expect(screen.getByText("sw-ready")).toBeTruthy()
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

describe("modules", () => {
  const type = (id: string) => ({ id, name: id, part_number: id })
  const line = (over: Partial<CatalystBayLine>): CatalystBayLine => ({
    bays: [over.label ?? "PS-A"],
    label: "PS-A",
    found: [],
    likely: [],
    unknown: [],
    open: 10,
    chosen: null,
    source: "",
    options: [type("psu1"), type("psu2")],
    find: "",
    ...over,
  })
  const model = (id: string, bays: CatalystBayLine[]) => ({
    device_type: { id, name: `Catalyst ${id}` },
    devices: 118,
    bays,
  })
  const models = [
    model("9300", [
      line({
        label: "Network Module",
        found: [{ ...type("NM-8X"), count: 96 }],
        likely: [{ ...type("NM-2Q"), count: 6 }],
        options: [type("NM-8X"), type("NM-2Q")],
      }),
      line({}),
      line({
        label: "FAN 1-3",
        bays: ["FAN 1", "FAN 2", "FAN 3"],
        chosen: "fan",
        source: "only",
        options: [type("fan")],
      }),
      line({ label: "PS-B", options: [], find: "PWR-X" }),
      line({ label: "Stack", open: 0 }),
    ]),
    ...["9500", "9200", "9400"].map((id) => model(id, [line({})])),
  ]

  it("starts from what is known and assumes no power supply", () => {
    const start = startChoices(models)
    expect(start["9300"]).toEqual({
      "Network Module": "*",
      "PS-A": "",
      "FAN 1-3": "fan",
      "PS-B": "",
      Stack: "",
    })
    // What each one's ports suggest is left to the server.
    expect(choicesBody(models, start)["9300"]).toEqual({
      "PS-A": "",
      "FAN 1": "fan",
      "FAN 2": "fan",
      "FAN 3": "fan",
      "PS-B": "",
    })
  })

  it("asks once per model and sends the answer with the accept", async () => {
    const onAccept = vi.fn()
    apiMock.mockResolvedValue({ models })
    mountWithRouter(() => (
      <CatalystAcceptDialog
        rows={[change(1), change(2, { needs_choice: true })]}
        description="d"
        onClose={vi.fn()}
        onAccept={onAccept}
      />
    ))
    expect(
      await screen.findByText("NM-8X on 96. Likely NM-2Q on 6")
    ).toBeTruthy()
    expect(screen.getByText("Only fit · 10 devices")).toBeTruthy()
    expect(
      screen.getByRole("link", { name: "Find PWR-X in the library" })
    ).toBeTruthy()
    expect(body("/api/catalyst-changes/module-models/")).toEqual([
      { ids: ["x1"] },
    ])
    expect(screen.queryByText("Catalyst 9400")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Show all 4 models" }))
    expect(screen.getByText("Catalyst 9400")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Accept" }))
    expect(onAccept).toHaveBeenCalledWith(
      choicesBody(models, startChoices(models))
    )
  })
})

describe("linked devices", () => {
  it("filters on what the device is", async () => {
    const link = (n: number, over: Partial<CatalystLink> = {}) =>
      ({
        id: `l${n}`,
        name: `sw-${n}`,
        device: { id: `d${n}`, name: `sw-${n}` },
        site: { id: "s1", name: "Aarhus" },
        device_type: { id: "t1", name: "C9300-24P" },
        role: null,
        stack: null,
        reachable: "yes",
        matched_by_display: "Created",
        last_seen_at: null,
        missing_since: null,
        ...over,
      }) as CatalystLink
    const results = [link(1), link(2, { reachable: "no" })]
    apiMock.mockResolvedValue({ count: 2, next: null, results })
    mountWithRouter(() => <CatalystLinksPanel id="c1" />)
    expect((await screen.findAllByText("sw-1")).length).toBeGreaterThan(0)
    for (const label of ["Site", "Type", "Role", "Reachability", "Stack"])
      expect(screen.getAllByText(label).length).toBeGreaterThan(1)
    fireEvent.click(screen.getByRole("checkbox", { name: "Unreachable" }))
    await waitFor(() => expect(screen.queryAllByText("sw-1")).toHaveLength(0))
    expect(screen.getAllByText("sw-2").length).toBeGreaterThan(0)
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
    apiMock.mockResolvedValue({ open: 0, ignored: 0, count: 0, results: [] })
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
