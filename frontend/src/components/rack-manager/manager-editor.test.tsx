// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import { ApiError } from "@/lib/api"

import { ManagerEditorDialog } from "./manager-editor"
import { manager } from "./manager-fixture"

// The cables of a manager: chosen in the drawing or the list, moved with the
// menu, undone, and saved with one PUT.

const { apiMock, success, info } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  success: vi.fn(),
  info: vi.fn(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("sonner", () => ({ toast: { success, info, error: vi.fn() } }))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useBlocker: () => ({ status: "idle" }),
}))

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
;(globalThis as unknown as Record<string, unknown>).ResizeObserver =
  ResizeObserverStub
Element.prototype.scrollIntoView = () => {}
Element.prototype.hasPointerCapture = () => false
Element.prototype.setPointerCapture = () => {}
Element.prototype.releasePointerCapture = () => {}

const onClose = vi.fn()
const open = async (canEdit = true) => {
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <ManagerEditorDialog pathway="row" canEdit={canEdit} onClose={onClose} />
    </QueryClientProvider>
  )
  return screen.findByText(/Cables in CM-1 U20|No cables through it/)
}
const button = (name: string) => screen.getByRole("button", { name })
const tick = (label: string) =>
  fireEvent.click(screen.getByRole("checkbox", { name: new RegExp(label) }))
const moveTo = async (name: string) => {
  fireEvent.pointerDown(button("Move to…"), { button: 0, ctrlKey: false })
  fireEvent.click(await screen.findByRole("menuitem", { name }))
}
const sent = () => {
  const put = apiMock.mock.calls.find(([, i]) => i?.method === "PUT")
  return put && JSON.parse(put[1]?.body as string)
}

beforeEach(() => {
  apiMock.mockReset().mockResolvedValue(manager())
  onClose.mockReset()
  info.mockReset()
})
afterEach(cleanup)

describe("the cables of a manager", () => {
  it("moves one to another opening and saves it", async () => {
    await open()
    expect(screen.getByText("6 cables in Top 1")).toBeTruthy()
    expect((button("Save") as HTMLButtonElement).disabled).toBe(true)
    tick("CBL-c1")
    await moveTo("Top 3")
    expect(screen.getByText("1 cable in Top 3")).toBeTruthy()
    fireEvent.click(button("Undo"))
    expect((button("Save") as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(button("Redo"))
    fireEvent.click(button("Save"))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(apiMock.mock.calls.at(-1)?.[0]).toBe(
      "/api/rack-pathways/row/cables/"
    )
    expect(sent()).toEqual({
      version: "v1",
      openings: { c1: { A: "top:3" } },
      ways_out: {},
      bundles: [],
    })
  })

  it("leads one out the other way, and says why another stays", async () => {
    await open()
    const ways = screen.getByRole("group", { name: "Ways out" })
    fireEvent.click(
      within(ways.parentElement as HTMLElement).getByRole("button", {
        name: /^Right/,
      })
    )
    expect(screen.getByText("2 cables in Right")).toBeTruthy()
    tick("CBL-m1")
    fireEvent.pointerDown(button("Move to…"), { button: 0, ctrlKey: false })
    const left = await screen.findByRole("group", { name: "Left" })
    fireEvent.click(within(left).getByRole("menuitem", { name: "New bundle" }))
    expect(info.mock.calls[0][0]).toMatch(/CBL-m1 was set by hand/)
    expect((button("Save") as HTMLButtonElement).disabled).toBe(true)
  })

  it("puts everything back to automatic", async () => {
    apiMock.mockResolvedValue(
      manager({
        bundles: [{ id: "b", name: "", way_out: "left", cables: ["c1"] }],
      })
    )
    await open()
    fireEvent.click(button("All automatic"))
    fireEvent.click(button("Save"))
    await waitFor(() => expect(sent()).toMatchObject({ bundles: [] }))
  })

  it("offers to load it again after somebody else saved", async () => {
    await open()
    tick("CBL-c1")
    await moveTo("Top 2")
    apiMock.mockRejectedValue(new ApiError(409, {}, "Conflict"))
    fireEvent.click(button("Save"))
    await screen.findByText(/was changed since you opened it/)
    expect(button("Load it again")).toBeTruthy()
    expect(onClose).not.toHaveBeenCalled()
  })

  it("is only to look at without the right to change it", async () => {
    await open(false)
    for (const name of ["Save", "Undo", "Move to…", "All automatic"])
      expect(screen.queryByRole("button", { name })).toBeNull()
    expect(screen.queryByRole("checkbox")).toBeNull()
  })

  it("says so when there are no cables", async () => {
    apiMock.mockResolvedValue(manager({ cables: [] }))
    await open()
  })
})
