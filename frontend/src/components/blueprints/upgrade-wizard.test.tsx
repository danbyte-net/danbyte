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
import type {
  BlueprintParameter,
  BlueprintUpgradePlan,
  BlueprintUpgradeRow,
} from "@/lib/api"
import {
  NO_UPGRADE_CHOICES,
  UpgradeDeploymentWizard,
  removals,
  upgradeGroups,
  upgradeInitialValues,
  upgradeSteps,
  withTick,
} from "./upgrade-wizard"

// The Upgrade wizard: the safe choices by default (a hand edit kept,
// nothing gone deleted), new settings only, and a review that shows every
// change before it happens.

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("@/lib/api-toast", () => ({ apiErrorToast: vi.fn() }))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: { perms: [], permissions: {}, is_superuser: true, datetime: null },
    canDo: () => true,
    humanIds: false,
  }),
}))
vi.mock("@/components/planning/plan-details-store", () => ({
  askPlanDetails: () => Promise.resolve(null),
}))

function row(over: Partial<BlueprintUpgradeRow>): BlueprintUpgradeRow {
  return {
    key: "k",
    state: "same",
    kind: "rack",
    ref: "",
    where: "objects[1] rack",
    name: "AMS-R1",
    detail: [],
    errors: [],
    id: null,
    object_type: "api.rack",
    role: "created",
    notes: [],
    match: "",
    fields: [],
    conflicts: [],
    ...over,
  }
}

const floor: BlueprintParameter = {
  name: "floor",
  type: "text",
  label: "Floor",
  required: false,
  default: "1",
} as BlueprintParameter

function plan(over: Partial<BlueprintUpgradePlan> = {}): BlueprintUpgradePlan {
  return {
    ok: true,
    token: "t",
    problem: "",
    errors: [],
    value_errors: {},
    from_version: 1,
    to_version: 2,
    parameters: [],
    values: { code: "AMS" },
    rows: [],
    others: [],
    counts: {},
    summary: {},
    summary_text: "",
    parts: { devices: [], racks: [], cables: [] },
    checks: [],
    includes: [],
    ...over,
  }
}

describe("upgrade defaults", () => {
  it("ticks nothing to begin with", () => {
    expect(NO_UPGRADE_CHOICES).toEqual({
      overrides: {},
      adopt: [],
      overwrite: [],
      remove: [],
    })
  })

  it("asks for settings only when the new version has new ones", () => {
    expect(upgradeSteps(plan())).toEqual(["review"])
    expect(upgradeSteps(plan({ parameters: [floor] }))).toEqual([
      "settings",
      "review",
    ])
  })

  it("prefills a kept value over the default", () => {
    expect(upgradeInitialValues([floor], {})).toEqual({ floor: "1" })
    expect(upgradeInitialValues([floor], { floor: 3 })).toEqual({
      floor: "3",
    })
  })

  it("groups rows in review order, same last", () => {
    const rows = [
      row({ key: "a", state: "same" }),
      row({ key: "b", state: "gone" }),
      row({ key: "c", state: "new" }),
      row({ key: "d", state: "conflict" }),
    ]
    expect(upgradeGroups(rows).map(([s]) => s)).toEqual([
      "new",
      "conflict",
      "gone",
      "same",
    ])
  })

  it("deletes only gone rows that are ticked", () => {
    const p = plan({
      rows: [
        row({ key: "a", state: "gone", name: "kept", remove: false }),
        row({ key: "b", state: "gone", name: "ticked", remove: true }),
      ],
    })
    expect(removals(p)).toEqual(["ticked"])
    expect(withTick(["a"], "b", true)).toEqual(["a", "b"])
    expect(withTick(["a", "b"], "a", false)).toEqual(["b"])
  })
})

describe("UpgradeDeploymentWizard", () => {
  beforeEach(() => apiMock.mockReset())
  afterEach(cleanup)

  function mount() {
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    return render(
      <QueryClientProvider client={qc}>
        <UpgradeDeploymentWizard
          open
          onOpenChange={() => {}}
          deploymentId="d1"
          label="Branch at Amsterdam"
        />
      </QueryClientProvider>
    )
  }

  it("reviews with nothing ticked and shows every change", async () => {
    apiMock.mockResolvedValue(
      plan({
        counts: { changed: 1, conflict: 1, gone: 1, same: 1 },
        rows: [
          row({
            key: "r",
            state: "changed",
            name: "AMS-R1",
            fields: [
              { field: "name", label: "Name", from: "AMS-R1", to: "AMS-RACK1" },
            ],
          }),
          row({
            key: "c",
            state: "conflict",
            name: "AMS-R2",
            conflicts: [
              {
                field: "u_height",
                label: "Height",
                from: "45",
                to: "48",
                was: "42",
              },
            ],
          }),
          row({
            key: "g",
            state: "gone",
            name: "10.9.0.10/24",
            kind: "ip",
            removable: true,
          }),
          row({ key: "s", state: "same", name: "AMS-SW01", kind: "device" }),
        ],
      })
    )
    mount()
    await screen.findByText("AMS-RACK1", { exact: false })
    const sent = JSON.parse(String(apiMock.mock.calls[0][1]?.body))
    expect(apiMock.mock.calls[0][0]).toBe(
      "/api/blueprint-deployments/d1/upgrade-plan/"
    )
    expect(sent).toMatchObject({ overwrite: [], remove: [], adopt: [] })
    const overwrite = screen.getByRole("checkbox", {
      name: "Overwrite the hand edit",
    })
    const remove = screen.getByRole("checkbox", { name: "Delete it" })
    expect(
      overwrite.getAttribute("aria-checked") ??
        String((overwrite as HTMLInputElement).checked)
    ).not.toBe("true")
    expect(
      remove.getAttribute("aria-checked") ??
        String((remove as HTMLInputElement).checked)
    ).not.toBe("true")
    expect(screen.getByText("Conflicts · 1")).toBeTruthy()
    expect(screen.getByText(/edited by\s+hand to/)).toBeTruthy()
    // Ticking a conflict asks the server again with it.
    fireEvent.click(overwrite)
    await waitFor(() => expect(apiMock).toHaveBeenCalledTimes(2))
    const again = JSON.parse(String(apiMock.mock.calls[1][1]?.body))
    expect(again.overwrite).toEqual(["c"])
    expect(again.remove).toEqual([])
  })

  it("asks for a new setting first, prefilled", async () => {
    apiMock.mockResolvedValue(plan({ parameters: [floor] }))
    mount()
    const input = await screen.findByLabelText("Floor")
    expect((input as HTMLInputElement).value).toBe("1")
    expect(screen.getByText("New settings")).toBeTruthy()
  })
})
