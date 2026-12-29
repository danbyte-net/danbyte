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
import { CableForm } from "./cable-form"

const { apiMock, saveMock, rights } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  saveMock: vi.fn(),
  // What the signed-in person may do: "type:action" keys.
  rights: { held: new Set<string>(["cable:add", "plannedchange:add"]) },
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    canDo: (type: string, action: string) =>
      rights.held.has(`${type}:${action}`),
  }),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("@/lib/save-object", () => ({
  useSaveObject: () => saveMock,
  usePlanTarget: () => null,
  PlanStaged: class PlanStaged extends Error {},
}))
// The pickers are covered on their own; here an end is just its port ids.
vi.mock("@/components/cable-endpoint-picker", () => ({
  CableEndpointPicker: ({
    label,
    value,
  }: {
    label: string
    value: { id: string }[]
  }) => (
    <output data-testid={`end-${label}-${value.length}`}>
      {value.map((v) => v.id).join(",") || "none"}
    </output>
  ),
}))
vi.mock("@/components/cable-type-picker", () => ({
  CableTypePicker: ({ onPick }: { onPick: (c: unknown) => void }) => (
    <button
      type="button"
      onClick={() =>
        onPick({
          cable_type: { id: "t1", name: "Cat6A patch" },
          medium: "cat6a",
          color: "#2563eb",
          length: "2",
          length_unit: "m",
          fiber_count: null,
        })
      }
    >
      Pick the type
    </button>
  ),
}))
vi.mock("@/components/custom-field-inputs", () => ({
  CustomFieldInputs: () => null,
}))

afterEach(cleanup)

const page = <T,>(results: T[]) => ({ count: results.length, results })

const term = (id: string, name: string, device: string) => ({
  kind: "interface" as const,
  id,
  name,
  device: { id: device, name: device },
})

function cable(id: string, a: string, b: string) {
  const n = (x: string) => x.replace(/^[a-z]+/, "")
  return {
    id,
    a_terminations: [term(a, `Gi1/0/${n(a)}`, "sw1")],
    b_terminations: [term(b, `Eth1/${n(b)}`, "sw2")],
  }
}

function renderForm(onSaved = vi.fn(), onProposed?: () => void) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <CableForm
        initialA={[{ kind: "interface", id: "g1" }]}
        initialB={[{ kind: "interface", id: "e1" }]}
        onSaved={onSaved}
        onProposed={onProposed}
        onCancel={vi.fn()}
      />
    </QueryClientProvider>
  )
  return onSaved
}

describe("CableForm - save and add another (#454)", () => {
  beforeEach(() => {
    rights.held = new Set(["cable:add", "plannedchange:add"])
    apiMock.mockReset()
    saveMock.mockReset()
    apiMock.mockImplementation((path: string) => {
      if (path.startsWith("/api/interfaces/?device=sw1"))
        return Promise.resolve(
          page([
            { id: "g2", name: "Gi1/0/2", cable: null },
            { id: "g1", name: "Gi1/0/1", cable: { id: "c1" } },
            { id: "g3", name: "Gi1/0/3", cable: null },
          ])
        )
      if (path.startsWith("/api/interfaces/?device=sw2"))
        return Promise.resolve(
          page([
            { id: "e1", name: "Eth1/1", cable: { id: "c1" } },
            { id: "e2", name: "Eth1/2", cable: null },
          ])
        )
      if (path.startsWith("/api/")) return Promise.resolve(page([]))
      return new Promise(() => {})
    })
  })

  it("keeps the dialog open and moves both ends to the next free port", async () => {
    saveMock.mockResolvedValueOnce(cable("c1", "g1", "e1"))
    const onSaved = renderForm()
    expect(screen.getAllByRole("status").map((el) => el.textContent)).toEqual([
      "g1",
      "e1",
    ])

    fireEvent.click(
      screen.getByRole("button", { name: "Save and add another" })
    )

    expect(await screen.findByText("1 cable added")).toBeTruthy()
    await waitFor(() =>
      expect(screen.getAllByRole("status").map((el) => el.textContent)).toEqual(
        ["g2", "e2"]
      )
    )
    expect(onSaved).not.toHaveBeenCalled()
    expect(saveMock.mock.calls[0][0].payload).toMatchObject({
      a: [{ kind: "interface", id: "g1" }],
      b: [{ kind: "interface", id: "e1" }],
    })
    expect(screen.getByRole("button", { name: "Done" })).toBeTruthy()
  })

  it("fills in what the cable type knows and keeps it for the next", async () => {
    saveMock.mockResolvedValue(cable("c1", "g1", "e1"))
    renderForm()
    fireEvent.click(screen.getByRole("button", { name: "Pick the type" }))
    expect(
      screen.getByRole<HTMLButtonElement>("combobox", { name: /Medium/ })
        .disabled
    ).toBe(true)
    const next = screen.getByRole("button", { name: "Save and add another" })
    fireEvent.click(next)
    await screen.findByText("1 cable added")
    await waitFor(() =>
      expect((next as HTMLButtonElement).disabled).toBe(false)
    )
    fireEvent.click(next)
    await waitFor(() => expect(saveMock).toHaveBeenCalledTimes(2))
    for (const [call] of saveMock.mock.calls)
      expect(call.payload).toMatchObject({
        cable_type_id: "t1",
        type: "cat6a",
        color: "#2563eb",
        length: "2",
        length_unit: "m",
        outer_diameter_mm: null,
        min_bend_mm: null,
      })
  })

  it("Ctrl+Enter adds another; Enter saves and closes", async () => {
    saveMock
      .mockResolvedValueOnce(cable("c1", "g1", "e1"))
      .mockResolvedValueOnce(cable("c2", "g2", "e2"))
    const onSaved = renderForm()
    const form = document.querySelector("form")!

    fireEvent.keyDown(form, { key: "Enter", ctrlKey: true })
    expect(await screen.findByText("1 cable added")).toBeTruthy()
    expect(onSaved).not.toHaveBeenCalled()

    await waitFor(() =>
      expect(screen.getAllByRole("status")[0].textContent).toBe("g2")
    )
    fireEvent.keyDown(form, { key: "Enter" })
    fireEvent.submit(form)
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1))
  })

  it("undo deletes a cable made in this sitting", async () => {
    saveMock.mockResolvedValueOnce(cable("c1", "g1", "e1"))
    renderForm()
    fireEvent.click(
      screen.getByRole("button", { name: "Save and add another" })
    )
    await screen.findByText("1 cable added")
    fireEvent.click(screen.getByRole("button", { name: "Undo" }))
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/api/cables/c1/", {
        method: "DELETE",
      })
    )
    await waitFor(() => expect(screen.queryByText("1 cable added")).toBeNull())
  })
})

