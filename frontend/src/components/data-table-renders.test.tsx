// @vitest-environment jsdom
import { readFileSync } from "node:fs"
import { useMemo, useState } from "react"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { DataTable, selectionColumn } from "@/components/data-table"
import { FacetGroup } from "@/components/filter-rail"
import { wireFacetColumns } from "@/components/table-filters"

let marks: Record<string, string> = {}
vi.mock("@/lib/change-set", async (real) => ({
  ...(await real<object>()),
  useSetMarks: () => (id: unknown) => marks[String(id)],
}))

/**
 * A tick, a filter or a refetch renders the rows it changes and no others: a
 * page of a thousand rows took over a second per click when each one rendered
 * the whole table.
 */

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in globalThis))
  (globalThis as unknown as Record<string, unknown>).ResizeObserver =
    ResizeObserverStub

interface Row {
  id: string
  name: string
}
const rowsOf = (n: number): Row[] =>
  Array.from({ length: n }, (_, i) => ({ id: `r${i}`, name: `sw-${i}` }))

/** Which rows drew their name cell since the last reset. */
let drawn: string[] = []
beforeEach(() => {
  drawn = []
  marks = {}
})
afterEach(cleanup)

const nameColumn = (mark = ""): ColumnDef<Row> => ({
  id: "name",
  accessorKey: "name",
  header: "Name",
  cell: ({ row }) => {
    drawn.push(row.original.id)
    return <span>{row.original.name + mark}</span>
  },
})

function mount(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  const wrap = (el: React.ReactElement) => (
    <QueryClientProvider client={client}>{el}</QueryClientProvider>
  )
  const view = render(wrap(ui))
  return (next: React.ReactElement) => view.rerender(wrap(next))
}

const COLUMNS = [selectionColumn<Row>(), nameColumn()]
const boxes = () => screen.getAllByLabelText("Select row")
const ticked = () =>
  boxes().map((b) => b.getAttribute("aria-checked") === "true")

describe("DataTable renders", () => {
  it("marks a row a change set changes, and draws no cell for it", () => {
    const data = rowsOf(3)
    const again = mount(<DataTable data={data} columns={COLUMNS} />)
    const marked = () =>
      [...document.querySelectorAll("tbody tr")].map((r) =>
        r.getAttribute("data-set-mark")
      )
    expect(marked()).toEqual([null, null, null])
    drawn = []
    marks = { r1: "changed" }
    again(<DataTable data={data} columns={COLUMNS} />)
    expect(marked()).toEqual([null, "changed", null])
    expect(drawn).toEqual([])
  })

  it("leaves every data cell alone when a row is ticked", () => {
    function Page() {
      const [selected, setSelected] = useState<Row[]>([])
      const data = useMemo(() => rowsOf(5), [])
      return (
        <>
          <p>{selected.map((r) => r.name).join()}</p>
          <DataTable
            data={data}
            columns={COLUMNS}
            // New on every render, as pages pass it.
            initialColumnVisibility={{ other: false }}
            onSelectedRowsChange={setSelected}
            selectedRows={selected}
          />
        </>
      )
    }
    mount(<Page />)
    drawn = []
    fireEvent.click(boxes()[2])
    expect(ticked()).toEqual([false, false, true, false, false])
    expect(boxes()[2].closest("tr")?.hasAttribute("data-ticked")).toBe(true)
    expect(screen.getByText("sw-2", { selector: "p" })).toBeTruthy()
    expect(drawn).toEqual([])
  })

  it("ticks the page and shows a dash for a part of it", () => {
    mount(<DataTable data={rowsOf(4)} columns={COLUMNS} />)
    const all = screen.getByLabelText("Select all")
    fireEvent.click(boxes()[0])
    expect(all.getAttribute("aria-checked")).toBe("mixed")
    expect(all.querySelector(".lucide-minus")).toBeTruthy()
    expect(all.querySelector(".lucide-check")).toBeNull()
    drawn = []
    fireEvent.click(all)
    expect(ticked()).toEqual([true, true, true, true])
    expect(all.querySelector(".lucide-check")).toBeTruthy()
    expect(drawn).toEqual([])
  })

  it("ticks every row of a page too long to draw at once", () => {
    mount(<DataTable data={rowsOf(300)} columns={COLUMNS} unpaged embedded />)
    fireEvent.click(screen.getByLabelText("Select all"))
    expect(ticked().every(Boolean)).toBe(true)
    expect(document.querySelectorAll("tr[data-ticked]")).toHaveLength(300)
    fireEvent.click(screen.getByLabelText("Select all"))
    expect(ticked().some(Boolean)).toBe(false)
  })

  it("draws only the row whose data changed", () => {
    const data = rowsOf(4)
    const rerender = mount(<DataTable data={data} columns={COLUMNS} />)
    drawn = []
    rerender(<DataTable data={[...data]} columns={COLUMNS} />)
    expect(drawn).toEqual([])
    const next = data.map((r) => (r.id === "r1" ? { ...r, name: "new" } : r))
    rerender(<DataTable data={next} columns={COLUMNS} />)
    expect(new Set(drawn)).toEqual(new Set(["r1"]))
    expect(screen.getByText("new")).toBeTruthy()
    rerender(<DataTable data={next.slice(1)} columns={COLUMNS} />)
    expect(screen.queryByText("sw-0")).toBeNull()
    expect(boxes()).toHaveLength(3)
  })

  it("draws every row when the columns change, in the same DOM", () => {
    const data = rowsOf(3)
    const rerender = mount(<DataTable data={data} columns={COLUMNS} />)
    const cell = screen.getByText("sw-1")
    drawn = []
    rerender(<DataTable data={data} columns={[COLUMNS[0], nameColumn("!")]} />)
    expect(new Set(drawn)).toEqual(new Set(["r0", "r1", "r2"]))
    expect(screen.getByText("sw-1!")).toBe(cell)
  })

  it("follows a row's class and colour, one row at a time", () => {
    const data = rowsOf(3)
    const table = (on: string) => (
      <DataTable
        data={data}
        columns={COLUMNS}
        rowClassName={(r) => (r.id === on ? "is-new" : undefined)}
        rowStyle={(r) => ({
          backgroundColor: r.id === on ? "#ff0000" : undefined,
        })}
      />
    )
    const rerender = mount(table("r0"))
    drawn = []
    rerender(table("r2"))
    const tr = screen.getByText("sw-2").closest("tr")
    expect(tr?.className).toContain("is-new")
    expect(tr?.style.getPropertyValue("--row-color")).toBe("#ff0000")
    expect(
      screen.getByText("sw-0").closest("tr")?.hasAttribute("data-tinted")
    ).toBe(false)
    expect(drawn).toEqual([])
  })

  it("calls the handler the page passed last", () => {
    const data = rowsOf(2)
    const [first, second] = [vi.fn(), vi.fn()]
    const rerender = mount(
      <DataTable data={data} columns={COLUMNS} onRowClick={first} />
    )
    rerender(<DataTable data={data} columns={COLUMNS} onRowClick={second} />)
    fireEvent.click(screen.getByText("sw-1"))
    expect(first).not.toHaveBeenCalled()
    expect(second.mock.calls[0][0]).toBe(data[1])
  })
})

