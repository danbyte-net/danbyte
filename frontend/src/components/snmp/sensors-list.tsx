import { savedName } from "@/lib/change-set-request"
import { useMemo, useRef, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { Copy, Download, Upload } from "lucide-react"

import { api, type Paginated, type SnmpSensor } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { Button } from "@/components/ui/button"
import { IconTip } from "@/components/icon-tip"
import { Badge } from "@/components/ui/badge"
import { Textarea } from "@/components/ui/textarea"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { FormCheckbox } from "@/components/forms"
import { SensorDialog } from "@/components/device-sensors-card"
import { ComponentDeleteDialog } from "@/components/component-delete-dialog"
import { ListPageShell } from "@/components/list-page-shell"
import { DataTable, SortHeader } from "@/components/data-table"
import { RowActions } from "@/components/row-actions"
import type { ColumnDef } from "@tanstack/react-table"
import { apiErrorToast } from "@/lib/api-toast"

interface SensorPack {
  danbyte_snmp_sensor_pack: number
  count: number
  sensors: Record<string, unknown>[]
}

interface ImportResult {
  created: number
  updated: number
  skipped: number
  unbound_device_types: string[]
  errors: { index: number; name?: string; error: unknown }[]
}

/**
 * The sensor catalog - every custom SNMP sensor in the tenant, in one place.
 *
 * Sensors are per-vendor OID archaeology: once someone works out that a Lenovo
 * chassis reports drive health at `1.3.6.1.4.1.2.3.51.3.1.12.2.1.3`, that
 * knowledge should be reusable rather than rediscovered. So the catalog exports
 * to a JSON pack and imports one back - between device types, between tenants,
 * between deployments, or pasted from someone else's notes.
 */
export function SnmpSensors() {
  const { canManage, isLoading: meLoading } = useMe()
  const qc = useQueryClient()
  const [q, setQ] = useState("")
  const [editing, setEditing] = useState<SnmpSensor | null>(null)
  const [adding, setAdding] = useState(false)
  const [deleting, setDeleting] = useState<SnmpSensor | null>(null)
  const [importOpen, setImportOpen] = useState(false)

  const list = useQuery({
    queryKey: ["snmp-sensors", "catalog"],
    queryFn: () =>
      api<Paginated<SnmpSensor>>("/api/monitoring/snmp-sensors/?page_size=200"),
  })
  const sensors = list.data?.results ?? []
  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase()
    if (!needle) return sensors
    return sensors.filter((s) =>
      [s.name, s.oid, s.item_kind, s.device_type_name ?? "all types"]
        .join(" ")
        .toLowerCase()
        .includes(needle)
    )
  }, [sensors, q])

  const duplicate = useMutation({
    mutationFn: (s: SnmpSensor) =>
      api<SnmpSensor>("/api/monitoring/snmp-sensors/", {
        method: "POST",
        body: JSON.stringify({
          name: `${s.name} copy`,
          description: s.description,
          device_type: s.device_type,
          oid: s.oid,
          walk: s.walk,
          item_kind: s.item_kind,
          name_template: s.name_template,
          value_map: s.value_map,
          absent_status: s.absent_status,
          apply_mode: s.apply_mode,
          enabled: false, // a copy starts off until you've retargeted it
        }),
      }),
    onSuccess: (row) => {
      toast.success("Sensor copied. It is off until you turn it on.")
      qc.invalidateQueries({ queryKey: ["snmp-sensors"] })
      setEditing(row)
    },
    onError: (e) => apiErrorToast(e),
  })

  // Download rather than show: a pack is a file you keep, and the browser's
  // save dialog is the right place to name it.
  const exportPack = async () => {
    try {
      const pack = await api<SensorPack>("/api/monitoring/snmp-sensors/export/")
      const blob = new Blob([JSON.stringify(pack, null, 2)], {
        type: "application/json",
      })
      const url = URL.createObjectURL(blob)
      const a = document.createElement("a")
      a.href = url
      a.download = savedName("danbyte-snmp-sensors.json")
      a.click()
      URL.revokeObjectURL(url)
      toast.success(
        `Exported ${pack.count} sensor${pack.count === 1 ? "" : "s"}`
      )
    } catch (e) {
      apiErrorToast(e)
    }
  }

  const columns = useMemo(
    () =>
      buildColumns({
        onEdit: setEditing,
        onDelete: setDeleting,
        onCopy: duplicate.mutate,
        copying: duplicate.isPending,
      }),
    [duplicate.mutate, duplicate.isPending]
  )

  if (meLoading) return null
  if (!canManage)
    return (
      <p className="text-sm text-muted-foreground">
        Only tenant administrators can open this page.
      </p>
    )

  return (
    <>
      <ListPageShell
        title="SNMP sensors"
        count={filtered.length}
        search={{
          value: q,
          onChange: setQ,
          placeholder: "Search name, OID, kind, device type…",
        }}
        add={
          <Button
            writes="POST /api/monitoring/snmp-sensors/"
            size="sm"
            onClick={() => setAdding(true)}
          >
            Add sensor
          </Button>
        }
        actions={
          <>
            <Button
              writes="POST /api/monitoring/snmp-sensors/import/"
              size="sm"
              variant="outline"
              onClick={() => setImportOpen(true)}
            >
              <Upload className="h-3.5 w-3.5" /> Import pack
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={exportPack}
              disabled={sensors.length === 0}
            >
              <Download className="h-3.5 w-3.5" /> Export pack
            </Button>
          </>
        }
        query={list}
      >
        <DataTable
          data={filtered}
          columns={columns}
          tableId="snmp-sensors"
          flexColumn="oid"
        />
      </ListPageShell>

      {/* Passing the sensor's own binding as `deviceTypeId` means the dialog's
          "this device type only" tick keeps it, and clearing it widens the
          sensor to all types. */}
      <SensorDialog
        deviceTypeId={editing?.device_type ?? null}
        sensor={editing}
        open={adding || !!editing}
        onOpenChange={(o) => {
          if (!o) {
            setAdding(false)
            setEditing(null)
          }
        }}
        onSaved={() => {
          setAdding(false)
          setEditing(null)
          qc.invalidateQueries({ queryKey: ["snmp-sensors"] })
        }}
      />

      <ComponentDeleteDialog
        endpoint="monitoring/snmp-sensors"
        queryKeys={[["snmp-sensors"]]}
        // The shared dialog also renders a cabled-port warning; a sensor has no
        // cable, so it's explicitly null rather than absent.
        item={
          deleting
            ? { id: deleting.id, name: deleting.name, cable: null }
            : null
        }
        warning="The devices keep the last status from this sensor."
        onOpenChange={(o) => !o && setDeleting(null)}
      />

      <ImportDialog
        open={importOpen}
        onOpenChange={setImportOpen}
        onDone={() => qc.invalidateQueries({ queryKey: ["snmp-sensors"] })}
      />
    </>
  )
}

