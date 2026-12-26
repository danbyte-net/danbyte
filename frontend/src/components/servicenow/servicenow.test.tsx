// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type {
  ServiceNowColumns,
  ServiceNowConnection,
  ServiceNowTableCheck,
} from "@/lib/api"
import { trademarkNotice } from "@/lib/vendors"
import { DataTable } from "@/components/data-table"
import {
  ServiceNowTestBadge,
  buildServiceNowTableColumns,
} from "@/components/columns/servicenow-columns"
import { mountWithRouter } from "@/components/prtg/prtg-test-utils"
import { INTEGRATION_CARDS } from "@/components/settings/integration-catalog"
import { ServiceNowColumnsPanel } from "./columns-panel"
import { ServiceNowConnectionDetail } from "@/routes/servicenow.$id"
import { ServiceNowConnectionDialog } from "./connection-dialog"
import { ServiceNowSetupScriptDialog } from "./setup-script-dialog"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
const { copyMock } = vi.hoisted(() => ({ copyMock: vi.fn(async () => true) }))
vi.mock("@/lib/clipboard", async (orig) => ({
  ...(await orig<object>()),
  copyWithToast: copyMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: {}, canDo: () => true, humanIds: false }),
}))
Element.prototype.scrollIntoView = () => {}
Element.prototype.hasPointerCapture = () => false

const CONN: ServiceNowConnection = {
  id: "c1",
  name: "Lab",
  instance: "dev12345.service-now.com",
  auth_kind: "oauth",
  auth_kind_display: "OAuth client credentials",
  credentials_set: true,
  verify_ssl: true,
  sync_mode: "review",
  enabled: true,
  vrf_mode: "pinned",
  vrf_name: "Global",
  poll_interval_minutes: 60,
  grace_days: 7,
  setup_at: null,
  import_tables: [],
  import_assets: [],
  last_sync_at: null,
  last_sync_status: "",
  last_sync_error: "",
  last_sync_skipped: [],
  last_sync_counts: {},
  last_full_at: null,
  queued_at: null,
  last_run: null,
  last_test_at: null,
  last_test_status: "",
  last_test_error: "",
  last_test_tables: [],
  created_at: "",
  updated_at: "",
}

const COLUMNS: ServiceNowColumns = {
  table: "cmdb_ci_netgear",
  parents: ["cmdb_ci"],
  definitions_read: false,
  columns: [
    {
      name: "u_env",
      label: "Environment",
      type: "choice",
      reference: "",
      table: "cmdb_ci_netgear",
      choices: [{ value: "prod", label: "Production" }],
      samples: ["Production", "Test"],
    },
    {
      name: "u_owner",
      label: "u_owner",
      type: "",
      reference: "",
      table: "",
      choices: [],
      samples: [],
    },
  ],
}

beforeEach(() => {
  apiMock.mockReset()
  apiMock.mockImplementation(async (path) =>
    path.includes("/columns/?") ? COLUMNS : {}
  )
})
afterEach(cleanup)

const saved = () => {
  const call = apiMock.mock.calls.find(([p]) =>
    p.startsWith("/api/servicenow-connections/")
  )
  return call && { path: call[0], ...JSON.parse(String(call[1]?.body)) }
}
const type = (label: RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } })

describe("ServiceNowConnectionDialog", () => {
  it("creates with a client ID and secret, TLS verified", async () => {
    mountWithRouter(() => (
      <ServiceNowConnectionDialog onOpenChange={() => {}} />
    ))
    await screen.findByText("Add ServiceNow connection")
    type(/^Name/, "Lab")
    type(/^Instance/, "dev12345")
    type(/^Client ID/, "cid")
    const add = screen.getByRole("button", { name: "Add connection" })
    fireEvent.click(add)
    expect(saved()).toBeUndefined()
    type(/^Client secret/, "shh")
    fireEvent.click(add)
    await waitFor(() => expect(saved()).toBeTruthy())
    expect(saved()).toEqual({
      path: "/api/servicenow-connections/",
      name: "Lab",
      instance: "dev12345",
      auth_kind: "oauth",
      verify_ssl: true,
      client_id: "cid",
      client_secret: "shh",
    })
  })

  it("keeps the stored login unless the address changes", async () => {
    mountWithRouter(() => (
      <ServiceNowConnectionDialog connection={CONN} onOpenChange={() => {}} />
    ))
    await screen.findByText("Edit ServiceNow connection")
    const secret = screen.getByLabelText<HTMLInputElement>(/^Client secret/)
    expect(secret.value).toBe("")
    expect(secret.type).toBe("password")
    const save = screen.getByRole("button", { name: "Save changes" })
    type(/^Instance/, "dev99999")
    fireEvent.click(save)
    expect(saved()).toBeUndefined()
    type(/^Instance/, CONN.instance)
    fireEvent.click(save)
    await waitFor(() => expect(saved()).toBeTruthy())
    expect(saved()).not.toHaveProperty("client_secret")
    expect(saved()).not.toHaveProperty("client_id")
  })
})

