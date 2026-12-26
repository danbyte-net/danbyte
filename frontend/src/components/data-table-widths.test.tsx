// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { DataTable, SortHeader } from "./data-table"
import type { ColumnPref, ColumnPrefData } from "@/lib/api"
import { cutCellsCss, stretchColumn } from "@/lib/column-widths"

// Column widths: dragged at a header's right edge, put back by a double click,
// Enter or Reset, saved with the layout, shown but fixed under a locked one -
// and nothing at all on a table nobody resized.

vi.mock("@/lib/api", async (orig) => {
  const real = await orig<typeof import("@/lib/api")>()
  return {
    ...real,
    api: vi.fn((path: string) =>
      path === "/api/me/"
        ? Promise.reject(new Error("signed out"))
        : Promise.resolve({})
    ),
  }
})
import { api } from "@/lib/api"

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in globalThis)) {
  globalThis.ResizeObserver = ResizeObserverStub
}

beforeEach(() => {
  // Every column is 100px wide until it is given a width.
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
    new DOMRect(0, 0, 100, 20)
  )
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.mocked(api).mockClear()
})

type Row = { id: string; a: string; b: string; c: string }
const rows: Row[] = [{ id: "1", a: "A1", b: "B1", c: "C1" }]
const col = (id: "a" | "b" | "c"): ColumnDef<Row, unknown> => ({
  id,
  accessorKey: id,
  header: ({ column }) => (
    <SortHeader column={column} label={id.toUpperCase()} />
  ),
})
const chrome = (id: string): ColumnDef<Row, unknown> => ({
  id,
  header: "",
  cell: () => "x",
  enableHiding: false,
})
const COLUMNS = [
  chrome("select"),
  col("a"),
  col("b"),
  col("c"),
  chrome("actions"),
]

function mount(
  data: ColumnPrefData | null,
  { forced = false, saved = true } = {}
) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  qc.setQueryData<ColumnPref>(["col-pref", "t"], {
    source: forced ? "tenant_forced" : data ? "user" : "none",
    is_forced: forced,
    data,
  })
  return render(
    <QueryClientProvider client={qc}>
      <DataTable
        data={rows}
        columns={COLUMNS}
        tableId={saved ? "t" : undefined}
        autoColumns={false}
        flexColumn="c"
      />
    </QueryClientProvider>
  )
}

const head = (id: string) =>
  document.querySelector<HTMLElement>(`th[data-col="${id}"]`)!
const widthOf = (id: string) => head(id).style.getPropertyValue("--cw")
const edge = (name: string) =>
  screen.getByRole("separator", { name: `Width of ${name}` })
// jsdom has no PointerEvent with coordinates.
const pointer = (el: HTMLElement, type: string, clientX: number) =>
  fireEvent(el, new MouseEvent(type, { bubbles: true, button: 0, clientX }))
function drag(name: string, dx: number) {
  const el = edge(name)
  pointer(el, "pointerdown", 500)
  pointer(el, "pointermove", 500 + dx / 2)
  pointer(el, "pointermove", 500 + dx)
  pointer(el, "pointerup", 500 + dx)
}
const saves = () =>
  vi
    .mocked(api)
    .mock.calls.filter((c) => c[1]?.method === "PUT")
    .map((c) => JSON.parse(c[1]!.body as string) as ColumnPrefData)

