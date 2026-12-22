// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ApiError } from "@/lib/api"
import type {
  ServiceNowChange,
  ServiceNowFields,
  ServiceNowImportSetup,
  ServiceNowLink,
  ServiceNowPreview,
} from "@/lib/api"
import { KvCard } from "@/components/kv-card"
import { mountWithRouter } from "@/components/prtg/prtg-test-utils"
import {
  ServiceNowRecordLink,
  changeSummary,
} from "@/components/columns/servicenow-import-columns"
import { ServiceNowChangeDialog } from "./change-dialog"
import { useServiceNowDeviceRows } from "./device-row"
import { ServiceNowLinksPanel } from "./import-panels"
import { ServiceNowImportSetupDialog } from "./import-setup-dialog"
import { ServiceNowReview } from "./review"

const { apiMock, toastMock, rights } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  toastMock: {
    success: vi.fn(),
    warning: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
  },
  rights: { all: true },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("sonner", () => ({ toast: toastMock }))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: {}, canDo: () => rights.all, humanIds: false }),
}))
Element.prototype.scrollIntoView = () => {}
Element.prototype.hasPointerCapture = () => false

const change = (over: Partial<ServiceNowChange>): ServiceNowChange => ({
  id: "c1",
  connection: "k1",
  kind: "update",
  kind_display: "Changed",
  name: "sw-01",
  table: "cmdb_ci_netgear",
  sys_id: "a".repeat(32),
  url: "https://example.service-now.com/nav_to.do?uri=x",
  device: { id: "d1", name: "sw-01" },
  site: { id: "s1", name: "North" },
  info: {},
  notes: [],
  reason: "",
  role: null,
  matched_by: "",
  waits_for: "",
  missing_since: null,
  values: {},
  entries: [],
  candidates: [],
  version: "v1",
  asset: null,
  needs_choice: false,
  ignored: false,
  error: "",
  created_at: "",
  updated_at: "",
  ...over,
})
const differs = (field: string, label: string, d: string, s: string) => ({
  field,
  label,
  mode: "choose" as const,
  required: true,
  danbyte: { value: d, label: d },
  servicenow: { value: s, label: s },
})
const MERGE = change({
  needs_choice: true,
  entries: [
    differs("serial_number", "Serial number", "DB-1", "SN-1"),
    differs("asset_tag", "Asset tag", "DB-2", "SN-2"),
  ],
})

const routes: Partial<Record<string, (init?: RequestInit) => unknown>> = {}
beforeEach(() => {
  rights.all = true
  for (const k of Object.keys(routes)) delete routes[k]
  for (const f of Object.values(toastMock)) f.mockClear()
  apiMock.mockReset()
  apiMock.mockImplementation(async (path, init) => {
    const hit = Object.keys(routes)
      .filter((k) => path.startsWith(k))
      .sort((a, b) => b.length - a.length)
      .at(0)
    return hit ? routes[hit]?.(init) : { count: 0, results: [] }
  })
})
afterEach(cleanup)

const sent = (path: string) =>
  apiMock.mock.calls
    .filter(([p, i]) => p.startsWith(path) && i?.body)
    .map(([, i]) => JSON.parse(String(i?.body)))
const button = (name: string | RegExp) => screen.getByRole("button", { name })
const radio = (field: string, name: string) =>
  within(screen.getByRole("radiogroup", { name: field })).getByRole("radio", {
    name,
  })
const open = (row: ServiceNowChange, canChange = true) => {
  routes[`/api/servicenow-changes/${row.id}/`] = () => row
  const onClose = vi.fn()
  mountWithRouter(() => (
    <ServiceNowChangeDialog
      id={row.id}
      canChange={canChange}
      onClose={onClose}
    />
  ))
  return onClose
}

