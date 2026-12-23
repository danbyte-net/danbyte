import { useMemo } from "react"
import { useQuery } from "@tanstack/react-query"

import { apiAll } from "@/lib/api-all"
import type { ChangeSet, PersonPage } from "@/lib/api"
import { useUrlTab } from "@/lib/use-url-tab"
import { FiltersButton, FilterPanelScope } from "@/components/filter-panel"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { useUrlTableFilters } from "@/components/table-filters"
import { buildPersonChangeSetColumns } from "@/components/columns/change-set-columns"

type By = "author" | "submitted_by" | "approver"

const EMPTY: ChangeSet[] = []
/** The two tags facets by name; `tag` is a real tag everywhere else. */
const PARAMS = { site: "site", went: "went" }

/** Their change sets, with the filters of the ordinary list. */
export function PersonChangeSetsTab({ person }: { person: PersonPage }) {
  const [by, setBy] = useUrlTab<By>("author", "by", [
    "author",
    "submitted_by",
    "approver",
  ])
  const q = useQuery({
    queryKey: ["change-sets", "person", person.id, by],
    queryFn: () =>
      apiAll<ChangeSet>(`/api/change-sets/?${by}=${person.id}&sites=1`),
  })
  const rows = q.data?.results ?? EMPTY
  const columns = useMemo(
    () => buildPersonChangeSetColumns(by !== "author"),
    [by]
  )
  const {
    rail,
    filteredRows,
    columns: wired,
  } = useUrlTableFilters(columns, rows, { params: PARAMS })

  return (
    <FilterPanelScope rail={rail}>
      {rail}
      <div className="min-w-0 flex-1 space-y-3 overflow-auto p-4 lg:p-6">
        <div className="flex items-center gap-2">
          <FiltersButton />
          <SegmentedTabs<By>
            label="Change sets shown"
            value={by}
            onValueChange={setBy}
            items={[
              { value: "author", label: "Author" },
              { value: "submitted_by", label: "Submitted by" },
              { value: "approver", label: "Approved by" },
            ]}
          />
        </div>
        {q.isLoading ? (
          <Loading />
        ) : q.isError ? (
          <QueryError error={q.error} />
        ) : rows.length === 0 ? (
          <EmptyState title="No change sets." />
        ) : (
          <DataTable
            data={filteredRows}
            columns={wired}
            embedded
            searchable
            flexColumn="site"
            tableId="person-change-sets"
          />
        )}
      </div>
    </FilterPanelScope>
  )
}
