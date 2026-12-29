import { useOnServer } from "@/components/change-sets/on-a-server"
import { OutsideGate } from "@/components/change-sets/outside-set"
import { useMemo, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { type ColumnDef } from "@tanstack/react-table"
import { Pencil, Trash2, X } from "lucide-react"
import { toast } from "sonner"

import { ApiError, api, type DnsRecord, type Paginated } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { DnsNameLink } from "@/components/cells/dns-name-link"
import { Button } from "@/components/ui/button"
import { DataTable, SortHeader, selectionColumn } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { QueryError } from "@/components/query-error"
import { FormText } from "@/components/forms"
import { DnsRecordDialog } from "@/components/integrations/dns-record-dialog"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

/** True when a Windows server's or Azure's DNS is synced for the active tenant. Cached, so the
 * IPAM detail pages can cheaply decide whether to show a DNS tab/section. */
export function useDnsEnabled(): boolean {
  const q = useQuery({
    queryKey: ["integrations-enabled"],
    queryFn: () => api<Record<string, boolean>>("/api/integrations/enabled/"),
    staleTime: 5 * 60_000,
  })
  return !!q.data?.dns || !!q.data?.azure_dns
}

/** Why a record has no address in IPAM. The last three are Azure's, where one
 * address can be in several VRFs, and can't be added. */
export const UNLINKED: Record<DnsRecord["unlinked"], string> = {
  "": "not in IPAM",
  several: "in several VRFs",
  waiting: "virtual network not in Danbyte yet",
  no_vrf: "VRF not known",
}

/** Whether "Add to IPAM" can do anything for this record. */
export const addable = (r: DnsRecord) => !r.ip_address && !r.unlinked

const TYPE_VARIANT: Record<string, "info" | "secondary" | "outline"> = {
  // Address records are the ones operators scan for, so they carry the colour.
  A: "info",
  AAAA: "info",
  PTR: "secondary",
}

/** A DNS record type, coloured consistently.
 *
 * Exported so the records table and the name page agree - two mappings for the
 * same badge is how they drift apart. */
export function DnsTypeBadge({ type }: { type: string }) {
  return (
    <Badge variant={TYPE_VARIANT[type] ?? "outline"} className="text-[10px]">
      {type}
    </Badge>
  )
}

/** Column factory for stored DNS records - reused by the zone page, the prefix
 * DNS tab, and the IP DNS section. `showZone` adds the zone column (off when a
 * table already scopes to one zone). */
export function dnsRecordColumns(showZone: boolean): ColumnDef<DnsRecord>[] {
  const cols: ColumnDef<DnsRecord>[] = [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <DnsNameLink
          name={row.original.name}
          zone={row.original.zone}
          className="text-xs"
        />
      ),
    },
    {
      id: "type",
      accessorKey: "record_type",
      header: ({ column }) => <SortHeader column={column} label="Type" />,
      cell: ({ row }) => <DnsTypeBadge type={row.original.record_type} />,
    },
    {
      id: "data",
      accessorKey: "data",
      header: ({ column }) => <SortHeader column={column} label="Data" />,
      cell: ({ row }) => (
        <span className="font-mono text-xs">{row.original.data}</span>
      ),
    },
    {
      id: "ip",
      header: "IP address",
      enableSorting: false,
      cell: ({ row }) =>
        row.original.ip_address ? (
          <Link
            to="/ips/$id"
            params={{ id: row.original.ip_address }}
            className="link font-mono text-xs"
          >
            {row.original.ip}
          </Link>
        ) : (
          <span className="font-mono text-xs text-muted-foreground">
            {row.original.ip}{" "}
            <span className="not-italic">
              · {UNLINKED[row.original.unlinked || ""]}
            </span>
          </span>
        ),
    },
  ]
  if (showZone)
    cols.push({
      id: "zone",
      accessorKey: "zone_name",
      header: ({ column }) => <SortHeader column={column} label="Zone" />,
      cell: ({ row }) => (
        <Link
          to="/dns-zones/$id"
          params={{ id: row.original.zone }}
          className="link font-mono text-[11px] text-muted-foreground hover:text-foreground"
        >
          {row.original.zone_name}
        </Link>
      ),
    })
  return cols
}

/** Adds the listed records to IPAM in one call - the ones already in IPAM,
 * or in another tenant, are left out server-side. Records no prefix holds
 * are skipped and counted. */
