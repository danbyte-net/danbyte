// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { SetupState, SiteAccessRequest } from "@/lib/api"
import { mountWithRouter } from "@/components/prtg/prtg-test-utils"
import { openSetupWizard } from "@/lib/setup-events"
import { SetupWizard } from "@/components/setup/setup-wizard"
import { SiteForm } from "@/components/site-form"

import { SiteAccessDialog } from "./site-access-dialog"

// Local IT per site: the setup window's step, the Sites page's dialog and the
// Add site form's tick, all over one endpoint.

const { apiMock, meMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  meMock: { may: true },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", async (orig) => ({
  ...(await orig<object>()),
  useMe: () => ({
    me: { is_authenticated: true, perms: [], permissions: {} },
    canDo: () => meMock.may,
    canManageDeployment: meMock.may,
  }),
}))

const URL = "/api/rbac/site-access/"
const SITES = [
  { id: "n", name: "North", group: null },
  { id: "s", name: "South", group: { id: 7, name: "South IT" } },
]
let see: "all" | "own" | null = null

const SETUP = (): SetupState => ({
  auto_open: null,
  steps: ["welcome", "access", "done"],
  deployment: null,
  tenant: {
    dismissed: true,
    has_sites: true,
    interests: [],
    netbox_import: false,
    site_access: see,
  },
  interest_choices: [],
})

function answer(body: SiteAccessRequest & { preview?: boolean }) {
  const ids = body.sites === "all" ? SITES.map((s) => s.id) : (body.sites ?? [])
  const rows =
    body.mode === "one"
      ? []
      : [
          ...SITES.filter((s) => ids.includes(s.id)),
          ...(body.new_site
            ? [{ id: "", name: body.new_site, group: null }]
            : []),
        ]
  return {
    preview: !!body.preview,
    groups: rows.map((s) => ({
      action: s.group ? "reuse" : "create",
      kind: "site",
      site: { id: s.id, name: s.name },
      group_id: s.group?.id ?? null,
      name: `${s.name} IT`,
      sees: body.see ?? "all",
      edits: true,
      notes: [],
    })),
    changes: body.mode === "one" ? ["New sites get no group by default."] : [],
  }
}

beforeEach(() => {
  see = null
  meMock.may = true
  apiMock.mockReset()
  apiMock.mockImplementation(async (path, init) => {
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    if (path === URL)
      return body ? answer(body) : { see, head_office: null, sites: SITES }
    if (path.startsWith("/api/setup/checklist"))
      return { items: [], done: 0, total: 0, dismissed: false }
    if (path.startsWith("/api/setup/")) return SETUP()
    if (path === "/api/sites/" && init?.method === "POST")
      return { id: "new", name: body.name }
    return { count: 0, next: null, previous: null, results: [] }
  })
})
afterEach(cleanup)

/** What was sent to the endpoint, previews left out. */
function sent() {
  return apiMock.mock.calls
    .filter(([p, i]) => p === URL && i?.method === "POST")
    .map(([, i]) => JSON.parse(String(i!.body)))
    .filter((b) => !b.preview)
}

const button = (name: string | RegExp) =>
  screen.getByRole<HTMLButtonElement>("button", { name })

