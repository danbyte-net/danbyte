import { useEffect, useMemo, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"
import { RefreshCw } from "lucide-react"

import { api } from "@/lib/api"
import type { DatalixService, VirtualizationSource } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useWorkingSet } from "@/lib/change-set"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { PowerBadge } from "@/components/cells/power-badge"
import { StatusBadge } from "@/components/status-badge"
import { TimeCell } from "@/components/cells/time-ago"
import { DataTable, SortHeader } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

/** The account's services: which are in Danbyte, and what became of each. */
export function DatalixServices({
  source,
  onChosen,
  onReview,
}: {
  source: VirtualizationSource
  /** The choice is saved and a sync is on its way. */
  onChosen: () => void
  onReview: () => void
}) {
  const { canDo } = useMe()
  const canEdit = canDo("virtualizationsource", "change")
  const qc = useQueryClient()
  const url = `/api/virtualization-sources/${source.id}`
  const query = useQuery({
    queryKey: ["datalix-services", source.id],
    queryFn: () => api<{ results: DatalixService[] }>(`${url}/services/`),
  })
  const rows = useMemo(() => query.data?.results ?? [], [query.data])
  const servers = rows.filter((s) => s.kind)

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["datalix-services", source.id] })
    void qc.invalidateQueries({
      queryKey: ["virtualization-source", source.id],
    })
  }
  const read = useMutation({
    mutationFn: () => api(`${url}/test/`, { method: "POST", body: "{}" }),
    onSuccess: refresh,
    onError: (e) => apiErrorToast(e),
  })
  // A new source has no list yet: read it once, unasked. Not in a change
  // set, which would refuse it.
  const collecting = !!useWorkingSet()
  const asked = useRef(false)
  const { mutate: readNow } = read
  const empty = query.isSuccess && rows.length === 0
  useEffect(() => {
    if (!empty || !canEdit || collecting || asked.current) return
    asked.current = true
    readNow()
  }, [empty, canEdit, collecting, readNow])

  // What the person switched, over what is stored.
  const [edits, setEdits] = useState<Record<string, boolean>>({})
  const isOn = (s: DatalixService) => edits[s.id] ?? !!s.chosen
  const changed = servers.filter((s) => isOn(s) !== !!s.chosen)
  // "New" only means something once a first choice was made.
  const decided = servers.some((s) => s.chosen !== null)
  const save = useMutation({
    mutationFn: async () => {
      await api(`${url}/services/`, {
        method: "POST",
        body: JSON.stringify({
          chosen: servers.filter(isOn).map((s) => s.id),
          seen: rows.map((s) => s.id),
        }),
      })
      if (source.enabled)
        await api(`${url}/sync/`, { method: "POST", body: "{}" })
    },
    onSuccess: () => {
      setEdits({})
      onChosen()
    },
    onError: (e) => apiErrorToast(e),
    onSettled: refresh,
  })

  const columns: ColumnDef<DatalixService>[] = [
    {
      id: "chosen",
      accessorFn: (s) => (isOn(s) ? "yes" : "no"),
      header: "In Danbyte",
      size: 100,
      enableSorting: false,
      cell: ({ row: { original: s } }) =>
        s.kind ? (
          <Switch
            className="align-middle"
            aria-label={`${s.name || s.id} in Danbyte`}
            checked={isOn(s)}
            disabled={!canEdit || save.isPending}
            onCheckedChange={(v) => setEdits((e) => ({ ...e, [s.id]: v }))}
          />
        ) : null,
    },
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => (
        <SortHeader column={column} label="Name at Datalix" />
      ),
      cell: ({ row: { original: s } }) => (
        <span className="flex items-center gap-2 font-medium">
          {s.name || (
            <span className="font-mono text-xs text-muted-foreground">
              {s.id}
            </span>
          )}
          {s.gone && <Badge variant="secondary">Gone</Badge>}
          {decided && s.kind && s.chosen === null && (
            <Badge variant="info">New</Badge>
          )}
        </span>
      ),
    },
    {
      id: "product",
      accessorKey: "product",
      header: ({ column }) => <SortHeader column={column} label="Product" />,
    },
    {
      id: "power",
      accessorKey: "power_state",
      header: ({ column }) => <SortHeader column={column} label="Power" />,
      cell: ({ row: { original: s } }) =>
        s.power_state ? (
          <PowerBadge state={s.power_state} status={s.record?.status} />
        ) : (
          s.kind && <span className="text-muted-foreground">Not read</span>
        ),
    },
    {
      id: "became",
      accessorFn: (s) => s.record?.name ?? s.state,
      header: "Became",
      enableSorting: false,
      cell: ({ row: { original: s } }) => (
        <Became service={s} on={isOn(s)} onReview={onReview} />
      ),
    },
    {
      id: "expires",
      accessorKey: "expires",
      header: ({ column }) => <SortHeader column={column} label="Paid until" />,
      cell: ({ row: { original: s } }) =>
        s.expires ? (
          <TimeCell iso={new Date(s.expires * 1000).toISOString()} />
        ) : null,
    },
  ]

  if (query.isError) return <QueryError error={query.error} />
  if (query.isPending || (read.isPending && !rows.length)) return <Loading />

  const readAgain = canEdit && (
    <Button
      variant="outline"
      size="sm"
      disabled={read.isPending}
      writes="POST /api/virtualization-sources/{}/test/"
      onClick={() => read.mutate()}
    >
      <RefreshCw className="h-3.5 w-3.5" />
      {read.isPending ? "Reading…" : "Read the list again"}
    </Button>
  )
  if (!rows.length)
    return (
      <EmptyState title="No services listed.">
        <span className="mt-2 inline-block">{readAgain}</span>
      </EmptyState>
    )
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">
        Switched-on servers become virtual machines or devices in Danbyte and
        stay up to date. Nothing changes at Datalix.
      </p>
      <div className="flex items-center justify-end gap-2">
        {readAgain}
        {canEdit && (
          <>
            {!changed.length && (
              <span className="text-xs whitespace-nowrap text-muted-foreground">
                {source.services_chosen
                  ? "No changes to save"
                  : "Switch on a server first"}
              </span>
            )}
            <Button
              size="sm"
              disabled={save.isPending || !changed.length}
              writes="POST /api/virtualization-sources/{}/services/"
              onClick={() => save.mutate()}
            >
              {save.isPending ? "Saving…" : "Save and sync"}
            </Button>
          </>
        )}
      </div>
      <DataTable
        data={rows}
        columns={columns}
        tableId="datalix-services"
        flexColumn="name"
        embedded
        searchable
        searchPlaceholder="Search services…"
      />
    </div>
  )
}

