// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { afterEach, describe, expect, it } from "vitest"

import { DataTable } from "@/components/data-table"

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in globalThis)) {
  ;(globalThis as unknown as Record<string, unknown>).ResizeObserver =
    ResizeObserverStub
}
afterEach(cleanup)

interface Row {
  id: string
  name: string
}
const rows = (n: number): Row[] =>
  Array.from({ length: n }, (_, i) => ({ id: String(i), name: `row-${i}` }))
const COLUMNS: ColumnDef<Row>[] = [
  {
    id: "name",
    accessorKey: "name",
    header: "Name",
    cell: ({ row }) => <span data-testid="name">{row.original.name}</span>,
  },
]

describe("DataTable paging after the list shrinks", () => {
  it("moves back to the last page instead of past it", () => {
    const qc = new QueryClient()
    qc.setQueryData(["user-prefs"], {
      values: { page_size: 25 },
      defaults: {},
      user_set: [],
    })
    const table = (data: Row[]) => (
      <QueryClientProvider client={qc}>
        <DataTable data={data} columns={COLUMNS} tableId="t" />
      </QueryClientProvider>
    )
    const { rerender } = render(table(rows(60)))
    fireEvent.click(screen.getByRole("button", { name: /next/i }))
    fireEvent.click(screen.getByRole("button", { name: /next/i }))
    expect(screen.getByText(/Page 3 of 3/)).toBeTruthy()
    rerender(table(rows(44)))
    expect(screen.getByText(/Page 2 of 2/)).toBeTruthy()
    expect(screen.getAllByTestId("name")).toHaveLength(19)
  })
})
