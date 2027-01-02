import { useMemo, useState } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { apiAll } from "@/lib/api-all"
import type { AccessoryType, CableManagerRow } from "@/lib/api"
import { useServerList } from "@/lib/server-list"
import { useUrlSearch } from "@/lib/url-filters"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { AddCableManagerDialog } from "@/components/add-cable-manager-dialog"
import { AddFromPack } from "@/components/add-from-pack"
import { buildCableManagerColumns } from "@/components/columns/cable-manager-columns"
import { buildRackPartColumns } from "@/components/columns/rack-part-columns"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { wireFacetColumns } from "@/components/table-filters"
import { Button } from "@/components/ui/button"

export const Route = createFileRoute("/cable-managers/")({
  component: CableManagersPage,
})

const TABS = ["racks", "models"] as const
const FACETS = ["accessory_type", "kind", "site"]

/** The cable managers in all racks, and the models there are to add
 * (docs/dcim/racks.md → Cable managers). */
function CableManagersPage() {
  const [tab, setTab] = useUrlTab<(typeof TABS)[number]>("racks", "tab", TABS)
  const { canDo } = useMe()
  const models = canDo("accessorytype", "view")
  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      {models && (
        <div className="flex h-10 shrink-0 items-center border-b border-border px-4 lg:px-6">
          <SegmentedTabs
            value={tab}
            onValueChange={setTab}
            items={[
              { value: "racks", label: "In racks" },
              { value: "models", label: "Models" },
            ]}
          />
        </div>
      )}
      {tab === "models" && models ? <Models /> : <InRacks />}
    </div>
  )
}

function AddButton({ variant }: { variant?: "outline" }) {
  const [open, setOpen] = useState(false)
  const { canDo } = useMe()
  if (!canDo("rackpathway", "add") || !canDo("rack", "view")) return null
  return (
    <>
      <Button size="sm" variant={variant} onClick={() => setOpen(true)}>
        Add cable manager
      </Button>

      <AddCableManagerDialog open={open} onOpenChange={setOpen} />
    </>
  )
}

function InRacks() {
  const [q, setQ] = useUrlSearch()
  const built = useMemo(() => buildCableManagerColumns(), [])
  const list = useServerList<CableManagerRow>({
    endpoint: "/api/cable-managers/",
    queryKey: "cable-managers",
    columns: built,
    facets: FACETS,
    noExpression: true,
  })
  const { query, rows, selectedValues, toggleValue } = list
  const columns = useMemo(
    () => wireFacetColumns(built, selectedValues, toggleValue),
    [built, selectedValues, toggleValue]
  )
  const empty =
    !!query.data &&
    list.total === 0 &&
    !q &&
    FACETS.every((f) => !selectedValues(f).size)
  return (
    <ListPageShell
      title="Cable managers"
      count={query.data ? list.total : undefined}
      rail={list.rail}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by rack, model, name…",
      }}
      add={<AddButton />}
      query={query}
    >
      {empty ? (
        <EmptyState title="No cable managers yet.">
          <div className="pt-2">
            <AddButton variant="outline" />
          </div>
        </EmptyState>
      ) : (
        <DataTable
          data={rows}
          columns={columns}
          {...list.tableProps}
          flexColumn="name"
          tableId="cable-managers"
        />
      )}
    </ListPageShell>
  )
}

function Models() {
  const [q, setQ] = useUrlSearch()
  const query = useQuery({
    queryKey: ["accessory-types", "cable-manager"],
    queryFn: () =>
      apiAll<AccessoryType>("/api/accessory-types/?kind=cable-manager"),
  })
  const word = q.trim().toLowerCase()
  const rows = (query.data?.results ?? []).filter((a) =>
    `${a.vendor} ${a.name} ${a.parts.join(" ")}`.toLowerCase().includes(word)
  )
  const columns = useMemo(() => buildRackPartColumns(), [])
  return (
    <ListPageShell
      title="Cable manager models"
      count={query.data ? rows.length : undefined}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by name, part number…",
      }}
      add={<AddButton />}
      actions={<AddFromPack />}
      query={query}
    >
      {rows.length === 0 && !q ? (
        <EmptyState title="No models yet. They come with 3D model packs." />
      ) : (
        <DataTable
          data={rows}
          columns={columns}
          flexColumn="name"
          tableId="cable-manager-models"
        />
      )}
    </ListPageShell>
  )
}