describe("the setup step", () => {
  async function openStep() {
    mountWithRouter(() => (
      <SetupWizard me={{ is_authenticated: true } as never} />
    ))
    await waitFor(() => {
      openSetupWizard()
      expect(screen.getByText("Welcome to Danbyte")).toBeTruthy()
    })
    await waitFor(() => expect(button("Continue").disabled).toBe(false))
    fireEvent.click(button("Continue"))
    await screen.findByRole("radiogroup", { name: "Who manages your sites?" })
  }

  it("defaults to one IT team, and Continue creates nothing", async () => {
    await openStep()
    const one = screen.getByRole("radio", { name: /One IT team/ })
    expect(one.getAttribute("aria-checked")).toBe("true")
    fireEvent.click(button("Continue"))
    await screen.findByText("You're set")
    expect(apiMock.mock.calls.some(([p]) => p === URL)).toBe(false)
  })

  it("Skip changes nothing even with local IT picked", async () => {
    await openStep()
    fireEvent.click(screen.getByRole("radio", { name: /Local IT/ }))
    await screen.findByText("North IT")
    fireEvent.click(button("Skip"))
    await screen.findByText("You're set")
    expect(sent()).toEqual([])
  })

  it("lists the groups, then Continue makes exactly those", async () => {
    await openStep()
    fireEvent.click(screen.getByRole("radio", { name: /Local IT/ }))
    expect(button("Continue").disabled).toBe(true)
    await screen.findByText("North IT")
    expect(screen.getByText("New")).toBeTruthy()
    expect(screen.getByText("Kept as is")).toBeTruthy()
    fireEvent.click(button("Only their own"))
    await screen.findByText("Edits North, views only its own")
    fireEvent.click(screen.getByRole("checkbox", { name: /Head office/ }))
    await waitFor(() => expect(button("Continue").disabled).toBe(false))
    fireEvent.click(button("Continue"))
    await screen.findByText("You're set")
    expect(sent()).toEqual([{ sites: "all", see: "own", head_office: true }])
  })
})

describe("Set up local IT", () => {
  const mount = (ids: string[]) =>
    mountWithRouter(() => (
      <SiteAccessDialog open onOpenChange={() => {}} siteIds={ids} />
    ))

  it("starts with every site, or the selected ones", async () => {
    mount([])
    expect(await screen.findByText("Edits North, views all sites")).toBeTruthy()
    expect(screen.getByText("Edits South, views all sites")).toBeTruthy()
    cleanup()
    mount(["n"])
    expect(await screen.findByText("Edits North, views all sites")).toBeTruthy()
    expect(screen.queryByText("Edits South, views all sites")).toBeNull()
    await waitFor(() => expect(button("Create 1 group").disabled).toBe(false))
    fireEvent.click(button("Create 1 group"))
    await waitFor(() =>
      expect(sent()).toEqual([{ sites: ["n"], see: "all", head_office: false }])
    )
  })

  it("has nothing to create when every group exists", async () => {
    mount(["s"])
    await screen.findByText("Kept as is")
    expect(button("Save").disabled).toBe(true)
  })
})

describe("the Add site form", () => {
  const mount = () =>
    mountWithRouter(() => <SiteForm onSaved={() => {}} onCancel={() => {}} />)
  const tick = () =>
    screen.findByRole("checkbox", { name: "Create a local IT group" })
  const type = (name: string) =>
    fireEvent.change(screen.getByPlaceholderText("dc-fra-01"), {
      target: { value: name },
    })
  const posted = () =>
    apiMock.mock.calls.some(
      ([p, i]) => p === "/api/sites/" && i?.method === "POST"
    )

  it("is off unless the tenant chose local IT", async () => {
    mount()
    expect((await tick()).getAttribute("aria-checked")).toBe("false")
    type("East")
    fireEvent.click(button("Create site"))
    await waitFor(() => expect(posted()).toBe(true))
    expect(sent()).toEqual([])
  })

  it("is on with the tenant's choice, previews and makes the group", async () => {
    see = "own"
    mount()
    const box = await tick()
    await waitFor(() => expect(box.getAttribute("aria-checked")).toBe("true"))
    type("East")
    expect(await screen.findByText("East IT")).toBeTruthy()
    fireEvent.click(button("Create site"))
    await waitFor(() =>
      expect(sent()).toEqual([{ sites: ["new"], see: "own", remember: false }])
    )
  })

  it("is not offered to someone who may not make groups", async () => {
    meMock.may = false
    mount()
    await screen.findByPlaceholderText("dc-fra-01")
    expect(screen.queryByText("Create a local IT group")).toBeNull()
  })
})
