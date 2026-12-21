import { Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { useMemo } from "react"

import type { IPAddress } from "@/lib/api"
import type { PlanSearch } from "@/lib/save-object"
import { assignedIpsQuery } from "@/components/assigned-ips-pane"
import { buildIpColumns } from "@/components/columns/ip-columns"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { FormSection } from "@/components/forms/section"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"

/**
 * The device edit page's IP addresses card: the device's addresses, read
 * only, with Assign IP (the IPs tab's dialog, opened by the page) and Add IP
 * (the IP form, which comes back here). `from` is the edit page's own href,
 * plan params included, so a planned IP lands back in plan mode.
 */
export function DeviceEditIps({
  deviceId,
  deviceName,
  from,
  plan,
  canAssign,
  canAdd,
  onAssign,
  onAdd,
}: {
  deviceId: string
  deviceName: string
  from: string
  plan: PlanSearch
  canAssign: boolean
  canAdd: boolean
  onAssign: () => void
  /** Runs before Add IP leaves the page - park the unsaved form here. */
  onAdd: () => void
}) {
  const q = useQuery(assignedIpsQuery({ kind: "device", deviceId, deviceName }))
  const columns = useMemo<ColumnDef<IPAddress>[]>(
    () =>
      buildIpColumns({ include: ["ip", "status", "assigned", "description"] }),
    []
  )
  const rows = q.data?.results ?? []
  return (
    <FormSection title="IP addresses" card>
      {(canAssign || canAdd) && (
        <div className="flex justify-end gap-2">
          {canAssign && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={onAssign}
            >
              Assign IP
            </Button>
          )}
          {canAdd && (
            <Button size="sm" asChild>
              <Link
                to="/ips/new"
                search={{ device: deviceId, from, ...plan }}
                onClick={onAdd}
              >
                + Add IP
              </Link>
            </Button>
          )}
        </div>
      )}
      {q.isLoading ? (
        <Loading />
      ) : q.isError ? (
        <QueryError error={q.error} />
      ) : rows.length === 0 ? (
        <EmptyState title="No IPs yet." className="p-4" />
      ) : (
        <DataTable
          data={rows}
          total={q.data?.count}
          columns={columns}
          flexColumn="description"
          embedded
          unpaged
        />
      )}
    </FormSection>
  )
}
