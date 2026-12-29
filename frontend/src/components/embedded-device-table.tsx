import { useCallback, useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { type ColumnDef } from "@tanstack/react-table"

import { api, type Device, type Paginated } from "@/lib/api"
import { allShown } from "@/components/columns/all-shown"
import { DataTable } from "@/components/data-table"
import { useDriftMap } from "@/components/monitoring/device-drift-badge"
import { usePlannedChangeMap } from "@/components/planning/planned-change-badge"
import { buildDeviceColumns } from "@/components/columns/device-columns"
import type { DeviceColumnId } from "@/components/columns/device-columns"
import { QueryError } from "@/components/query-error"

const DEFAULT_COLUMNS: DeviceColumnId[] = [
  "name",
  "status",
  "role",
  "type",
  "site",
  "primary_ip",
]

/**
 * The Devices table, embedded on a related object's detail page (device type,
 * role, platform, manufacturer, site, location…). `filter` is the
 * /api/devices/ query params that scope it - e.g. {device_type: id}. Replaces
 * the old "N devices · View devices →" links: the data loads in place.
 *
 * Columns come from the shared device factory, so a device row here reads
 * exactly like the same device on /devices.
 */
export function EmbeddedDeviceTable({
  filter,
  emptyText = "No devices.",
  searchable = true,
  include = DEFAULT_COLUMNS,
  tableId = "embedded-devices",
}: {
  filter: Record<string, string>
  emptyText?: string
  /** The search box above the rows; off for a list that stays short. */
  searchable?: boolean
  /** The columns, all of them shown. Keep the array outside the render. */
  include?: DeviceColumnId[]
  /** Its own saved layout, for a table with other columns. */
  tableId?: string
}) {
  const qs = useMemo(() => {
    const p = new URLSearchParams({ ...filter, page_size: "500" })
    return p.toString()
  }, [filter])

  const q = useQuery({
    queryKey: ["embedded-devices", qs],
    queryFn: () => api<Paginated<Device>>(`/api/devices/?${qs}`),
  })
  const rows = q.data?.results ?? []
  const [pageIds, setPageIds] = useState<string[]>([])
  const onPageRowsChange = useCallback(
    (page: Device[]) => setPageIds(page.map((r) => r.id)),
    []
  )

  const driftMap = useDriftMap(pageIds)
  const plannedMap = usePlannedChangeMap()
  const columns = useMemo<ColumnDef<Device>[]>(
    () =>
      allShown(
        buildDeviceColumns({
          include,
          violations: true,
          drift: driftMap,
          planned: plannedMap,
        })
      ),
    [driftMap, include, plannedMap]
  )

  if (q.isError) return <QueryError error={q.error} />
  if (q.isLoading)
    return <p className="text-sm text-muted-foreground">Loading devices…</p>
  if (rows.length === 0)
    return <p className="text-sm text-muted-foreground">{emptyText}</p>

  return (
    <DataTable
      data={rows}
      total={q.data?.count}
      columns={columns}
      flexColumn="type"
      tableId={tableId}
      onPageRowsChange={onPageRowsChange}
      searchable={searchable}
      searchPlaceholder="Search devices…"
    />
  )
}