describe("CableForm - a link to another site", () => {
  beforeEach(() => {
    rights.held = new Set(["plannedchange:add"])
    apiMock.mockReset()
    saveMock.mockReset()
    apiMock.mockImplementation((path: string) => {
      if (path === "/api/planning/planned-changes/link/")
        return Promise.resolve({
          id: "p1",
          link: { far_site: { id: "s2", name: "Site B" } },
        })
      if (path.startsWith("/api/")) return Promise.resolve(page([]))
      return new Promise(() => {})
    })
  })

  it("proposes instead of creating when there is no cable right", async () => {
    const onProposed = vi.fn()
    renderForm(vi.fn(), onProposed)
    expect(
      screen.queryByRole("button", { name: "Save and add another" })
    ).toBeNull()
    expect(screen.queryByText("Many at once")).toBeNull()

    fireEvent.click(screen.getByRole("button", { name: "Propose link" }))

    await waitFor(() => expect(onProposed).toHaveBeenCalledTimes(1))
    const call = apiMock.mock.calls.find(
      ([p]) => p === "/api/planning/planned-changes/link/"
    )!
    expect(JSON.parse(String(call[1]!.body))).toMatchObject({
      a: [{ kind: "interface", id: "g1" }],
      b: [{ kind: "interface", id: "e1" }],
    })
    expect(saveMock).not.toHaveBeenCalled()
  })
})

describe("CableForm - an end at another site", () => {
  beforeEach(() => {
    rights.held = new Set(["cable:add", "plannedchange:add"])
    apiMock.mockReset()
    saveMock.mockReset()
    apiMock.mockImplementation((path: string) =>
      path.startsWith("/api/")
        ? Promise.resolve(page([]))
        : new Promise(() => {})
    )
  })

  it("offers Propose link when the refusal is about the other site", async () => {
    const { ApiError } = await vi.importActual<typeof Api>("@/lib/api")
    saveMock.mockRejectedValueOnce(
      new ApiError(403, { detail: "x", code: "cable_other_site" })
    )
    renderForm()
    fireEvent.click(
      screen.getByRole("button", { name: "Save and add another" })
    )
    expect(
      await screen.findByRole("button", { name: "Propose link" })
    ).toBeTruthy()
  })

  it("keeps the form for any other refusal", async () => {
    const { ApiError } = await vi.importActual<typeof Api>("@/lib/api")
    saveMock.mockRejectedValueOnce(new ApiError(403, { detail: "No." }))
    renderForm()
    fireEvent.click(
      screen.getByRole("button", { name: "Save and add another" })
    )
    await waitFor(() => expect(saveMock).toHaveBeenCalledTimes(1))
    expect(screen.queryByRole("button", { name: "Propose link" })).toBeNull()
  })
})