/** Paste or upload a pack. Skips slugs that already exist unless you ask for a
 * replace - an import shouldn't quietly rewrite a sensor somebody tuned. */
function buildColumns({
  onEdit,
  onDelete,
  onCopy,
  copying,
}: {
  onEdit: (s: SnmpSensor) => void
  onDelete: (s: SnmpSensor) => void
  onCopy: (s: SnmpSensor) => void
  copying: boolean
}): ColumnDef<SnmpSensor>[] {
  return [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <span className="font-medium">{row.original.name}</span>
      ),
    },
    {
      id: "oid",
      accessorKey: "oid",
      header: "OID",
      cell: ({ row }) => (
        <span className="block truncate font-mono text-[11px] text-muted-foreground">
          {row.original.oid}
        </span>
      ),
    },
    {
      id: "kind",
      accessorKey: "item_kind",
      header: ({ column }) => <SortHeader column={column} label="Kind" />,
      cell: ({ row }) => (
        <Badge variant="secondary" className="capitalize">
          {row.original.item_kind}
        </Badge>
      ),
    },
    {
      id: "reads",
      accessorFn: (s) => (s.walk ? "Table" : "Single value"),
      header: "Reads",
    },
    {
      id: "device_type",
      accessorFn: (s) => s.device_type_name ?? "All device types",
      header: ({ column }) => (
        <SortHeader column={column} label="Device type" />
      ),
      cell: ({ row: { original: s } }) =>
        s.device_type ? (
          <Link
            to="/device-types/$id"
            params={{ id: s.device_type }}
            search={{ tab: "sensors" }}
            className="link"
          >
            {s.device_type_name}
          </Link>
        ) : (
          <span className="text-muted-foreground">All device types</span>
        ),
    },
    {
      id: "sets_status",
      accessorFn: (s) => (s.apply_mode === "auto" ? "Yes" : "No"),
      header: "Sets status",
    },
    {
      id: "enabled",
      accessorKey: "enabled",
      header: "Enabled",
      cell: ({ row }) =>
        row.original.enabled ? (
          <Badge variant="success">Enabled</Badge>
        ) : (
          <Badge variant="outline">Disabled</Badge>
        ),
    },
    {
      id: "actions",
      enableHiding: false,
      cell: ({ row }) => (
        <RowActions
          extra={
            <IconTip label="Copy">
              <Button
                writes="POST /api/monitoring/snmp-sensors/"
                size="icon-sm"
                variant="ghost"
                aria-label={`Copy ${row.original.name}`}
                onClick={() => onCopy(row.original)}
                disabled={copying}
              >
                <Copy className="h-3.5 w-3.5" />
              </Button>
            </IconTip>
          }
          onEdit={() => onEdit(row.original)}
          onDelete={() => onDelete(row.original)}
        />
      ),
    },
  ]
}

