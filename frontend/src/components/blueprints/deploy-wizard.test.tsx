// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import { ApiError } from "@/lib/api"
import type {
  Blueprint,
  BlueprintParameter,
  BlueprintPlan,
  BlueprintPlanObject,
} from "@/lib/api"
import {
  DeployBlueprintWizard,
  deploySteps,
  groupByKind,
  initialValues,
  localError,
  valuesToSend,
  withAdopt,
  withOverride,
} from "./deploy-wizard"

// The Deploy wizard (#542): fewest steps, defaults filled in, a plain review,
// a conflict that says what changed and shows the fresh review, and links to
// what was made.

const { apiMock, apiAllMock, toastMock, navigateMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  apiAllMock: vi.fn<(path: string) => Promise<unknown>>(),
  toastMock: vi.fn(),
  navigateMock: vi.fn(),
}))
vi.mock("@/components/planning/plan-details-store", () => ({
  askPlanDetails: () =>
    Promise.resolve({
      title: "",
      plannedFor: "2027-01-04",
      responsible: 7,
      taskId: null,
      boardId: null,
    }),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("@/lib/api-all", () => ({ apiAll: apiAllMock }))
vi.mock("@/lib/api-toast", () => ({ apiErrorToast: toastMock }))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: { perms: [], permissions: {}, is_superuser: true, datetime: null },
    canDo: () => true,
    humanIds: false,
  }),
}))
vi.mock("@/lib/use-working-site", () => ({
  useWorkingSite: () => ({ site: null }),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useNavigate: () => navigateMock,
  Link: ({
    to,
    params,
    children,
  }: {
    to: string
    params?: { id?: string }
    children: React.ReactNode
  }) => <a href={to.replace("$id", params?.id ?? "")}>{children}</a>,
}))

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}

const param = (over: Partial<BlueprintParameter>): BlueprintParameter => ({
  name: "code",
  type: "text",
  label: "Site code",
  help: "",
  required: false,
  default: null,
  ...over,
})

const blueprint: Blueprint = {
  id: "b1",
  numid: 1,
  name: "Branch",
  slug: "branch",
  description: "",
  body: "",
  version: 3,
  parameters: [
    param({ name: "code", default: "AMS" }),
    param({ name: "switches", type: "integer", label: "Switches", default: 2 }),
  ],
  summary: { rack: 1, device: 2 },
  summary_text: "1 rack · 2 devices",
  owning_site: null,
  deployment_count: 0,
  can_deploy: true,
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
}

const row = (over: Partial<BlueprintPlanObject>): BlueprintPlanObject => ({
  kind: "rack",
  ref: "r1",
  where: "objects[1]",
  name: "AMS-R1",
  detail: [["Height", "42U"]],
  errors: [],
  id: null,
  object_type: "",
  role: "created",
  notes: [],
  ...over,
})

const plan = (over: Partial<BlueprintPlan> = {}): BlueprintPlan => ({
  ok: true,
  token: "t1",
  errors: [],
  value_errors: {},
  objects: [
    row({}),
    row({ kind: "device", ref: "sw1", where: "objects[2]", name: "AMS-SW1" }),
  ],
  summary: { rack: 1, device: 1 },
  summary_text: "1 rack · 1 device",
  counts: {},
  parts: { devices: [], racks: [], cables: [] },
  checks: [],
  ...over,
})

function renderWizard() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={qc}>
      <DeployBlueprintWizard
        open
        onOpenChange={() => {}}
        blueprintId="b1"
        siteId="s1"
      />
    </QueryClientProvider>
  )
}

/** Press a footer button once it is enabled (the blueprint has loaded).
 * The footer comes after the step rail, whose steps are buttons too. */
async function press(name: string) {
  const b = (await screen.findAllByRole("button", { name })).at(-1)!
  await waitFor(() => expect((b as HTMLButtonElement).disabled).toBe(false))
  fireEvent.click(b)
}

const bodyOf = (call: number) =>
  JSON.parse(apiMock.mock.calls[call][1]?.body as string)