describe("the side-by-side view", () => {
  const ACCEPT = "/api/servicenow-changes/c1/accept/"

  it("starts at Danbyte's values and accepts the chosen ones together", async () => {
    routes[ACCEPT] = () => ({ detail: "Updated sw-01." })
    const onClose = open(MERGE)
    await screen.findByRole("radiogroup", { name: "Serial number" })
    for (const [f, v] of [
      ["Serial number", "DB-1"],
      ["Asset tag", "DB-2"],
    ])
      expect(radio(f, v).getAttribute("aria-checked")).toBe("true")
    fireEvent.click(radio("Asset tag", "SN-2"))
    fireEvent.click(button("Accept"))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(sent(ACCEPT)).toEqual([
      {
        version: "v1",
        choices: { serial_number: "danbyte", asset_tag: "servicenow" },
      },
    ])
  })

  it("chooses one side for every field", async () => {
    routes[ACCEPT] = () => ({ detail: "ok" })
    open(MERGE)
    await screen.findByRole("radiogroup", { name: "Serial number" })
    fireEvent.click(button("All from ServiceNow"))
    expect(radio("Serial number", "SN-1").getAttribute("aria-checked")).toBe(
      "true"
    )
    fireEvent.click(button("All from Danbyte"))
    expect(radio("Asset tag", "DB-2").getAttribute("aria-checked")).toBe("true")
    fireEvent.click(button("All from ServiceNow"))
    fireEvent.click(button("Accept"))
    await waitFor(() => expect(sent(ACCEPT)).toHaveLength(1))
    expect(sent(ACCEPT)[0].choices).toEqual({
      serial_number: "servicenow",
      asset_tag: "servicenow",
    })
  })

  it("shows the new value when Danbyte changed meanwhile, choosing nothing", async () => {
    const now = change({
      ...MERGE,
      version: "v2",
      entries: [differs("serial_number", "Serial number", "DB-9", "SN-1")],
    })
    routes[ACCEPT] = () => {
      throw new ApiError(
        409,
        { code: "changed", detail: "Changed", change: now },
        "Changed"
      )
    }
    const onClose = open(MERGE)
    await screen.findByRole("radiogroup", { name: "Serial number" })
    fireEvent.click(button("All from ServiceNow"))
    fireEvent.click(button("Accept"))
    expect(await screen.findByRole("radio", { name: "DB-9" })).toBeTruthy()
    expect(radio("Serial number", "DB-9").getAttribute("aria-checked")).toBe(
      "true"
    )
    expect(onClose).not.toHaveBeenCalled()
  })

  it("is read-only without the right to change", async () => {
    open(MERGE, false)
    await screen.findByRole("radiogroup", { name: "Serial number" })
    expect(screen.queryByRole("button", { name: "Accept" })).toBeNull()
    expect(screen.queryByRole("button", { name: /^All from/ })).toBeNull()
    expect(
      screen.getByRole<HTMLButtonElement>("radio", { name: "SN-1" }).disabled
    ).toBe(true)
  })

  it("lists what is set without a choice apart", async () => {
    open(
      change({
        entries: [
          {
            field: "asset_tag",
            label: "Asset tag",
            mode: "fill",
            danbyte: { value: "", label: "" },
            servicenow: { value: "A-1", label: "A-1" },
          },
        ],
      })
    )
    expect(await screen.findByText("Set from ServiceNow")).toBeTruthy()
    expect(screen.getByText("A-1")).toBeTruthy()
    expect(screen.queryByRole("radiogroup")).toBeNull()
  })
})