describe("DataTable column widths", () => {
  it("adds no width styles to a table nobody resized", () => {
    const { container } = mount(null)
    expect(container.querySelector("[data-sized]")).toBeNull()
    expect(container.querySelector("[data-widths]")).toBeNull()
    expect(container.querySelector("style")).toBeNull()
    for (const cell of container.querySelectorAll("th, td"))
      expect(cell.getAttribute("style")).toBeNull()
  })

  it("has an edge on every data column, and one tab stop", () => {
    mount(null)
    const edges = screen.getAllByRole("separator")
    expect(edges.map((e) => e.getAttribute("aria-label"))).toEqual([
      "Width of A",
      "Width of B",
      "Width of C",
    ])
    expect(edges.map((e) => e.tabIndex)).toEqual([0, -1, -1])
    // The edge does not become part of the column's name.
    expect(screen.getByRole("columnheader", { name: "A" })).toBe(head("a"))
  })

  it("keeps the width of a drag, and saves it once", async () => {
    mount({ order: ["a", "b", "c"], hidden: [], pinned: ["a"] })
    drag("B", 60)
    expect(widthOf("b")).toBe("160px")
    expect(widthOf("a")).toBe("")
    expect(document.querySelector("[data-width-drag]")).toBeNull()
    await waitFor(() => expect(saves()).toHaveLength(1))
    expect(saves()[0]).toEqual({
      order: ["a", "b", "c"],
      hidden: [],
      pinned: ["a"],
      widths: { b: 160 },
    })
    expect(widthOf("b")).toBe("160px")
  })

  it("saves nothing while the pointer is still down, nor for a click", async () => {
    vi.useFakeTimers()
    try {
      mount(null)
      pointer(edge("A"), "pointerdown", 500)
      pointer(edge("A"), "pointermove", 540)
      act(() => void vi.advanceTimersByTime(1000))
      expect(saves()).toHaveLength(0)
      pointer(edge("A"), "pointercancel", 540)
      expect(head("a").hasAttribute("data-sized")).toBe(false)
      pointer(edge("A"), "pointerdown", 500)
      pointer(edge("A"), "pointermove", 501)
      pointer(edge("A"), "pointerup", 501)
      act(() => void vi.advanceTimersByTime(1000))
      expect(saves()).toHaveLength(0)
      expect(head("a").getAttribute("aria-sort")).toBeNull()
    } finally {
      vi.useRealTimers()
    }
  })

  it("stays between the narrowest and the widest", () => {
    mount(null, { saved: false })
    drag("A", -400)
    expect(widthOf("a")).toBe("48px")
    drag("B", 5000)
    expect(widthOf("b")).toBe("2000px")
  })

  it("puts a column back with a double click", async () => {
    mount({ order: [], hidden: [], widths: { a: 200, b: 90 } })
    expect(widthOf("a")).toBe("200px")
    fireEvent.doubleClick(edge("A"))
    expect(head("a").hasAttribute("data-sized")).toBe(false)
    await waitFor(() => expect(saves()).toHaveLength(1))
    expect(saves()[0].widths).toEqual({ b: 90 })
  })

  it("does not save when an automatic column is double-clicked", () => {
    vi.useFakeTimers()
    try {
      mount(null)
      fireEvent.doubleClick(edge("A"))
      act(() => void vi.advanceTimersByTime(1000))
      expect(saves()).toHaveLength(0)
    } finally {
      vi.useRealTimers()
    }
  })

  it("follows the arrow keys, and Enter and Delete put it back", () => {
    mount(null, { saved: false })
    const a = edge("A")
    act(() => a.focus())
    expect(a.getAttribute("aria-valuenow")).toBe("100")
    expect(a.getAttribute("aria-valuetext")).toBe("Automatic")
    fireEvent.keyDown(a, { key: "ArrowRight" })
    fireEvent.keyDown(a, { key: "ArrowRight" })
    fireEvent.keyDown(a, { key: "ArrowLeft" })
    expect(widthOf("a")).toBe("110px")
    expect(a.getAttribute("aria-valuenow")).toBe("110")
    fireEvent.keyDown(a, { key: "Enter" })
    expect(head("a").hasAttribute("data-sized")).toBe(false)
    fireEvent.keyDown(a, { key: "ArrowDown" })
    expect(document.activeElement).toBe(edge("B"))
    fireEvent.keyDown(edge("B"), { key: "ArrowLeft" })
    expect(widthOf("b")).toBe("90px")
    fireEvent.keyDown(edge("B"), { key: "Delete" })
    expect(head("b").hasAttribute("data-sized")).toBe(false)
  })

  it("clears the widths with Reset in the Columns menu", async () => {
    mount(null)
    drag("A", 40)
    expect(widthOf("a")).toBe("140px")
    fireEvent.click(screen.getByRole("button", { name: "Columns" }))
    fireEvent.click(await screen.findByRole("button", { name: "Reset" }))
    await waitFor(() =>
      expect(document.querySelector("[data-sized]")).toBeNull()
    )
    expect(
      vi.mocked(api).mock.calls.some((c) => c[1]?.method === "DELETE")
    ).toBe(true)
  })

  it("shows the widths of a locked layout without an edge to drag", () => {
    mount({ order: [], hidden: [], widths: { a: 200 } }, { forced: true })
    expect(widthOf("a")).toBe("200px")
    expect(screen.queryAllByRole("separator")).toHaveLength(0)
  })

  it("keeps widths for the session on a table without a saved layout", async () => {
    mount(null, { saved: false })
    drag("A", 40)
    expect(widthOf("a")).toBe("140px")
    fireEvent.keyDown(screen.getByRole("button", { name: "Columns" }), {
      key: "Enter",
    })
    fireEvent.click(
      await screen.findByRole("menuitem", { name: "Reset widths" })
    )
    expect(document.querySelector("[data-sized]")).toBeNull()
    expect(vi.mocked(api).mock.calls.some((c) => c[1]?.method)).toBe(false)
  })

  it("keeps the offset of a pinned column that has a width", () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(1200)
    mount({ order: [], hidden: [], pinned: ["a"], widths: { a: 200 } })
    expect(head("a").style.left).toBe("100px")
    expect(widthOf("a")).toBe("200px")
  })
})

describe("who takes the free space", () => {
  const shown = ["select", "a", "b", "c", "actions"]
  it("is as before while the usual column is automatic", () => {
    expect(stretchColumn(shown, {}, "c")).toBeNull()
    expect(stretchColumn(shown, { a: 90 }, "c")).toBeNull()
    expect(stretchColumn(shown, { a: 90 })).toBeNull()
    // A width kept for a column that is hidden changes nothing.
    expect(stretchColumn(shown, { z: 90 }, "c")).toBeNull()
  })
  it("is the last automatic column once the flex column has a width", () => {
    expect(stretchColumn(shown, { c: 90 }, "c")).toBe("b")
    expect(stretchColumn(shown, { a: 90 }, "a")).toBe("c")
  })
  it("is the last column, never the actions, when all have a width", () => {
    expect(stretchColumn(shown, { a: 90, b: 90, c: 90 }, "a")).toBe("c")
  })
})

it("cuts only the named columns, and leaves rows of one wide cell alone", () => {
  expect(cutCellsCss("table", [])).toBe("")
  expect(cutCellsCss("table", [1, 3])).toContain(
    "td:not([colspan]):is(:nth-child(2),:nth-child(4)){"
  )
})