describe("deploy wizard helpers", () => {
  it("leaves out the steps with nothing to ask", () => {
    expect(deploySteps(false, blueprint)).toEqual([
      "blueprint",
      "where",
      "settings",
      "review",
    ])
    expect(deploySteps(true, { parameters: [] })).toEqual(["where", "review"])
  })

  it("starts from the defaults and sends only what is filled in", () => {
    const params = [
      param({ name: "code", default: "AMS" }),
      param({ name: "lab", type: "boolean", default: null }),
      param({ name: "gw", type: "ip" }),
    ]
    const v = initialValues(params)
    expect(v).toEqual({ code: "AMS", lab: false, gw: "" })
    expect(valuesToSend(v)).toEqual({ code: "AMS", lab: false })
  })

  it("says what is wrong before the server does", () => {
    const n = param({ type: "integer", min: 1, max: 8 })
    expect(localError(n, "0")).toBe("At least 1")
    expect(localError(n, "9")).toBe("At most 8")
    expect(localError(n, "x")).toBe("A whole number")
    expect(localError(n, "")).toBeUndefined()
    const t = param({ pattern: "[A-Z]{3}" })
    expect(localError(t, "ams")).toBe("Doesn't match [A-Z]{3}")
    expect(localError(t, "AMS")).toBeUndefined()
  })

  it("groups the review by kind in the order things are made", () => {
    const g = groupByKind(plan().objects)
    expect(g.map(([k, rows]) => [k, rows.length])).toEqual([
      ["rack", 1],
      ["device", 1],
    ])
  })
})

describe("review choices", () => {
  const none = { overrides: {}, adopt: [] }
  const picked = {
    value: "10.0.1.0/24",
    within: "10.0.0.0/16",
    override: false,
  }
  it("keeps a typed value and drops an empty one or the pick itself", () => {
    const c = withOverride(none, "w", " 10.0.9.0/24 ", picked)
    expect(c.overrides).toEqual({ w: "10.0.9.0/24" })
    expect(withOverride(c, "w", "", picked).overrides).toEqual({})
    expect(withOverride(c, "w", "10.0.1.0/24", picked).overrides).toEqual({})
  })
  it("adopts a row once and lets it go again", () => {
    const c = withAdopt(withAdopt(none, "a", true), "a", true)
    expect(c.adopt).toEqual(["a"])
    expect(withAdopt(c, "a", false).adopt).toEqual([])
  })
})