describe("other changes", () => {
  it("sends the site, role and type of a new device", async () => {
    routes["/api/servicenow-changes/c1/accept/"] = () => ({ detail: "ok" })
    open(
      change({
        kind: "new",
        device: null,
        role: { id: "r1", name: "Switch" },
        values: { device_type: { value: "t1", label: "Model 9" } },
      })
    )
    await waitFor(() => button("Accept"))
    fireEvent.click(button("Accept"))
    await waitFor(() =>
      expect(sent("/api/servicenow-changes/c1/accept/")).toEqual([
        { version: "v1", site_id: "s1", role_id: "r1", device_type_id: "t1" },
      ])
    )
  })

  it("sends only the site of an asset that goes into stock", async () => {
    routes["/api/servicenow-changes/c1/accept/"] = () => ({ detail: "ok" })
    open(
      change({
        kind: "new",
        device: null,
        table: "alm_hardware",
        asset: {
          action: "stock",
          label: "Stock",
          summary: "In stock in ServiceNow. Added to stock at North / Spares.",
        },
      })
    )
    expect(await screen.findByText(/Added to stock at North/)).toBeTruthy()
    expect(screen.queryByText("Role")).toBeNull()
    fireEvent.click(button("Accept"))
    await waitFor(() =>
      expect(sent("/api/servicenow-changes/c1/accept/")).toEqual([
        { version: "v1", site_id: "s1" },
      ])
    )
  })

  it("names taking an asset out of stock", async () => {
    open(
      change({
        table: "alm_hardware",
        needs_choice: true,
        asset: {
          action: "unstock",
          label: "Out of stock",
          summary: "In use in ServiceNow as sw-01. Removes the stock item X.",
        },
      })
    )
    expect(await screen.findByText(/Removes the stock item X/)).toBeTruthy()
    expect(button("Take out of stock")).toBeTruthy()
  })

  it("leaves a site still to be created to the server", async () => {
    routes["/api/servicenow-changes/c1/accept/"] = () => ({ detail: "ok" })
    open(
      change({ kind: "new", device: null, site: null, waits_for: "South hall" })
    )
    await waitFor(() => button("Accept"))
    fireEvent.click(button("Accept"))
    await waitFor(() =>
      expect(sent("/api/servicenow-changes/c1/accept/")).toHaveLength(1)
    )
    expect(sent("/api/servicenow-changes/c1/accept/")[0]).not.toHaveProperty(
      "site_id"
    )
  })

  it("links an unclear match only to a picked device", async () => {
    routes["/api/servicenow-changes/c1/pick/"] = () => MERGE
    open(
      change({
        kind: "ambiguous",
        device: null,
        reason: "Two devices have this name.",
        candidates: [
          { id: "d1", name: "sw-01" },
          { id: "d2", name: "SW-01" },
        ],
      })
    )
    fireEvent.click(
      await screen.findByRole("button", { name: "Link to SW-01" })
    )
    expect(
      await screen.findByRole("radiogroup", { name: "Serial number" })
    ).toBeTruthy()
    expect(sent("/api/servicenow-changes/c1/pick/")).toEqual([
      { device_id: "d2" },
    ])
  })
})

describe("the review list", () => {
  const list = (rows: ServiceNowChange[]) => {
    routes["/api/servicenow-changes/?"] = () => ({
      count: rows.length,
      results: rows,
      next: null,
    })
    routes["/api/servicenow-changes/counts/"] = () => ({
      open: rows.length,
      ignored: 0,
    })
  }

  it("accepts the selection and counts what needs a choice", async () => {
    list([
      change({ id: "n1", kind: "new", device: null, name: "fw-01" }),
      change({ ...MERGE, id: "m1" }),
      change({ id: "s1", kind: "site", device: null, name: "North" }),
    ])
    routes["/api/servicenow-changes/accept-selected/"] = () => ({
      accepted: 2,
      needs_choice: 1,
      failed: [],
    })
    mountWithRouter(() => <ServiceNowReview id="k1" canChange />)
    await screen.findByText("fw-01")
    expect(screen.getByText("Choose").dataset.variant).toBe("warning")
    fireEvent.click(screen.getByRole("checkbox", { name: "Select all" }))
    fireEvent.click(await screen.findByRole("button", { name: "Accept" }))
    await waitFor(() =>
      expect(sent("/api/servicenow-changes/accept-selected/")).toEqual([
        { ids: ["n1", "m1", "s1"], background: true },
      ])
    )
    await waitFor(() =>
      expect(toastMock.warning).toHaveBeenCalledWith(
        "Accepted 2. 1 needs a choice.",
        expect.objectContaining({
          action: expect.objectContaining({ label: "Show" }),
        })
      )
    )
  })

  it("counts along while the server accepts", async () => {
    list([change({ id: "n1", kind: "new", device: null, name: "fw-01" })])
    const run = {
      id: "r1",
      state: "running",
      waiting: "",
      total: 40,
      done: 12,
      counts: { accepted: 12 },
      detail: "",
      cancelling: false,
      started_by: "ann",
      mine: false,
      created_at: "2026-12-22T10:00:00Z",
      started_at: null,
      finished_at: null,
      may_stop: false,
    }
    routes["/api/servicenow-connections/k1/accepting/"] = () => ({
      run,
      ids: ["n1"],
    })
    mountWithRouter(() => <ServiceNowReview id="k1" canChange />)
    expect(
      await screen.findByRole("button", { name: "Accepting 12 of 40…" })
    ).toBeTruthy()
    expect(await screen.findByText("Accepting…")).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull()
  })

  it("offers no selection without the right to change", async () => {
    list([change({})])
    mountWithRouter(() => <ServiceNowReview id="k1" canChange={false} />)
    await screen.findAllByText("sw-01")
    expect(screen.queryByRole("checkbox", { name: /^Select/ })).toBeNull()
  })

  it("filters the list from the side rail", async () => {
    list([
      change({ id: "n1", kind: "new", device: null, name: "fw-01" }),
      change({ id: "s1", kind: "site", device: null, name: "North" }),
    ])
    mountWithRouter(() => <ServiceNowReview id="k1" canChange />)
    await screen.findByText("fw-01")
    expect(screen.getByText("State")).toBeTruthy()
    // The rail's "New site" option, not the row's badge.
    const opts = screen.getAllByText("New site")
    fireEvent.click(opts[0].closest("label") ?? opts[0])
    await waitFor(() => expect(screen.queryByText("fw-01")).toBeNull())
    expect(screen.getAllByText("North").length).toBeGreaterThan(0)
  })
})