function ImportDialog({
  open,
  onOpenChange,
  onDone,
}: {
  open: boolean
  onOpenChange: (o: boolean) => void
  onDone: () => void
}) {
  const [text, setText] = useState("")
  const [replace, setReplace] = useState(false)
  const [result, setResult] = useState<ImportResult | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const run = useMutation({
    mutationFn: () => {
      let parsed: unknown
      try {
        parsed = JSON.parse(text)
      } catch {
        throw new Error("This is not valid JSON.")
      }
      return api<ImportResult>(
        `/api/monitoring/snmp-sensors/import/${replace ? "?replace=1" : ""}`,
        { method: "POST", body: JSON.stringify(parsed) }
      )
    },
    onSuccess: (r) => {
      setResult(r)
      const parts = [
        r.created ? `${r.created} added` : "",
        r.updated ? `${r.updated} updated` : "",
        r.skipped ? `${r.skipped} skipped` : "",
      ].filter(Boolean)
      toast.success(parts.join(" · ") || "Nothing was changed")
      onDone()
    },
    onError: (e) => apiErrorToast(e),
  })

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!o) {
          setText("")
          setResult(null)
          setReplace(false)
        }
        onOpenChange(o)
      }}
    >
      <DialogContent size="xl">
        <DialogHeader>
          <DialogTitle>Import a sensor pack</DialogTitle>
        </DialogHeader>
        <p className="text-xs text-muted-foreground">
          Paste a pack or choose a file. A sensor for a device type you don't
          have is imported too, and used on all device types.
        </p>
        <input
          ref={fileRef}
          type="file"
          accept="application/json,.json"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0]
            if (!f) return
            void f.text().then(setText)
          }}
        />
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant="outline"
            onClick={() => fileRef.current?.click()}
          >
            <Upload className="h-3.5 w-3.5" /> Choose file…
          </Button>
          <FormCheckbox
            label="Replace sensors that already exist"
            checked={replace}
            onChange={setReplace}
          />
        </div>
        <Textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={10}
          spellCheck={false}
          placeholder='{"danbyte_snmp_sensor_pack": 1, "sensors": [ … ]}'
          className="font-mono text-[11px]"
        />
        {result && (
          <div className="grid gap-1 rounded-md border border-border bg-muted/30 p-2 text-[11px]">
            <span>
              {result.created} added · {result.updated} updated ·{" "}
              {result.skipped} skipped
            </span>
            {result.unbound_device_types.length > 0 && (
              <span className="text-amber-600 dark:text-amber-400">
                Not in Danbyte: {result.unbound_device_types.join(", ")}. Their
                sensors run on all device types until you choose one.
              </span>
            )}
            {result.errors.map((e, i) => (
              <span key={i} className="text-destructive">
                {e.name ?? `#${e.index}`}: {JSON.stringify(e.error)}
              </span>
            ))}
          </div>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Close
          </Button>
          <Button
            writes="POST /api/monitoring/snmp-sensors/import/"
            onClick={() => run.mutate()}
            disabled={!text.trim() || run.isPending}
          >
            {run.isPending ? "Importing…" : "Import"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