describe("filters", () => {
  it("wires the same columns back while their own selection stands", () => {
    const columns: ColumnDef<Row, unknown>[] = [
      {
        id: "name",
        meta: { facet: { kind: "enum", get: (r: Row) => r.name } },
      },
      { id: "tags", meta: { facet: { kind: "tags", get: () => [] } } },
    ]
    const toggle = () => {}
    const pick = (tag?: string) => (id: string) =>
      new Set(id === "tags" ? (tag ? [tag] : []) : ["any"])
    const a = wireFacetColumns(columns, pick(), toggle)
    expect(wireFacetColumns(columns, pick(), toggle)).toBe(a)
    const b = wireFacetColumns(columns, pick("core"), toggle)
    expect(b[0]).toBe(a[0])
    expect(b[1].meta?.tagFacet?.active.has("core")).toBe(true)
  })

  it("shows a facet's tick before the list answers", () => {
    const onToggle = vi.fn()
    const options = [{ value: "a", label: "Active", count: 1 }]
    const group = (selected: Set<string>) => (
      <FacetGroup
        label="Status"
        options={options}
        selected={selected}
        onToggle={onToggle}
      />
    )
    const none = new Set<string>()
    const view = render(group(none))
    const state = () =>
      screen.getByRole("checkbox").getAttribute("aria-checked")
    fireEvent.click(screen.getByRole("checkbox"))
    expect(onToggle).toHaveBeenCalledWith("a")
    expect(state()).toBe("true")
    view.rerender(group(new Set(["a"])))
    expect(state()).toBe("true")
    view.rerender(group(new Set()))
    expect(state()).toBe("false")
  })
})

it("keeps :has() off what wraps the whole app", () => {
  // One there makes the browser restyle every element on any change.
  for (const file of [
    "src/components/ui/sidebar.tsx",
    "src/components/site-header.tsx",
  ]) {
    const src = readFileSync(file, "utf8")
    expect(src).not.toMatch(/has-data-\[[^\]]*\]\/sidebar-wrapper/)
    const wrapper = /"group\/sidebar-wrapper[^"]*"/.exec(src)?.[0] ?? ""
    expect(wrapper).not.toMatch(/has-/)
  }
})