describe("the import setup", () => {
  const SETUP: ServiceNowImportSetup = {
    setup_at: null,
    offered_tables: [
      { table: "cmdb_ci_netgear", label: "Network gear" },
      { table: "cmdb_ci_server", label: "Servers" },
    ],
    tables: [],
    assets: [],
    locations: [],
    fields: [
      {
        field: "serial_number",
        label: "Serial number",
        column: "serial_number",
        column_label: "Serial number",
        rule: "danbyte",
      },
      {
        field: "device_type",
        label: "Device type",
        column: "model_id",
        column_label: "Model",
        rule: "danbyte",
      },
    ],
    columns: [],
  }
  const FIELDS: ServiceNowFields = {
    definitions_read: true,
    unreadable: [],
    types: [
      { value: "text", label: "Text" },
      { value: "select", label: "Selection" },
    ],
    custom_fields: [
      {
        id: "cf1",
        key: "environment",
        label: "Environment",
        type: "select",
        choices: ["Test"],
        device: true,
      },
    ],
    columns: [
      {
        name: "u_env",
        label: "Environment",
        type: "choice",
        reference: "",
        tables: ["cmdb_ci_netgear"],
        samples: ["Production"],
        choices: ["Production", "Test"],
        guess: "select",
        key: "env",
        match: "cf1",
        suggested: true,
      },
      {
        name: "u_owner",
        label: "Owner team",
        type: "string",
        reference: "",
        tables: ["cmdb_ci_netgear"],
        samples: ["Network"],
        choices: [],
        guess: "text",
        key: "owner",
        match: null,
        suggested: true,
      },
      {
        name: "support_group",
        label: "Support group",
        type: "reference",
        reference: "sys_user_group",
        tables: ["cmdb_ci_netgear"],
        samples: ["Network Ops"],
        choices: [],
        guess: "text",
        key: "support_group",
        match: null,
        suggested: true,
      },
      {
        name: "u_blank",
        label: "Blank column",
        type: "string",
        reference: "",
        tables: ["cmdb_ci_netgear"],
        samples: [],
        choices: [],
        guess: "text",
        key: "blank",
        match: null,
        suggested: false,
      },
    ],
  }
  const PREVIEW: ServiceNowPreview = {
    counts: {
      read: 2,
      new: 1,
      link: 0,
      update: 0,
      ambiguous: 0,
      same: 0,
      skipped: 1,
    },
    sites: 1,
    no_site: 2,
    total: 2,
    hidden: 3,
    stopped: false,
    truncated: false,
    unmatched_models: [{ manufacturer: "Acme", model: "X9", count: 1 }],
    custom_fields: [
      {
        column: "u_owner",
        key: "owner",
        label: "Owner team",
        type: "text",
        action: "create",
        choices: [],
        adds_device: false,
      },
      {
        column: "u_class",
        key: "",
        label: "Class tag",
        type: "tag",
        action: "tag",
        choices: [],
        adds_device: false,
        prefix: "Class: ",
        tags: [
          {
            name: "Class: Firewall",
            count: 2,
            new: true,
            color: "",
            text_color: "",
          },
        ],
      },
    ],
    may_add_tags: false,
    new_choices: {},
    rows: [
      {
        sys_id: "1",
        name: "fw-01",
        kind: "new",
        table: "cmdb_ci_netgear",
        reason: "",
        notes: [],
        device: null,
        site: "North",
        device_type: "",
        model: "Acme X9",
        fields: [],
        custom: [{ label: "Owner team", value: "Network" }],
        asset: null,
      },
      {
        sys_id: "2",
        name: "old",
        kind: "skipped",
        table: "cmdb_ci_netgear",
        reason: "Retired in ServiceNow",
        notes: [],
        device: null,
        site: "",
        device_type: "",
        model: "",
        fields: [],
        custom: [],
        asset: null,
      },
      {
        sys_id: "4",
        name: "twin",
        kind: "ambiguous",
        table: "cmdb_ci_netgear",
        reason: "Another ServiceNow record has the same serial number.",
        notes: [],
        device: null,
        site: "",
        device_type: "",
        model: "",
        fields: [],
        custom: [],
        asset: null,
      },
      {
        sys_id: "3",
        name: "P100",
        kind: "new",
        table: "alm_hardware",
        reason: "",
        notes: [],
        device: null,
        site: "North",
        device_type: "",
        model: "",
        fields: [],
        custom: [],
        asset: {
          action: "plan",
          label: "Planned device",
          summary: "On order in ServiceNow. Added as Planned at North.",
        },
      },
    ],
  }

  it("walks to a preview that saves nothing, then saves", async () => {
    const base = "/api/servicenow-connections/k1/"
    routes[base] = () => ({
      id: "k1",
      name: "CMDB",
      sync_mode: "review",
      poll_interval_minutes: 60,
      grace_days: 7,
      vrf_id: null,
      vrf_mode: "pinned",
    })
    routes[`${base}setup/`] = (init) => (init ? { queued: true } : SETUP)
    routes[`${base}preview/`] = () => PREVIEW
    routes[`${base}fields/`] = () => FIELDS
    routes[`${base}asset-categories/`] = () => ({
      readable: true,
      assets_readable: true,
      categories: [
        {
          sys_id: "m1",
          name: "Network Gear",
          ci_class: "cmdb_ci_netgear",
          suggested: true,
        },
        { sys_id: "m2", name: "Computer", ci_class: "", suggested: false },
      ],
    })
    routes[`${base}locations/`] = () => ({
      truncated: false,
      counted: true,
      counts_complete: true,
      locations: [
        {
          sys_id: "l1",
          name: "North",
          path: "Country / North",
          parent: "",
          depth: 1,
          match: { id: "s1", name: "North" },
          match_by: "name",
          records: 3,
        },
        {
          sys_id: "l2",
          name: "South",
          path: "Country / South",
          parent: "",
          depth: 1,
          match: null,
          match_by: "",
          records: 2,
        },
        {
          sys_id: "l3",
          name: "East",
          path: "Country / East",
          parent: "",
          depth: 1,
          match: null,
          match_by: "",
          records: 0,
        },
      ],
    })
    const onClose = vi.fn()
    mountWithRouter(() => (
      <ServiceNowImportSetupDialog id="k1" onClose={onClose} />
    ))
    fireEvent.click(await screen.findByRole("checkbox", { name: "Servers" }))
    // Assets are one switch, with the categories of the chosen tables.
    expect(await screen.findByText("Network Gear")).toBeTruthy()
    expect(
      screen
        .getByRole("switch", { name: "Read hardware assets" })
        .getAttribute("data-state")
    ).toBe("checked")
    expect(screen.queryByRole("checkbox", { name: "Computer" })).toBeNull()
    fireEvent.click(button("Change"))
    expect(
      screen
        .getByRole("checkbox", { name: "Computer" })
        .getAttribute("data-state")
    ).toBe("unchecked")
    // Other tables wait under Advanced.
    expect(screen.queryByLabelText("Other table")).toBeNull()
    fireEvent.click(button("Advanced"))
    expect(screen.getByLabelText("Other table")).toBeTruthy()
    fireEvent.click(button("Continue to Sites"))
    // Locations in use, by count: a site of the same name, else a new one.
    expect(await screen.findByText("2 of 2 in use have a site")).toBeTruthy()
    expect(screen.queryByText("East")).toBeNull()
    expect(
      apiMock.mock.calls.some(([p]) =>
        p.startsWith(`${base}locations/?table=cmdb_ci_netgear`)
      )
    ).toBe(true)
    fireEvent.click(screen.getByRole("checkbox", { name: "Create site South" }))
    expect(screen.getByText("1 of 2 in use have a site")).toBeTruthy()
    fireEvent.click(button("Create sites for the rest"))
    expect(screen.getByText("2 of 2 in use have a site")).toBeTruthy()
    fireEvent.click(button("Show all 3 locations"))
    expect(screen.getByText("East")).toBeTruthy()
    fireEvent.click(button("Continue to Fields"))
    expect(screen.getAllByText("Keep Danbyte").length).toBeGreaterThan(0)
    // Device fields name ServiceNow's column plainly.
    expect(screen.getByText("Model")).toBeTruthy()
    expect(screen.queryByText("model_id")).toBeNull()
    // The instance's own columns are ticked; one goes into the field there is.
    expect(await screen.findByText("1 new field")).toBeTruthy()
    expect(screen.getByText("1 new choice")).toBeTruthy()
    expect(
      screen
        .getByRole("checkbox", { name: "Bring over Support group" })
        .getAttribute("data-state")
    ).toBe("unchecked")
    expect(
      apiMock.mock.calls.some(([p]) =>
        p.startsWith(`${base}fields/?table=cmdb_ci_netgear`)
      )
    ).toBe(true)
    // Empty columns wait behind "Show all".
    expect(screen.queryByText("Blank column")).toBeNull()
    fireEvent.click(button("Show all 4"))
    expect(screen.getByText("Blank column")).toBeTruthy()
    fireEvent.click(button("Continue to Preview"))
    expect(await screen.findByText("Retired in ServiceNow")).toBeTruthy()
    expect(screen.getByText(/Owner team: Network/)).toBeTruthy()
    expect(screen.getByText("Planned device")).toBeTruthy()
    expect(screen.getByText(/Added as Planned at North/)).toBeTruthy()
    expect(screen.getByText("3 hidden by ServiceNow")).toBeTruthy()
    expect(
      screen.getByText(/have no site, so they wait in review/)
    ).toBeTruthy()
    expect(screen.getByText("Could not match")).toBeTruthy()
    expect(screen.getByText(/same serial number/)).toBeTruthy()
    // A tag column lists its tags with counts; new ones the reader may not add.
    expect(screen.getByText("Class: Firewall")).toBeTruthy()
    expect(screen.getByText("1 new, not allowed")).toBeTruthy()
    expect(
      screen
        .getByRole("link", { name: "Find in the library" })
        .getAttribute("href")
    ).toBe("/settings/device-library/browse?find=X9")
    const body = {
      tables: [{ table: "cmdb_ci_netgear", label: "Network gear", role: null }],
      assets: [
        { sys_id: "m1", name: "Network Gear", ci_class: "cmdb_ci_netgear" },
      ],
      locations: [
        { sys_id: "l1", name: "North", site: "s1", create: false },
        { sys_id: "l2", name: "South", site: null, create: true },
      ],
      rules: { serial_number: "danbyte", device_type: "danbyte" },
      columns: [
        {
          column: "u_env",
          label: "Environment",
          rule: "danbyte",
          choices: ["Production", "Test"],
          custom_field: "cf1",
        },
        {
          column: "u_owner",
          label: "Owner team",
          rule: "danbyte",
          choices: [],
          create: { key: "owner", label: "Owner team", type: "text" },
        },
      ],
    }
    expect(sent(`${base}preview/`)).toEqual([body])
    expect(sent(`${base}setup/`)).toEqual([])
    fireEvent.click(button("Continue to Schedule"))
    // The schedule starts from the connection's own.
    fireEvent.change(screen.getByLabelText(/^Interval in minutes/), {
      target: { value: "120" },
    })
    // Records without a site: saving asks first.
    fireEvent.click(button("Save and sync now"))
    const ask = await screen.findByRole("alertdialog")
    expect(sent(`${base}setup/`)).toEqual([])
    fireEvent.click(
      within(ask).getByRole("button", { name: "Save and sync now" })
    )
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(sent(`${base}setup/`)).toEqual([
      {
        ...body,
        sync: true,
        schedule: {
          sync_mode: "review",
          poll_interval_minutes: 120,
          grace_days: 7,
          vrf_id: null,
          vrf_mode: "pinned",
        },
      },
    ])
  })

  it("saves without a run, and the step buttons name the next step", async () => {
    const base = "/api/servicenow-connections/k1/"
    routes[base] = () => ({
      id: "k1",
      name: "CMDB",
      sync_mode: "manual",
      poll_interval_minutes: 30,
      grace_days: 3,
      vrf_id: null,
      vrf_mode: "search",
    })
    routes[`${base}setup/`] = (init) =>
      init
        ? { queued: false }
        : {
            ...SETUP,
            setup_at: "2026-01-01T00:00:00Z",
            tables: [
              { table: "cmdb_ci_netgear", label: "Network gear", role: null },
            ],
            locations: [],
            columns: [],
          }
    routes[`${base}preview/`] = () => ({ ...PREVIEW, no_site: 0 })
    routes[`${base}fields/`] = () => FIELDS
    routes[`${base}locations/`] = () => ({ truncated: false, locations: [] })
    const onClose = vi.fn()
    mountWithRouter(() => (
      <ServiceNowImportSetupDialog id="k1" onClose={onClose} />
    ))
    fireEvent.click(
      await screen.findByRole("button", { name: "Continue to Sites" })
    )
    // Continue waits for the locations.
    await waitFor(() =>
      expect((button("Continue to Fields") as HTMLButtonElement).disabled).toBe(
        false
      )
    )
    fireEvent.click(button("Continue to Fields"))
    fireEvent.click(button("Continue to Preview"))
    fireEvent.click(
      await screen.findByRole("button", { name: "Continue to Schedule" })
    )
    expect(screen.queryByRole("button", { name: /^(Next|Prev)$/ })).toBeNull()
    fireEvent.click(button("Save"))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    const [saved] = sent(`${base}setup/`) as {
      sync: boolean
      schedule: object
    }[]
    expect(saved.sync).toBe(false)
    expect(saved.schedule).toEqual({
      sync_mode: "manual",
      poll_interval_minutes: 30,
      grace_days: 3,
      vrf_id: null,
      vrf_mode: "search",
    })
    expect(toastMock.success).toHaveBeenCalledWith("Saved")
  })

  it("asks before either save while devices have no site", async () => {
    const base = "/api/servicenow-connections/k1/"
    routes[base] = () => ({
      id: "k1",
      name: "CMDB",
      sync_mode: "review",
      poll_interval_minutes: 60,
      grace_days: 7,
      vrf_id: null,
      vrf_mode: "pinned",
    })
    routes[`${base}setup/`] = (init) =>
      init
        ? { queued: false }
        : {
            ...SETUP,
            setup_at: "2026-01-01T00:00:00Z",
            tables: [
              { table: "cmdb_ci_netgear", label: "Network gear", role: null },
            ],
            locations: [],
            columns: [],
          }
    routes[`${base}preview/`] = () => PREVIEW
    routes[`${base}fields/`] = () => FIELDS
    routes[`${base}locations/`] = () => ({ truncated: false, locations: [] })
    const onClose = vi.fn()
    mountWithRouter(() => (
      <ServiceNowImportSetupDialog id="k1" onClose={onClose} />
    ))
    fireEvent.click(
      await screen.findByRole("button", { name: "Continue to Sites" })
    )
    // Continue waits for the locations.
    await waitFor(() =>
      expect((button("Continue to Fields") as HTMLButtonElement).disabled).toBe(
        false
      )
    )
    fireEvent.click(button("Continue to Fields"))
    fireEvent.click(button("Continue to Preview"))
    // The preview warns and leads back to Sites.
    expect(
      await screen.findByText(/have no site, so they wait in review/)
    ).toBeTruthy()
    fireEvent.click(button("Fix in Sites"))
    expect(screen.getByRole("heading", { name: "Sites" })).toBeTruthy()
    fireEvent.click(button("Continue to Fields"))
    fireEvent.click(button("Continue to Preview"))
    fireEvent.click(
      await screen.findByRole("button", { name: "Continue to Schedule" })
    )
    for (const name of ["Save", "Save and sync now"]) {
      fireEvent.click(button(name))
      const ask = await screen.findByRole("alertdialog")
      expect(within(ask).getByText(/without a site\?/)).toBeTruthy()
      expect(within(ask).getByRole("button", { name })).toBeTruthy()
      fireEvent.click(within(ask).getByRole("button", { name: "Cancel" }))
      await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull())
    }
    expect(sent(`${base}setup/`)).toEqual([])
    fireEvent.click(button("Save"))
    fireEvent.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", {
        name: "Save",
      })
    )
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    const [saved] = sent(`${base}setup/`) as { sync: boolean }[]
    expect(saved.sync).toBe(false)
  })

  it("does not leave a failed preview until a retry reads it", async () => {
    const base = "/api/servicenow-connections/k1/"
    routes[base] = () => ({
      id: "k1",
      name: "CMDB",
      sync_mode: "review",
      poll_interval_minutes: 60,
      grace_days: 7,
      vrf_id: null,
      vrf_mode: "pinned",
    })
    routes[`${base}setup/`] = () => ({
      ...SETUP,
      setup_at: "2026-01-01T00:00:00Z",
      tables: [{ table: "cmdb_ci_netgear", label: "Network gear", role: null }],
    })
    let fail = true
    routes[`${base}preview/`] = () => {
      if (fail) throw new ApiError(502, "ServiceNow did not answer.")
      return PREVIEW
    }
    routes[`${base}fields/`] = () => FIELDS
    routes[`${base}locations/`] = () => ({ truncated: false, locations: [] })
    mountWithRouter(() => (
      <ServiceNowImportSetupDialog id="k1" onClose={vi.fn()} />
    ))
    fireEvent.click(
      await screen.findByRole("button", { name: "Continue to Sites" })
    )
    await waitFor(() =>
      expect((button("Continue to Fields") as HTMLButtonElement).disabled).toBe(
        false
      )
    )
    fireEvent.click(button("Continue to Fields"))
    fireEvent.click(button("Continue to Preview"))
    const retry = await screen.findByRole("button", { name: "Retry" })
    expect((button("Continue to Schedule") as HTMLButtonElement).disabled).toBe(
      true
    )
    fail = false
    fireEvent.click(retry)
    expect(
      await screen.findByText(/have no site, so they wait in review/)
    ).toBeTruthy()
    expect((button("Continue to Schedule") as HTMLButtonElement).disabled).toBe(
      false
    )
  })
})

