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
const openMenu = () =>
  fireEvent.pointerDown(button("Move to…"), { button: 0, ctrlKey: false })
/** Through the menu: a part of it, then the place. */
const moveTo = async (part: string, name: string) => {
  openMenu()
  const sub = await screen.findByRole("menuitem", { name: part })
  fireEvent.keyDown(sub, { key: "ArrowRight" })
  fireEvent.click(await screen.findByRole("menuitem", { name }))
}
const drawing = () => screen.getByRole("group", { name: /^Cables in/ })
/** Drag a cable by its port. jsdom has no layout: the drawing is at 0, 0. */
const dragTo = (id: string, x: number, y: number) => {
  const svg = drawing()
  const port = svg.querySelector(`g[data-cable="${id}"] rect`) as Element
  const opts = { pointerId: 1, button: 0, bubbles: true }
  fireEvent.pointerDown(port, { ...opts, clientX: 200, clientY: 30 })
  fireEvent.pointerMove(svg, { ...opts, clientX: x, clientY: y })
  fireEvent.pointerUp(svg, { ...opts, clientX: x, clientY: y })
}
const gapAt = (name: string) => {
  const g = drawing().querySelector(`[data-gap="${name}"]`) as Element
  return [
    Number(g.getAttribute("x")) + Number(g.getAttribute("width")) / 2,
    Number(g.getAttribute("y")) + 8,
  ] as const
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
  it("says the path of each cable", async () => {
    await open()
    expect(screen.getByText("6 cables")).toBeTruthy()
    expect(screen.getByText("sw1 Gic1 → Top 1 → Left → pp1")).toBeTruthy()
  })

  it("moves one to another opening and saves it", async () => {
    await open()
    expect((button("Save") as HTMLButtonElement).disabled).toBe(true)
    tick("CBL-c1")
    await moveTo("Opening at the top", "Top 3")
    expect(screen.getByText("sw1 Gic1 → Top 3 → Left → pp1")).toBeTruthy()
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

  it("moves one that is dragged to an opening or out to a side", async () => {
    await open()
    dragTo("c1", ...gapAt("top:2"))
    expect(screen.getByText("sw1 Gic1 → Top 2 → Left → pp1")).toBeTruthy()
    dragTo("c1", 880, gapAt("top:1")[1] + 20)
    expect(screen.getByText("sw1 Gic1 → Top 2 → Right → pp1")).toBeTruthy()
    // Also one whose route was set by hand before.
    dragTo("m1", 10, gapAt("top:1")[1] + 20)
    expect(screen.getByText("sw1 Gim1 → Top 1 → Left → pp1")).toBeTruthy()
  })

  it("picks a cable that is pressed in the drawing", async () => {
    await open()
    dragTo("c2", 200, 30)
    expect(screen.getByText("1 chosen")).toBeTruthy()
  })

  it("names a bundle on its side", async () => {
    await open()
    const right = screen.getAllByRole("textbox", { name: /Name of bundle 1/ })
    fireEvent.change(right[1], { target: { value: "Uplinks" } })
    fireEvent.blur(right[1])
    fireEvent.click(button("Save"))
    await waitFor(() =>
      expect(sent()?.bundles).toMatchObject([
        { name: "Uplinks", way_out: "right", cables: ["c4", "m1"] },
      ])
    )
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
    await moveTo("Opening at the top", "Top 2")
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