describe("setup script", () => {
  beforeEach(() => {
    copyMock.mockClear()
    apiMock.mockImplementation(async (path) => {
      const user = new URL(path, "http://x").searchParams.get("user") ?? ""
      return { user, setup: `setup for ${user}`, undo: "undo it" }
    })
  })
  const asked = () => apiMock.mock.calls.map(([p]) => p)

  it("is there while adding, before anything is saved", async () => {
    mountWithRouter(() => (
      <ServiceNowConnectionDialog onOpenChange={() => {}} />
    ))
    await screen.findByText("Add ServiceNow connection")
    type(/^Name/, "Lab")
    fireEvent.click(screen.getByRole("button", { name: "Setup script" }))
    expect(await screen.findByText("setup for danbyte.sync")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Copy script" }))
    expect(copyMock).toHaveBeenCalledWith(
      "setup for danbyte.sync",
      "Script copied"
    )
    expect(asked().filter((p) => p.includes("script"))).toEqual([
      "/api/servicenow-connections/setup-script/?user=danbyte.sync",
    ])
    fireEvent.keyDown(screen.getByText("setup for danbyte.sync"), {
      key: "Escape",
    })
    await waitFor(() =>
      expect(screen.queryByText("setup for danbyte.sync")).toBeNull()
    )
    expect(screen.getByLabelText<HTMLInputElement>(/^Name/).value).toBe("Lab")
  })

  it("follows the user name and never offers a stale or invalid one", async () => {
    mountWithRouter(() => (
      <ServiceNowSetupScriptDialog onOpenChange={() => {}} />
    ))
    await screen.findByText("setup for danbyte.sync")
    const copy = () =>
      screen.getByRole<HTMLButtonElement>("button", { name: "Copy script" })
    type(/^ServiceNow user/, 'x"; evil')
    expect(screen.queryByText(/^setup for/)).toBeNull()
    expect(copy().disabled).toBe(true)
    type(/^ServiceNow user/, "svc.danbyte")
    expect(copy().disabled).toBe(true)
    expect(await screen.findByText("setup for svc.danbyte")).toBeTruthy()
    expect(copy().disabled).toBe(false)
    expect(asked().some((p) => p.includes("evil"))).toBe(false)
  })

  it("has the undo script", async () => {
    mountWithRouter(() => (
      <ServiceNowSetupScriptDialog onOpenChange={() => {}} />
    ))
    await screen.findByText("setup for danbyte.sync")
    fireEvent.click(screen.getByRole("button", { name: "Undo" }))
    expect(screen.getByText("undo it")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Copy script" }))
    expect(copyMock).toHaveBeenCalledWith("undo it", "Script copied")
  })

  it("is on the connection page", async () => {
    mountWithRouter(() => <ServiceNowConnectionDetail conn={CONN} />)
    fireEvent.click(await screen.findByRole("button", { name: "Setup script" }))
    expect(await screen.findByText("setup for danbyte.sync")).toBeTruthy()
  })
})

describe("connection page before setup", () => {
  const tested = () =>
    apiMock.mock.calls.filter(([p]) => p.endsWith("/c1/test/")).length

  it("walks through the checklist and holds the empty tabs", async () => {
    mountWithRouter(() => <ServiceNowConnectionDetail conn={CONN} />)
    expect(await screen.findByText("Connected")).toBeTruthy()
    expect(screen.getAllByText("Not tested").length).toBeGreaterThan(1)
    expect(screen.getByText("Not set up")).toBeTruthy()
    expect(screen.getByText("never synced")).toBeTruthy()
    const sync = screen.getAllByRole<HTMLButtonElement>("button", {
      name: "Sync now",
    })
    expect(sync.every((b) => b.disabled)).toBe(true)
    expect(tested()).toBe(0)
  })

  it("says to set up the import first on the record tabs", async () => {
    mountWithRouter(
      () => <ServiceNowConnectionDetail conn={CONN} />,
      ["/?tab=review"]
    )
    expect(await screen.findByText("Set up import first")).toBeTruthy()
    expect(screen.queryByText("Nothing to review.")).toBeNull()
  })

  it("tests a new connection once on arrival", async () => {
    apiMock.mockImplementation(async () => ({
      ok: true,
      status: "ok",
      error: "",
      tables: [],
    }))
    mountWithRouter(
      () => <ServiceNowConnectionDetail conn={CONN} />,
      ["/?test=1"]
    )
    await waitFor(() => expect(tested()).toBe(1))
  })
})

describe("ServiceNowColumnsPanel", () => {
  it("lists columns, marking a type nobody defined", async () => {
    mountWithRouter(() => <ServiceNowColumnsPanel id="c1" />)
    expect(await screen.findByText("Environment")).toBeTruthy()
    expect(screen.getByText("Type unknown")).toBeTruthy()
    expect(screen.getByText("Production · Test")).toBeTruthy()
    expect(screen.getByText("Definitions not readable")).toBeTruthy()
    expect(
      apiMock.mock.calls.some(([p]) => p.includes("table=cmdb_ci_netgear"))
    ).toBe(true)
  })
})

describe("test results", () => {
  it("shows one pill per table", async () => {
    const check = { label: "", rows: null, partial: false, detail: "" }
    mountWithRouter(() => (
      <DataTable<ServiceNowTableCheck>
        columns={buildServiceNowTableColumns()}
        data={[
          { ...check, table: "a", status: "readable", rows: 1234 },
          { ...check, table: "b", status: "readable", rows: 5, partial: true },
          { ...check, table: "c", status: "not_allowed", rows: 0 },
          { ...check, table: "d", status: "not_found" },
        ]}
        embedded
      />
    ))
    expect(await screen.findByText("Readable")).toBeTruthy()
    for (const label of ["Partly readable", "Not allowed", "Not found"])
      expect(screen.getByText(label).dataset.variant).toBeTruthy()
    expect(screen.getByText((1234).toLocaleString())).toBeTruthy()
    expect(screen.queryByText("0")).toBeNull()
  })

  it("says when a connection was never tested", async () => {
    mountWithRouter(() => <ServiceNowTestBadge conn={CONN} />)
    expect(await screen.findByText("Not tested")).toBeTruthy()
  })

  const check = (
    table: string,
    label: string,
    status: ServiceNowTableCheck["status"]
  ): ServiceNowTableCheck => ({
    table,
    label,
    status,
    rows: null,
    partial: false,
    detail: "",
  })

  it("is amber only when a table the import needs is closed", async () => {
    const tables = [
      check("cmdb_ci_netgear", "Network gear", "readable"),
      check("cmn_location", "Locations", "readable"),
      check("core_company", "Companies", "not_allowed"),
    ]
    const partial = { ...CONN, last_test_status: "partial" as const }
    mountWithRouter(() => (
      <ServiceNowTestBadge
        conn={{ ...partial, last_test_tables: tables }}
        detail
      />
    ))
    expect(await screen.findByText("OK")).toBeTruthy()
    expect(screen.getByText(/Import works; Companies is missing/)).toBeTruthy()
    expect(screen.queryByText("Partial access")).toBeNull()
    cleanup()
    tables[1] = check("cmn_location", "Locations", "not_allowed")
    mountWithRouter(() => (
      <ServiceNowTestBadge conn={{ ...partial, last_test_tables: tables }} />
    ))
    expect(await screen.findByText("Partial access")).toBeTruthy()
  })
})

describe("the integration card", () => {
  it("names the owner and ships no logo", () => {
    const card = INTEGRATION_CARDS.find((c) => c.key === "servicenow_enabled")
    expect(card?.configure?.to).toBe("/servicenow")
    expect(trademarkNotice(card?.names ?? [])).toContain("ServiceNow, Inc.")
  })
})