describe("DeployBlueprintWizard", () => {
  beforeEach(() => {
    globalThis.ResizeObserver = ResizeObserverStub
    apiMock.mockReset()
    apiAllMock.mockReset()
    toastMock.mockReset()
    apiAllMock.mockImplementation(async (path: string) =>
      path.startsWith("/api/sites/")
        ? { results: [{ id: "s1", name: "Amsterdam" }] }
        : { results: [] }
    )
  })
  afterEach(cleanup)

  it("goes from the site to the review with the defaults, and applies", async () => {
    apiMock.mockImplementation(async (path: string) => {
      if (path === "/api/blueprints/b1/") return blueprint
      if (path === "/api/blueprints/b1/plan/") return plan()
      if (path === "/api/blueprints/b1/deploy/")
        return {
          ...plan(),
          objects: [
            row({ id: "r-1", object_type: "api.rack" }),
            row({
              kind: "device",
              name: "AMS-SW1",
              id: "d-1",
              object_type: "api.device",
            }),
          ],
          deployment: {
            id: "dep1",
            blueprint_name: "Branch",
            site: { id: "s1", name: "Amsterdam" },
            cause: "Deployed from blueprint Branch v3 (deployment #1)",
          },
        }
      throw new Error(`unexpected ${path}`)
    })
    renderWizard()

    // Opened from the blueprint: no Blueprint step; the site is prefilled.
    expect(await screen.findByText("Where does it go?")).toBeTruthy()
    expect(screen.queryByRole("button", { name: /^Blueprint$/ })).toBeNull()
    await press("Continue")

    // Settings start from the defaults.
    expect(await screen.findByDisplayValue("AMS")).toBeTruthy()
    expect(screen.getByDisplayValue("2")).toBeTruthy()
    await press("Review")

    // The review lists what will be made, in plain words.
    expect(await screen.findByText("AMS-R1")).toBeTruthy()
    expect(screen.getByText("AMS-SW1")).toBeTruthy()
    expect(screen.getByText("1 rack · 1 device")).toBeTruthy()
    expect(bodyOf(1)).toEqual({
      site_id: "s1",
      location_id: null,
      values: { code: "AMS", switches: "2" },
      overrides: {},
      adopt: [],
    })

    fireEvent.click(screen.getByRole("button", { name: "Apply" }))
    expect(await screen.findByText("Deployed")).toBeTruthy()
    expect(bodyOf(2).token).toBe("t1")
    // Straight to what was made.
    expect(screen.getByText("AMS-R1").closest("a")?.getAttribute("href")).toBe(
      "/racks/r-1"
    )
    expect(
      screen.getByText("Open deployment").closest("a")?.getAttribute("href")
    ).toBe("/blueprint-deployments/dep1")
  })

  it("names the rack warnings once before it applies", async () => {
    apiMock.mockImplementation(async (path: string) => {
      if (path === "/api/blueprints/b1/") return blueprint
      if (path === "/api/blueprints/b1/plan/")
        return plan({
          checks: [
            {
              rack: { id: null, name: "AMS-R1" },
              kind: "power",
              level: "warning",
              text: "Power 7.2 kW of 6.0 kW",
              used: 7200,
              limit: 6000,
            },
            {
              rack: { id: null, name: "AMS-R1" },
              kind: "weight",
              level: "info",
              text: "No max weight",
              used: null,
              limit: null,
            },
          ],
          parts: {
            devices: [
              {
                manufacturer: "Cisco",
                model: "C9300",
                count: 1,
                u_each: 1,
                u_total: 1,
              },
            ],
            racks: [],
            cables: [],
          },
        })
      if (path === "/api/blueprints/b1/deploy/")
        return {
          ...plan(),
          deployment: {
            id: "dep1",
            blueprint_name: "Branch",
            site: { id: "s1", name: "Amsterdam" },
          },
        }
      throw new Error(`unexpected ${path}`)
    })
    renderWizard()
    await press("Continue")
    await press("Review")
    // The checks and the parts are on the review.
    expect(await screen.findByText("Power 7.2 kW of 6.0 kW")).toBeTruthy()
    expect(screen.getByText("No max weight")).toBeTruthy()
    expect(screen.getByText("Cisco C9300")).toBeTruthy()

    fireEvent.click(screen.getByRole("button", { name: "Apply" }))
    expect(await screen.findByText("Apply with warnings?")).toBeTruthy()
    expect(screen.getByText("AMS-R1: Power 7.2 kW of 6.0 kW")).toBeTruthy()
    expect(screen.queryByText("AMS-R1: No max weight")).toBeNull()
    expect(apiMock.mock.calls.some(([p]) => p.endsWith("/deploy/"))).toBe(false)

    fireEvent.click(screen.getAllByRole("button", { name: "Apply" }).at(-1)!)
    expect(await screen.findByText("Deployed")).toBeTruthy()
  })

  it("stages the reviewed deploy as a planned change", async () => {
    apiMock.mockImplementation(async (path: string) => {
      if (path === "/api/blueprints/b1/") return blueprint
      if (path === "/api/blueprints/b1/plan/") return plan()
      if (path === "/api/blueprints/b1/stage/")
        return {
          deployment: { id: "dep9" },
          planned_change: { id: "pc1", title: "Deploy Branch at Amsterdam" },
        }
      throw new Error(`unexpected ${path}`)
    })
    renderWizard()
    await press("Continue")
    await press("Review")
    expect(await screen.findByText("AMS-R1")).toBeTruthy()
    await press("Stage as planned")
    await waitFor(() =>
      expect(navigateMock).toHaveBeenCalledWith({
        to: "/blueprint-deployments/$id",
        params: { id: "dep9" },
      })
    )
    expect(bodyOf(2)).toMatchObject({
      site_id: "s1",
      token: "t1",
      task: null,
      planned_for: "2027-01-04",
      responsible: 7,
    })
  })

  it("chooses the only blueprint there is and starts at the page's site", async () => {
    apiAllMock.mockImplementation(async (path: string) => {
      if (path.startsWith("/api/sites/"))
        return {
          results: [
            { id: "s1", name: "Amsterdam" },
            { id: "s2", name: "Berlin" },
          ],
        }
      if (path.startsWith("/api/blueprints/")) return { results: [blueprint] }
      return { results: [] }
    })
    apiMock.mockImplementation(async (path: string) => {
      if (path === "/api/blueprints/b1/") return blueprint
      throw new Error(`unexpected ${path}`)
    })
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
      <QueryClientProvider client={qc}>
        <DeployBlueprintWizard open onOpenChange={() => {}} siteId="s2" />
      </QueryClientProvider>
    )
    expect(await screen.findByText("Choose a blueprint")).toBeTruthy()
    expect(apiAllMock).toHaveBeenCalledWith("/api/blueprints/?site=s2")
    await press("Continue")
    expect(await screen.findByText("Where does it go?")).toBeTruthy()
    expect(await screen.findByText("Berlin")).toBeTruthy()
  })

  it("explains a conflict and shows the fresh review to apply", async () => {
    let deploys = 0
    apiMock.mockImplementation(async (path: string) => {
      if (path === "/api/blueprints/b1/") return blueprint
      if (path === "/api/blueprints/b1/plan/") return plan()
      if (path === "/api/blueprints/b1/deploy/") {
        deploys += 1
        throw new ApiError(409, {
          detail:
            "The blueprint or something it uses changed since the review.",
          reason:
            "The blueprint or something it uses changed since the review.",
          plan: plan({
            token: "t2",
            objects: [row({ name: "AMS-R9" })],
            summary_text: "1 rack",
          }),
        })
      }
      throw new Error(`unexpected ${path}`)
    })
    renderWizard()
    await press("Continue")
    await press("Review")
    await press("Apply")

    expect(
      await screen.findByText(
        "The blueprint or something it uses changed since the review."
      )
    ).toBeTruthy()
    expect(screen.getByText(/The review below is fresh/)).toBeTruthy()
    expect(screen.getByText("AMS-R9")).toBeTruthy()
    expect(toastMock).not.toHaveBeenCalled()
    expect(deploys).toBe(1)

    // Applying again sends the fresh review's token.
    fireEvent.click(screen.getAllByRole("button", { name: "Apply" }).at(-1)!)
    await waitFor(() => expect(deploys).toBe(2))
    expect(bodyOf(apiMock.mock.calls.length - 1).token).toBe("t2")
  })

  it("sends a refused setting back to its field", async () => {
    apiMock.mockImplementation(async (path: string) => {
      if (path === "/api/blueprints/b1/") return blueprint
      if (path === "/api/blueprints/b1/plan/")
        return plan({
          ok: false,
          token: "",
          value_errors: { code: "Too long." },
        })
      throw new Error(`unexpected ${path}`)
    })
    renderWizard()
    await press("Continue")
    await press("Review")
    expect(await screen.findByText("Too long.")).toBeTruthy()
    expect(screen.getByText("Settings", { selector: "h2" })).toBeTruthy()
  })

  it("keeps Apply off while the review has problems", async () => {
    apiMock.mockImplementation(async (path: string) => {
      if (path === "/api/blueprints/b1/") return blueprint
      if (path === "/api/blueprints/b1/plan/")
        return plan({
          ok: false,
          token: "",
          objects: [row({ errors: ["AMS-R1 already exists."] })],
        })
      throw new Error(`unexpected ${path}`)
    })
    renderWizard()
    await press("Continue")
    await press("Review")
    expect(await screen.findByText("AMS-R1 already exists.")).toBeTruthy()
    expect(screen.getByText("1 problem")).toBeTruthy()
    expect(
      (
        screen
          .getAllByRole("button", { name: "Apply" })
          .at(-1) as HTMLButtonElement
      ).disabled
    ).toBe(true)
  })

  it("says what is new, existing, changed or adopted, and sends picks and adoptions", async () => {
    const reviewed = plan({
      objects: [
        row({
          kind: "vlan",
          where: "objects[1] vlan",
          name: "99 mgmt",
          errors: ["99 mgmt already exists here."],
          adoptable: true,
        }),
        row({
          kind: "prefix",
          where: "objects[2] prefix",
          name: "10.0.1.0/24",
          picked: {
            value: "10.0.1.0/24",
            within: "10.0.0.0/16",
            override: false,
          },
        }),
        row({
          kind: "device",
          where: "existing api.device d9",
          name: "AMS-CORE",
          role: "changed",
          id: "d9",
          notes: ["Te1/1/1 cabled to AMS-SW01 Gi1/0/48"],
        }),
      ],
      counts: { changed: 1 },
    })
    apiMock.mockImplementation(async (path: string) => {
      if (path === "/api/blueprints/b1/") return blueprint
      if (path === "/api/blueprints/b1/plan/") return reviewed
      throw new Error(`unexpected ${path}`)
    })
    renderWizard()
    await press("Continue")
    await press("Review")
    expect(await screen.findByText("AMS-CORE")).toBeTruthy()
    expect(screen.getByText("Changed")).toBeTruthy()
    expect(screen.getByText("Te1/1/1 cabled to AMS-SW01 Gi1/0/48")).toBeTruthy()
    expect(screen.getByText(/changes 1/)).toBeTruthy()
    expect(screen.getByText("Next free in 10.0.0.0/16")).toBeTruthy()

    fireEvent.click(screen.getByRole("button", { name: "Adopt" }))
    await waitFor(() => expect(apiMock.mock.calls.length).toBe(3))
    expect(bodyOf(2).adopt).toEqual(["objects[1] vlan"])

    const input = screen.getByLabelText("Value for objects[2] prefix")
    fireEvent.change(input, { target: { value: "10.0.9.0/24" } })
    fireEvent.blur(input)
    await waitFor(() => expect(apiMock.mock.calls.length).toBe(4))
    expect(bodyOf(3).overrides).toEqual({ "objects[2] prefix": "10.0.9.0/24" })
    expect(bodyOf(3).adopt).toEqual(["objects[1] vlan"])
  })
})
