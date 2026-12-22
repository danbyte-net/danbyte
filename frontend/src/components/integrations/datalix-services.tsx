import { useEffect, useMemo, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { RefreshCw } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { DatalixService, VirtualizationSource } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { TimeCell } from "@/components/cells/time-ago"
import { DataTable, SortHeader } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

/** The account's services, and which of them Danbyte may read. */
export function DatalixServices({ source }: { source: VirtualizationSource }) {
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
  // A new source has no list yet: read it once, unasked.
  const asked = useRef(false)
  const { mutate: readNow } = read
  const empty = query.isSuccess && rows.length === 0
  useEffect(() => {
    if (!empty || !canEdit || asked.current) return
    asked.current = true
    readNow()
  }, [empty, canEdit, readNow])

  // What the person ticked or cleared, over what is stored.
  const [edits, setEdits] = useState<Record<string, boolean>>({})
  const isOn = (s: DatalixService) => edits[s.id] ?? !!s.chosen
  const chosen = servers.filter(isOn)
  const changed = servers.some((s) => isOn(s) !== !!s.chosen)
  const undecided = servers.some((s) => s.chosen === null)
  // "New" only means something once a first choice was made.
  const decided = servers.some((s) => s.chosen !== null)
  const save = useMutation({
    mutationFn: async () => {
      await api(`${url}/services/`, {
        method: "POST",
        body: JSON.stringify({
          chosen: chosen.map((s) => s.id),
          seen: rows.map((s) => s.id),
        }),
      })
      await api(`${url}/sync/`, { method: "POST", body: "{}" })
    },
    onSuccess: () => {
      toast.success("Saved, sync started")
      setEdits({})
    },
    onError: (e) => apiErrorToast(e),
    onSettled: refresh,
  })

  const columns: ColumnDef<DatalixService>[] = [
    {
      id: "chosen",
      accessorFn: (s) => (isOn(s) ? "yes" : "no"),
      header: "Bring in",
      size: 90,
      enableSorting: false,
      cell: ({ row: { original: s } }) =>
        s.kind ? (
          <Checkbox
            aria-label={`Bring in ${s.name || s.product}`}
            checked={isOn(s)}
            disabled={!canEdit || save.isPending}
            onCheckedChange={(v) => setEdits((e) => ({ ...e, [s.id]: !!v }))}
          />
        ) : null,
    },
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row: { original: s } }) => (
        <span className="flex items-center gap-2 font-medium">
          {s.name || (
            <span className="text-muted-foreground">No name at Datalix</span>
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
      id: "becomes",
      accessorFn: (s) =>
        s.kind === "kvm"
          ? "Virtual machine"
          : s.kind === "dedicated"
            ? "Device"
            : "Not imported",
      header: ({ column }) => <SortHeader column={column} label="Becomes" />,
      cell: ({ getValue, row }) => (
        <span className={row.original.kind ? "" : "text-muted-foreground"}>
          {getValue<string>()}
        </span>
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
    {
      id: "id",
      accessorKey: "id",
      header: "Service id",
      enableSorting: false,
      cell: ({ row }) => (
        <span className="font-mono text-[11px] text-muted-foreground">
          {row.original.id}
        </span>
      ),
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
      {read.isPending ? "Reading…" : "Read again"}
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
      <div className="flex items-center gap-2">
        <p className="mr-auto text-sm text-muted-foreground">
          {chosen.length} of {servers.length} servers chosen. The others are
          never read.
        </p>
        {readAgain}
        {canEdit && (
          <Button
            size="sm"
            disabled={
              save.isPending || source.syncing || !(changed || undecided)
            }
            writes="POST /api/virtualization-sources/{}/services/"
            onClick={() => save.mutate()}
          >
            {save.isPending ? "Saving…" : "Save and sync"}
          </Button>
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