const LATER: Partial<Record<DatalixService["state"], string>> = {
  unread: "Not read yet",
  place: "Waits for a site",
  ignored: "Ignored in Review",
}

function Became({
  service: s,
  on,
  onReview,
}: {
  service: DatalixService
  on: boolean
  onReview: () => void
}) {
  const muted = (text: string) => (
    <span className="text-muted-foreground">{text}</span>
  )
  if (!s.kind) return muted("Not a server")
  if (s.record && s.chosen)
    return (
      <span className="flex items-center gap-2">
        {s.record.type === "vm" ? (
          <Link
            to="/virtual-machines/$id"
            params={{ id: s.record.id }}
            className="link"
          >
            {s.record.name}
          </Link>
        ) : (
          <Link to="/devices/$id" params={{ id: s.record.id }} className="link">
            {s.record.name}
          </Link>
        )}
        {s.record.status && <StatusBadge status={s.record.status} />}
      </span>
    )
  if (s.state === "review")
    return (
      <button type="button" className="link" onClick={onReview}>
        In review
      </button>
    )
  if (s.state === "here") return muted("In Danbyte")
  const later = LATER[s.state]
  if (later) return muted(later)
  return muted(
    on
      ? s.kind === "kvm"
        ? "Will be a virtual machine"
        : "Will be a device"
      : "Not in Danbyte"
  )
}
