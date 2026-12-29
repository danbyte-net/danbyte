import { useEffect, useMemo, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { RefreshCw } from "lucide-react"

import { api } from "@/lib/api"
import type { AzureSubscription, VirtualizationSource } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useWorkingSet } from "@/lib/change-set"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { DataTable, SortHeader } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

/** The subscriptions the application can see, and which of them are read. */
export function AzureSubscriptions({
  source,
  onChosen,
}: {
  source: VirtualizationSource
  /** The choice is saved and a sync is on its way. */
  onChosen: () => void
}) {
  const { canDo } = useMe()
  const canEdit = canDo("virtualizationsource", "change")
  const qc = useQueryClient()
  const url = `/api/virtualization-sources/${source.id}`
  const query = useQuery({
    queryKey: ["azure-subscriptions", source.id],
    queryFn: () => api<{ results: AzureSubscription[] }>(`${url}/services/`),
  })
  const rows = useMemo(() => query.data?.results ?? [], [query.data])

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["azure-subscriptions", source.id] })
    void qc.invalidateQueries({
      queryKey: ["virtualization-source", source.id],
    })
  }
  const read = useMutation({
    mutationFn: () => api(`${url}/test/`, { method: "POST", body: "{}" }),
    onError: (e) => apiErrorToast(e),
    // A test that failed later on may have listed them all the same.
    onSettled: refresh,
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
  const isOn = (s: AzureSubscription) => edits[s.id] ?? !!s.chosen
  const changed = rows.filter((s) => isOn(s) !== !!s.chosen)
  // "New" only means something once a first choice was made.
  const decided = rows.some((s) => s.chosen !== null)
  const save = useMutation({
    mutationFn: async () => {
      await api(`${url}/services/`, {
        method: "POST",
        body: JSON.stringify({
          chosen: rows.filter(isOn).map((s) => s.id),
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

  const count = (
    id: "networks" | "machines",
    label: string
  ): ColumnDef<AzureSubscription> => ({
    id,
    accessorKey: id,
    header: ({ column }) => <SortHeader column={column} label={label} />,
    cell: ({ row }) => <span className="num">{row.original[id]}</span>,
  })
  const columns: ColumnDef<AzureSubscription>[] = [
    {
      id: "chosen",
      accessorFn: (s) => (isOn(s) ? "yes" : "no"),
      header: "Sync",
      size: 80,
      enableSorting: false,
      cell: ({ row: { original: s } }) => (
        <Switch
          className="align-middle"
          aria-label={`Sync ${s.name}`}
          checked={isOn(s)}
          disabled={!canEdit || save.isPending}
          onCheckedChange={(v) => setEdits((e) => ({ ...e, [s.id]: v }))}
        />
      ),
    },
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => (
        <SortHeader column={column} label="Subscription" />
      ),
      cell: ({ row: { original: s } }) => (
        <span className="flex items-center gap-2 font-medium">
          {s.name}
          {s.gone && <Badge variant="warning">No access</Badge>}
          {decided && s.chosen === null && <Badge variant="info">New</Badge>}
        </span>
      ),
    },
    {
      id: "state",
      accessorKey: "state",
      header: "State in Azure",
      enableSorting: false,
      cell: ({ row: { original: s } }) =>
        s.state ? (
          <Badge variant={s.state === "Enabled" ? "success" : "warning"}>
            {s.state}
          </Badge>
        ) : (
          <span className="text-muted-foreground">-</span>
        ),
    },
    {
      id: "id",
      accessorKey: "id",
      header: "Subscription ID",
      enableSorting: false,
      cell: ({ row }) => (
        <span className="font-mono text-xs text-muted-foreground">
          {row.original.id}
        </span>
      ),
    },
    count("networks", "Networks in Danbyte"),
    count("machines", "VMs in Danbyte"),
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
      <EmptyState title="No subscriptions found.">
        <p>
          In Azure, give the application the role Reader on a subscription. A
          new role can take 10 minutes to work.
        </p>
        <span className="mt-2 inline-block">{readAgain}</span>
      </EmptyState>
    )
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-end gap-2">
        {readAgain}
        {canEdit && (
          <>
            {!changed.length && (
              <span className="text-xs whitespace-nowrap text-muted-foreground">
                {source.services_chosen
                  ? "No changes to save"
                  : "Switch on a subscription first"}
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
        tableId="azure-subscriptions"
        flexColumn="name"
        embedded
        searchable
        searchPlaceholder="Search subscriptions…"
      />
    </div>
  )
}
