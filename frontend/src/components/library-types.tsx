import { useCallback, useMemo, useState } from "react"
import { X } from "lucide-react"

import type {
  LibraryPack,
  LibrarySource,
  LibraryType,
  Paginated,
} from "@/lib/api"
import { useServerList } from "@/lib/server-list"
import { useUrlText } from "@/lib/use-url-state"
import { FiltersButton, FilterPanelScope } from "@/components/filter-panel"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import {
  buildLibraryTypeColumns,
  canTick,
} from "@/components/columns/model-pack-library-columns"
import { LibraryAddDialog } from "@/components/library-add-dialog"

const FACETS = ["has_3d", "vendor", "kind", "category"]

/** The library's one list of types: the packs' first, then the community
 * ones, whatever brought it (this server, a browser or a file). */
export function LibraryTypes({
  source,
  stamp,
  catalogUrl,
  packs,
  canInstall,
  canAdd,
  onInstall,
  pendingId,
}: {
  source: LibrarySource
  /** Changes when the list was read again. */
  stamp: string
  catalogUrl: string
  packs: ReadonlyMap<string, LibraryPack>
  canInstall: boolean
  canAdd: ReadonlySet<string>
  onInstall: (pack: LibraryPack) => void
  pendingId: string | null
}) {
  const [adding, setAdding] = useState<LibraryType[] | null>(null)
  const [ticked, setTicked] = useState<LibraryType[]>([])
  const [find, setFind] = useUrlText("find", "", { replace: true })
  const onAdd = useCallback((t: LibraryType) => setAdding([t]), [])
  const columns = useMemo(
    () =>
      buildLibraryTypeColumns({
        canInstall,
        canAdd,
        onInstall,
        onAdd,
        pendingId,
        packs,
      }),
    [canInstall, canAdd, onInstall, onAdd, pendingId, packs]
  )
  const list = useServerList<LibraryType>({
    endpoint: "/api/model-packs/library/types/",
    queryKey: "library-types",
    columns,
    facets: FACETS,
    noExpression: true,
    params: { source: source === "server" ? undefined : source },
    searchKey: "find",
    pageKeyTail: stamp,
  })
  const answer: (Paginated<LibraryType> & { searched?: string }) | undefined =
    list.query.data
  const searched = answer?.searched
  const picked = ticked.filter((t) => canTick(t, canAdd))
  const { serverPagination, ...table } = list.tableProps

  return (
    <FilterPanelScope rail={list.rail}>
      <div className="flex min-w-0 overflow-hidden rounded-lg border border-border">
        {list.rail}
        <div className="flex min-w-0 flex-1 flex-col gap-2 p-3">
          <div className="flex items-center gap-2">
            <FiltersButton />
            <Input
              value={find}
              onChange={(e) => setFind(e.target.value)}
              placeholder="Search part number, model, vendor…"
              aria-label="Search the library"
              className="h-8 max-w-xs text-[13px]"
            />
          </div>
          {searched && list.total > 0 && (
            <p className="text-xs text-muted-foreground">
              Nothing found for {list.search}. Showing results for {searched}.
            </p>
          )}
          {list.query.isError ? (
            <QueryError error={list.query.error} />
          ) : list.query.isLoading ? (
            <Loading />
          ) : list.total === 0 ? (
            <EmptyState
              title={
                list.search
                  ? `Nothing found for ${list.search}`
                  : "Nothing found"
              }
            >
              <p>
                {list.activeCount
                  ? "Some filters are on."
                  : "Try only the first part of the part number."}
              </p>
            </EmptyState>
          ) : (
            <DataTable
              data={list.rows}
              columns={list.columns}
              tableId="model-pack-library-devices"
              flexColumn="model"
              {...table}
              // A tick adds a type: too many at once is a download, not a pick.
              serverPagination={{ ...serverPagination, selectAll: undefined }}
              autoColumns={false}
              enableExport={false}
              selectedRows={ticked}
              onSelectedRowsChange={setTicked}
            />
          )}
        </div>
        {picked.length > 0 && !adding && (
          <div className="pointer-events-none fixed inset-x-0 bottom-4 z-40 flex justify-center">
            <div className="pointer-events-auto flex items-center gap-2 rounded-lg border border-border bg-popover px-2 py-1.5 text-popover-foreground shadow-lg">
              <span className="pl-2 text-xs font-medium">
                {picked.length} selected
              </span>
              <Button
                size="sm"
                className="h-7"
                onClick={() => setAdding(picked)}
              >
                Add
              </Button>
              <Button
                size="sm"
                variant="ghost"
                className="h-7 w-7 p-0"
                onClick={() => setTicked([])}
                aria-label="Clear selection"
              >
                <X className="h-3 w-3" />
              </Button>
            </div>
          </div>
        )}
        <LibraryAddDialog
          types={adding}
          source={source}
          catalogUrl={catalogUrl}
          onClose={() => setAdding(null)}
          onAdded={() => setTicked([])}
        />
      </div>
    </FilterPanelScope>
  )
}
