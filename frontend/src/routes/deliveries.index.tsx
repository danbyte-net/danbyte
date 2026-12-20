import { createFileRoute } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useMemo } from "react"

import { apiAll } from "@/lib/api-all"
import type { Delivery } from "@/lib/api"
import { useUrlSearch } from "@/lib/url-filters"
import { useUrlTab } from "@/lib/use-url-tab"
import { DataTable } from "@/components/data-table"
import { ListPageShell } from "@/components/list-page-shell"
import { useUrlTableFilters } from "@/components/table-filters"
import { buildDeliveryColumns } from "@/components/columns/delivery-columns"
import { SegmentedTabs } from "@/components/segmented-tabs"

export const Route = createFileRoute("/deliveries/")({
  component: DeliveriesPage,
})

type Show = "open" | "all"

/** Equipment sent between sites (docs/features/deliveries.md). */
function DeliveriesPage() {
  const [q, setQ] = useUrlSearch()
  const [show, setShow] = useUrlTab<Show>("open", "show", ["open", "all"])
  const params = new URLSearchParams({ search: q })
  if (show !== "all") params.set("open", "true")
  const query = useQuery({
    queryKey: ["deliveries", q, show],
    queryFn: () => apiAll<Delivery>(`/api/deliveries/?${params.toString()}`),
  })
  const rows = query.data?.results ?? []
  const columns = useMemo(() => buildDeliveryColumns(), [])
  const {
    rail,
    filteredRows,
    columns: wiredColumns,
  } = useUrlTableFilters(columns, rows)

  return (
    <ListPageShell
      title="Deliveries"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by site, carrier, tracking…",
      }}
      actions={
        <SegmentedTabs<Show>
          value={show}
          onValueChange={setShow}
          label="Show"
          items={[
            { value: "open", label: "Open" },
            { value: "all", label: "All" },
          ]}
        />
      }
      query={query}
      page={query.data}
    >
      <DataTable
        data={filteredRows}
        columns={wiredColumns}
        flexColumn="to"
        tableId="deliveries"
      />
    </ListPageShell>
  )
}
