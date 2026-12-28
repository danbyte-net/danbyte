import { useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import {
  ChevronDown,
  PackageCheck,
  Plus,
  ServerCog,
  Truck,
  X,
} from "lucide-react"

import { api } from "@/lib/api"
import type { SiteEquipment, SiteEquipmentRow } from "@/lib/api"
import { GROUP_LABELS, useStatusOptions } from "@/lib/site-equipment"
import { useUrlSet } from "@/lib/url-filters"
import { useMe } from "@/lib/use-me"
import { buildSiteEquipmentColumns } from "@/components/columns/site-equipment-columns"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { PlannedStatusNotice } from "@/components/planned-status-notice"
import { QueryError } from "@/components/query-error"
import { AddPlannedDialog } from "@/components/site-equipment-add"
import { InstallDialog } from "@/components/site-equipment-install"
import { ReceiveDialog } from "@/components/site-equipment-receive"
import { SendToSiteDialog } from "@/components/send-to-site-dialog"
import { StatusBadge } from "@/components/status-badge"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

function useSiteEquipment(siteId: string, enabled = true) {
  // Which device statuses mean ready: in the URL, else the server's answer.
  const [readyPick, setReadyPick] = useUrlSet("ready")
  const ready = [...readyPick].sort().join(",")
  const q = useQuery({
    queryKey: ["site-equipment", siteId, ready],
    queryFn: () =>
      api<SiteEquipment>(
        `/api/sites/${siteId}/equipment/${ready ? `?ready=${encodeURIComponent(ready)}` : ""}`
      ),
    placeholderData: (prev, prevQuery) =>
      prevQuery?.queryKey[1] === siteId ? prev : undefined,
    enabled,
  })
  return { q, setReadyPick }
}

/** What the tab lists: arriving and ready. Installed is a link below it. */
export function useSiteEquipmentCount(siteId: string, enabled: boolean) {
  const { data } = useSiteEquipment(siteId, enabled).q
  return enabled && data ? data.arriving.count + data.ready.count : undefined
}

/** A site's equipment by where it stands: arriving, ready, installed
 * (docs/models/site.md). Installed is a count with a link - the Devices list
 * pages, sorts and filters thousands on the server. */
export function SiteEquipmentTab({
  siteId,
  siteName,
}: {
  siteId: string
  siteName: string
}) {
  const { q, setReadyPick } = useSiteEquipment(siteId)
  const [selected, setSelected] = useState<SiteEquipmentRow[]>([])
  const [dialog, setDialog] = useState<
    "add" | "receive" | "install" | "send" | null
  >(null)
  const { canDo } = useMe()
  const data = q.data
  const rows = useMemo(
    () => (data ? [...data.arriving.rows, ...data.ready.rows] : []),
    [data]
  )
  const canChange = rows.some((r) => r.can_change)
  const columns = useMemo(
    () => buildSiteEquipmentColumns({ selection: canChange }),
    [canChange]
  )

  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  if (!data) return null

  const mine = selected.filter((r) => r.can_change)
  const receivable = mine.filter((r) => r.group === "arriving")
  const installable = mine.filter((r) => r.kind === "device")
  // A delivery carries devices and stock parts not already on their way.
  const sendable = canDo("delivery", "add")
    ? mine.filter(
        (r) =>
          !r.delivery &&
          (r.kind === "device" || (r.kind === "part" && !r.device))
      )
    : []
  const done = () => {
    setDialog(null)
    setSelected([])
  }

  return (
    <div className="grid gap-3">
      {!data.planned_devices_marked && <PlannedStatusNotice />}
      <div className="flex items-center justify-end gap-2">
        <ReadyStatuses
          picked={data.ready_statuses}
          onChange={(ids) => setReadyPick(new Set(ids))}
        />
        {data.can_add && data.planned_devices_marked && (
          <Button
            writes="POST /api/sites/{}/equipment/add/"
            size="sm"
            onClick={() => setDialog("add")}
          >
            <Plus className="h-3.5 w-3.5" /> Add planned
          </Button>
        )}
      </div>
      {rows.length === 0 ? (
        <EmptyState title="Nothing arriving or ready." />
      ) : (
        <DataTable
          // Grouping and the tick column are fixed when the table mounts.
          key={canChange ? "select" : "read"}
          data={rows}
          total={data.arriving.count + data.ready.count}
          columns={columns}
          tableId="site-equipment"
          exportName={`${siteName}-equipment`}
          exportTitle={`${siteName} equipment`}
          groupBy="group"
          initialColumnVisibility={{ group: false }}
          flexColumn="place"
          searchable
          searchPlaceholder="Search equipment…"
          renderGroupHeader={({ sampleRow }) => {
            const group = data[sampleRow.group]
            return (
              <span className="inline-flex items-center gap-2 tracking-normal normal-case">
                <span className="text-[13px] font-medium text-foreground">
                  {GROUP_LABELS[sampleRow.group]}
                </span>
                <Badge variant="secondary">
                  {group.count.toLocaleString()}
                </Badge>
                {group.late > 0 && (
                  <Badge variant="destructive">
                    {group.late.toLocaleString()} late
                  </Badge>
                )}
              </span>
            )
          }}
          onSelectedRowsChange={setSelected}
          selectedRows={selected}
        />
      )}
      {data.installed && (
        <div className="flex items-center gap-2 rounded-lg border border-border px-3 py-2">
          <span className="text-[13px] font-medium">Installed</span>
          <Badge variant="secondary">
            {data.installed.count.toLocaleString()}
          </Badge>
          {data.installed.count > 0 && (
            <Link
              to="/devices"
              search={{
                site: siteId,
                status: data.installed.statuses.join(","),
              }}
              className="link ml-auto text-xs"
            >
              Open in Devices
            </Link>
          )}
        </div>
      )}

      {mine.length > 0 && !dialog && (
        <div className="pointer-events-none fixed inset-x-0 bottom-4 z-40 flex justify-center">
          <div className="pointer-events-auto flex items-center gap-2 rounded-lg border border-border bg-popover px-2 py-1.5 text-popover-foreground shadow-lg">
            <span className="pl-2 text-xs font-medium">
              {mine.length} selected
            </span>
            <span className="h-4 w-px bg-border" />
            {receivable.length > 0 && (
              <Button
                writes="POST /api/sites/{}/equipment/add/"
                size="sm"
                variant="ghost"
                className="h-7 px-2"
                onClick={() => setDialog("receive")}
              >
                <PackageCheck className="mr-1 h-3 w-3" /> Received (
                {receivable.length})
              </Button>
            )}
            {installable.length > 0 && (
              <Button
                writes="POST /api/sites/{}/equipment/add/"
                size="sm"
                variant="ghost"
                className="h-7 px-2"
                onClick={() => setDialog("install")}
              >
                <ServerCog className="mr-1 h-3 w-3" /> Installed (
                {installable.length})
              </Button>
            )}
            {sendable.length > 0 && (
              <Button
                writes="POST /api/sites/{}/equipment/add/"
                size="sm"
                variant="ghost"
                className="h-7 px-2"
                onClick={() => setDialog("send")}
              >
                <Truck className="mr-1 h-3 w-3" /> Send to site (
                {sendable.length})
              </Button>
            )}
            <Button
              size="sm"
              variant="ghost"
              className="h-7 w-7 p-0"
              onClick={() => setSelected([])}
              aria-label="Clear selection"
            >
              <X className="h-3 w-3" />
            </Button>
          </div>
        </div>
      )}

      {dialog === "add" && (
        <AddPlannedDialog
          siteId={siteId}
          siteName={siteName}
          max={data.add_max}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === "receive" && receivable.length > 0 && (
        <ReceiveDialog
          siteId={siteId}
          siteName={siteName}
          rows={receivable}
          readyStatuses={data.ready_statuses}
          onClose={() => setDialog(null)}
          onDone={(status) => {
            // Keep what was just received in view, as a ticked ready status.
            if (status && !data.ready_statuses.includes(status))
              setReadyPick(new Set([...data.ready_statuses, status]))
            done()
          }}
        />
      )}
      {dialog === "send" && sendable.length > 0 && (
        <SendToSiteDialog
          rows={sendable.map((r) => ({
            id: r.id,
            kind: r.kind === "device" ? "device" : "part",
            name: r.name,
          }))}
          fromSiteId={siteId}
          onClose={() => setDialog(null)}
          onDone={done}
        />
      )}
      {dialog === "install" && installable.length > 0 && (
        <InstallDialog
          siteId={siteId}
          siteName={siteName}
          rows={installable}
          onClose={() => setDialog(null)}
          onDone={done}
        />
      )}
    </div>
  )
}

/** The device statuses counted as ready, picked from the tenant's own. */
function ReadyStatuses({
  picked,
  onChange,
}: {
  picked: string[]
  onChange: (ids: string[]) => void
}) {
  const options = useStatusOptions("device").filter(
    (s) => !s.is_planned && !s.default_for.includes("device")
  )
  const shown = options.filter((s) => picked.includes(s.id))
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button size="sm" variant="outline" aria-label="Not installed statuses">
          Not installed
          {shown.map((s) => (
            <StatusBadge key={s.id} status={s} />
          ))}
          {shown.length === 0 && (
            <span className="text-muted-foreground">Not set</span>
          )}
          <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {options.map((s) => (
          <DropdownMenuCheckboxItem
            key={s.id}
            checked={picked.includes(s.id)}
            onSelect={(e) => e.preventDefault()}
            onCheckedChange={(on) =>
              onChange(
                on ? [...picked, s.id] : picked.filter((id) => id !== s.id)
              )
            }
          >
            <StatusBadge status={s} />
          </DropdownMenuCheckboxItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