describe("linked records", () => {
  const LINK: ServiceNowLink = {
    id: "l1",
    connection: "k1",
    connection_name: "CMDB",
    sys_id: "1",
    table: "cmdb_ci_netgear",
    name: "sw-01-record",
    url: "https://example.service-now.com/nav_to.do?uri=x",
    device: { id: "d1", name: "sw-01" },
    matched_by: "serial",
    matched_by_display: "Serial number",
    last_seen_at: "2026-01-01T00:00:00Z",
    missing_since: null,
    last_sync_at: "2026-01-01T00:00:00Z",
    created_at: "",
  }
  const Card = () => (
    <KvCard title="Management" rows={useServiceNowDeviceRows("d1")} />
  )

  it("lists each with its device", async () => {
    routes["/api/servicenow-links/?"] = () => ({
      count: 1,
      results: [LINK],
      next: null,
    })
    mountWithRouter(() => <ServiceNowLinksPanel id="k1" />)
    expect(await screen.findByText("sw-01")).toBeTruthy()
    expect(screen.getByText("Serial number")).toBeTruthy()
  })

  it("puts one line on the device page while the integration is on", async () => {
    routes["/api/integrations/enabled/"] = () => ({ servicenow: true })
    routes["/api/servicenow-links/?device=d1"] = () => ({
      count: 1,
      results: [LINK],
    })
    mountWithRouter(() => <Card />)
    const a = await screen.findByRole("link", { name: "sw-01-record" })
    expect(a.getAttribute("href")).toBe(LINK.url)
    expect(a.getAttribute("rel")).toContain("noopener")
  })

  it("asks nothing while the integration is off", async () => {
    routes["/api/integrations/enabled/"] = () => ({ servicenow: false })
    mountWithRouter(() => <Card />)
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    expect(
      apiMock.mock.calls.some(([p]) => p.includes("servicenow-links"))
    ).toBe(false)
  })

  it("follows only https addresses", async () => {
    mountWithRouter(() => (
      <ServiceNowRecordLink url="javascript:alert(1)">rec</ServiceNowRecordLink>
    ))
    await screen.findByText("rec")
    expect(screen.queryByRole("link")).toBeNull()
  })
})

describe("changeSummary", () => {
  it.each([
    ["IBM", "IBM x3690 X5 Rack", "IBM x3690 X5 Rack"],
    ["Sun Microsystems", "IBM x3690", "Sun Microsystems IBM x3690"],
    ["Cisco", "", "Cisco"],
    ["", "Catalyst 6500", "Catalyst 6500"],
  ])("names %s %s once", (manufacturer, model, text) => {
    expect(
      changeSummary(change({ kind: "new", info: { manufacturer, model } }))
    ).toBe(text)
  })
})