export function useDnsBulkImport(onDone?: () => void) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (ids: string[]) =>
      api<{ created: number; skipped: number }>(
        "/api/dns-records/import_unmatched/",
        { method: "POST", body: JSON.stringify({ ids }) }
      ),
    onSuccess: ({ created, skipped }) => {
      const added = created === 1 ? "1 record" : `${created} records`
      if (skipped)
        toast.warning(
          `Added ${added} to IPAM, ${skipped} skipped: no prefix holds them`
        )
      else toast.success(`Added ${added} to IPAM`)
      qc.invalidateQueries({ queryKey: ["dns-records"] })
      qc.invalidateQueries({ queryKey: ["ip-addresses"] })
      onDone?.()
    },
    onError: (e) => apiErrorToast(e),
  })
}

/** A stored-DNS-records table. Either fetches from a query string
 * (zone/prefix/ip/…) or renders `rows` supplied by a faceted parent. */
export function DnsRecordsTable({
  params,
  queryKey,
  rows: providedRows,
  showZone = true,
  empty = "No DNS records.",
  tableId = "dns-records",
  editable = false,
  searchable = false,
  bulkImport = false,
}: {
  params?: string
  queryKey?: unknown[]
  /** When set, these rows are rendered instead of fetching (parent facets). */
  rows?: DnsRecord[]
  showZone?: boolean
  empty?: string
  tableId?: string
  /** Show edit/delete actions on authored (managed) records. */
  editable?: boolean
  /** A search box above the rows - for a zone's or prefix's long list. */
  searchable?: boolean
  /** Tick records to add them to IPAM together. */
  bulkImport?: boolean
}) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const canImport = canDo("ipaddress", "add")
  const canChange = canDo("dnsrecord", "change")
  const canDelete = canDo("dnsrecord", "delete")
  const [editRec, setEditRec] = useState<DnsRecord | null>(null)

  const del = useMutation({
    mutationFn: (rec: DnsRecord) =>
      api(`/api/dns-records/${rec.id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Record deleted")
      qc.invalidateQueries({ queryKey: ["dns-records"] })
    },
    onError: (e) => apiErrorToast(e),
  })
  const query = useQuery({
    queryKey: queryKey ?? ["dns-records", "unused"],
    queryFn: () =>
      api<Paginated<DnsRecord>>(`/api/dns-records/?${params}&page_size=500`),
    enabled: providedRows === undefined,
  })
  const rows = providedRows ?? query.data?.results ?? []

  // When an import fails only because no prefix contains the address, we open a
  // small "create prefix" dialog (pre-filled with a suggested CIDR) and retry.
  const [needPrefix, setNeedPrefix] = useState<{
    rec: DnsRecord
    cidr: string
    vrf_id?: string
  } | null>(null)

  const importOne = useMutation({
    mutationFn: (rec: DnsRecord) =>
      api<{ ok: boolean; error?: string }>(
        `/api/dns-records/${rec.id}/import/`,
        { method: "POST", body: "{}" }
      ),
    onSuccess: () => {
      toast.success("Added to IPAM")
      qc.invalidateQueries({ queryKey: ["dns-records"] })
    },
    onError: (e, rec) => {
      const body =
        e instanceof ApiError ? (e.body as Record<string, unknown>) : null
      if (body?.reason === "no_prefix") {
        setNeedPrefix({
          rec,
          cidr: String(body.suggested_prefix ?? ""),
          ...(body.vrf_id ? { vrf_id: String(body.vrf_id) } : {}),
        })
      } else {
        apiErrorToast(e)
      }
    },
  })

  const createPrefix = useMutation({
    mutationFn: (cidr: string) =>
      api("/api/prefixes/", {
        method: "POST",
        body: JSON.stringify({
          cidr,
          ...(needPrefix?.vrf_id ? { vrf_id: needPrefix.vrf_id } : {}),
        }),
      }),
    onSuccess: () => {
      const rec = needPrefix?.rec
      setNeedPrefix(null)
      qc.invalidateQueries({ queryKey: ["prefixes"] })
      toast.success("Prefix created")
      if (rec) importOne.mutate(rec) // retry the import into the new prefix
    },
    onError: (e) => apiErrorToast(e),
  })

  // Booleans, not `rows`, because `rows` is a fresh array every render and
  // would rebuild the columns each time.
  const anyToImport = rows.some(addable)
  const anyManaged = rows.some((r) => r.managed)

  const [selected, setSelected] = useState<DnsRecord[]>([])
  const toImport = selected.filter(addable)
  const bulk = useDnsBulkImport(() => setSelected([]))
  const selectable = bulkImport && canImport && anyToImport

  const onServer = useOnServer("dns")
  const columns = useMemo(() => {
    const cols = dnsRecordColumns(showZone)
    if (selectable) cols.unshift(selectionColumn<DnsRecord>())
    // Only add an action column when some row can actually use it. Synced
    // records already in IPAM can do neither, and an always-empty column
    // renders as a narrow unexplained sliver at the right edge.
    if (canImport && anyToImport)
      cols.push({
        id: "import",
        header: "",
        enableSorting: false,
        cell: ({ row }) =>
          !addable(row.original) ? null : (
            <Button
              writes="POST /api/dns-records/{}/import/"
              size="sm"
              variant="outline"
              className="h-7 px-2 text-xs"
              disabled={importOne.isPending}
              onClick={() => importOne.mutate(row.original)}
            >
              Add to IPAM
            </Button>
          ),
      })
    if (editable && anyManaged && (canChange || canDelete))
      cols.push({
        id: "actions",
        header: "",
        enableSorting: false,
        cell: ({ row }) =>
          row.original.managed ? (
            <OutsideGate
              why={onServer(row.original.connection)}
              className="flex justify-end"
            >
              {canChange && (
                <Button
                  size="xs"
                  variant="ghost"
                  title="Edit record"
                  onClick={() => setEditRec(row.original)}
                >
                  <Pencil className="h-3.5 w-3.5" />
                </Button>
              )}
              {canDelete && (
                <Button
                  size="xs"
                  variant="ghost"
                  className="text-destructive hover:text-destructive"
                  title="Delete record"
                  disabled={del.isPending}
                  onClick={() => del.mutate(row.original)}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              )}
            </OutsideGate>
          ) : null,
      })
    return cols
  }, [
    showZone,
    canImport,
    anyToImport,
    anyManaged,
    importOne,
    editable,
    canChange,
    canDelete,
    del,
    selectable,
    onServer,
  ])

  if (query.isError) return <QueryError error={query.error} />
  const table =
    rows.length === 0 && (providedRows !== undefined || query.data) ? (
      <EmptyState title={empty} />
    ) : (
      <DataTable
        data={rows}
        total={providedRows ? undefined : query.data?.count}
        columns={columns}
        tableId={tableId}
        flexColumn="name"
        searchable={searchable}
        searchPlaceholder="Search records…"
        {...(selectable && {
          onSelectedRowsChange: setSelected,
          selectedRows: selected,
        })}
      />
    )
  return (
    <>
      {table}
      {selectable && selected.length > 0 && (
        <div className="pointer-events-none fixed inset-x-0 bottom-4 z-40 flex justify-center">
          <div className="pointer-events-auto flex items-center gap-2 rounded-lg border border-border bg-popover px-2 py-1.5 text-popover-foreground shadow-lg">
            <span className="pl-2 text-xs font-medium text-foreground">
              {selected.length} selected
            </span>
            <span className="h-4 w-px bg-border" />
            <Button
              writes="POST /api/dns-records/import_unmatched/"
              size="sm"
              variant="ghost"
              className="h-7 px-2"
              disabled={toImport.length === 0 || bulk.isPending}
              onClick={() => bulk.mutate(toImport.map((r) => r.id))}
            >
              {bulk.isPending ? "Adding…" : `Add ${toImport.length} to IPAM`}
            </Button>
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
      <Dialog
        open={needPrefix !== null}
        onOpenChange={(o) => !o && setNeedPrefix(null)}
      >
        <DialogContent size="sm">
          <DialogHeader>
            <DialogTitle>Create prefix</DialogTitle>
          </DialogHeader>
          <p className="text-sm text-muted-foreground">
            No prefix contains{" "}
            <span className="font-mono">{needPrefix?.rec.ip}</span>. Create one
            to import this record into IPAM.
          </p>
          <FormText
            label="Prefix (CIDR)"
            value={needPrefix?.cidr ?? ""}
            onChange={(v) => setNeedPrefix((n) => (n ? { ...n, cidr: v } : n))}
            mono
          />
          <DialogFooter>
            <Button variant="ghost" onClick={() => setNeedPrefix(null)}>
              Cancel
            </Button>
            <Button
              disabled={!needPrefix?.cidr.trim() || createPrefix.isPending}
              onClick={() =>
                needPrefix && createPrefix.mutate(needPrefix.cidr.trim())
              }
            >
              {createPrefix.isPending ? "Creating…" : "Create & import"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <DnsRecordDialog
        open={editRec !== null}
        onOpenChange={(o) => !o && setEditRec(null)}
        record={editRec}
      />
    </>
  )
}
