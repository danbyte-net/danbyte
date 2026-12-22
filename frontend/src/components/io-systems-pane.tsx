import { useMemo, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Plus } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { IoDevice, IoSystem } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import { invalidateIoViews } from "@/lib/io-systems"
import { objCan, useMe } from "@/lib/use-me"
import { buildIoDeviceColumns } from "@/components/columns/io-device-columns"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { IoDeviceDialog } from "@/components/io-device-dialog"
import { IoSystemDialog } from "@/components/io-system-form"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { RowActions } from "@/components/row-actions"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Section } from "@/components/ui/section"

export type IoSystemsScope = { controller: string } | { station: string }

/** The I/O systems a device, or a station's devices, control. */
export function useIoSystems(scope: IoSystemsScope, enabled = true) {
  const qs = new URLSearchParams(scope).toString()
  return useQuery({
    queryKey: ["io-systems", qs],
    queryFn: () => apiAll<IoSystem>(`/api/io-systems/?${qs}`),
    enabled,
  })
}

/** The I/O systems tab (#570) of a station and of a controller: each I/O
 * system with its devices. */
export function IoSystemsPane({
  scope,
  controllerId,
  siteId,
}: {
  scope: IoSystemsScope
  /** The controller a new I/O system starts with. */
  controllerId?: string
  siteId?: string
}) {
  const { canDo } = useMe()
  const [adding, setAdding] = useState(false)
  const q = useIoSystems(scope)
  if (q.isPending) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  const systems = q.data.results
  const add = canDo("iosystem", "add") && (
    <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
      <Plus className="h-3.5 w-3.5" /> Add I/O system
    </Button>
  )
  return (
    <div className="grid gap-6">
      {systems.length === 0 ? (
        <EmptyState title="No I/O systems yet.">
          {add && <div className="mt-3">{add}</div>}
        </EmptyState>
      ) : (
        <>
          {add && <div className="flex justify-end">{add}</div>}
          {systems.map((s) => (
            <IoSystemSection
              key={s.id}
              system={s}
              showController={"station" in scope}
            />
          ))}
        </>
      )}
      {adding && (
        <IoSystemDialog
          controllerId={controllerId}
          siteId={siteId}
          onClose={() => setAdding(false)}
        />
      )}
    </div>
  )
}

/** One I/O system: its name, protocol and number over the table of its
 * devices. On its own page (`own`) the header is the page's. */
export function IoSystemSection({
  system: s,
  showController = false,
  own = false,
}: {
  system: IoSystem
  showController?: boolean
  own?: boolean
}) {
  const { canDo } = useMe()
  const qc = useQueryClient()
  const canEdit = objCan(s, "change", canDo("iosystem", "change"))
  const canDelete = objCan(s, "delete", canDo("iosystem", "delete"))
  const noController = !s.controller && !s.controller_hidden
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<IoDevice | null>(null)
  const [removing, setRemoving] = useState<IoDevice | null>(null)
  const [editingSystem, setEditingSystem] = useState(false)
  const [deleting, setDeleting] = useState(false)

  const q = useQuery({
    queryKey: ["io-devices", "system", s.id],
    queryFn: () => apiAll<IoDevice>(`/api/io-devices/?io_system=${s.id}`),
  })
  const rows = q.data?.results ?? []
  const remove = useMutation({
    mutationFn: (r: IoDevice) =>
      api<void>(`/api/io-devices/${r.id}/`, { method: "DELETE" }),
    onSuccess: (_, r) => {
      toast.success(`Removed ${r.device?.name ?? "I/O device"}`)
      invalidateIoViews(qc)
      setRemoving(null)
    },
    onError: (err) => apiErrorToast(err),
  })
  const columns = useMemo(
    () =>
      buildIoDeviceColumns({
        protocol: s.protocol,
        actions: canEdit
          ? { onEdit: setEditing, onDelete: setRemoving, deleteLabel: "Remove" }
          : undefined,
      }),
    [s.protocol, canEdit]
  )

  return (
    <>
      <Section
        title={
          own ? (
            "I/O devices"
          ) : (
            <Link
              to="/io-systems/$id"
              params={{ id: s.id }}
              className="link text-sm tracking-normal normal-case"
            >
              {s.name}
            </Link>
          )
        }
        badge={
          own ? undefined : (
            <>
              <Badge variant="secondary">{s.protocol_display}</Badge>
              {s.number != null && (
                <span className="num text-xs text-muted-foreground">
                  {s.number}
                </span>
              )}
              {showController && s.controller && (
                <Link
                  to="/devices/$id"
                  params={{ id: s.controller.id }}
                  className="link text-xs"
                >
                  {s.controller.name}
                </Link>
              )}
            </>
          )
        }
        actions={
          <>
            {canEdit && (
              <Button
                size="sm"
                disabled={!q.isSuccess || noController}
                onClick={() => setAdding(true)}
              >
                <Plus className="h-3.5 w-3.5" /> Add I/O device
              </Button>
            )}
            {!own && (canEdit || canDelete) && (
              <RowActions
                onEdit={canEdit ? () => setEditingSystem(true) : undefined}
                onDelete={canDelete ? () => setDeleting(true) : undefined}
              />
            )}
          </>
        }
      >
        {noController && canEdit && (
          <p className="mb-2 text-sm text-muted-foreground">
            No controller.{" "}
            <Link
              to="/io-systems/$id/edit"
              params={{ id: s.id }}
              className="link"
            >
              Pick one
            </Link>
          </p>
        )}
        {q.isPending ? (
          <Loading />
        ) : q.isError ? (
          <QueryError error={q.error} />
        ) : rows.length === 0 ? (
          <EmptyState title="No I/O devices yet." />
        ) : (
          <DataTable
            data={rows}
            columns={columns}
            flexColumn="description"
            tableId="io-devices"
            embedded
            searchable={rows.length > 10}
            searchPlaceholder="Search I/O devices…"
          />
        )}
      </Section>
      {(adding || editing) && (
        <IoDeviceDialog
          system={s}
          item={editing ?? undefined}
          rows={rows}
          onClose={() => {
            setAdding(false)
            setEditing(null)
          }}
        />
      )}
      {editingSystem && (
        <IoSystemDialog
          item={s}
          siteId={s.site?.id}
          onClose={() => setEditingSystem(false)}
        />
      )}
      <ConfirmDialog
        open={!!removing}
        onOpenChange={(o) => !o && setRemoving(null)}
        title={`Remove ${removing?.device?.name ?? "I/O device"} from ${s.name}?`}
        description="The device itself stays."
        confirmLabel="Remove"
        pendingLabel="Removing…"
        pending={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)}
      />
      <IoSystemDeleteDialog
        system={deleting ? s : null}
        onOpenChange={setDeleting}
      />
    </>
  )
}

/** Deleting an I/O system drops its list; the devices stay. */
export function IoSystemDeleteDialog({
  system: s,
  onOpenChange,
  onDeleted,
}: {
  system: IoSystem | null
  onOpenChange: (open: boolean) => void
  onDeleted?: () => void
}) {
  const qc = useQueryClient()
  const m = useMutation({
    mutationFn: (target: IoSystem) =>
      api<void>(`/api/io-systems/${target.id}/`, { method: "DELETE" }),
    onSuccess: (_, target) => {
      toast.success(`Deleted ${target.name}`)
      onOpenChange(false)
      onDeleted?.()
      invalidateIoViews(qc)
    },
    onError: (err) => apiErrorToast(err),
  })
  const n = s?.device_count ?? 0
  return (
    <ConfirmDialog
      open={!!s}
      onOpenChange={onOpenChange}
      title={`Delete I/O system ${s?.name ?? ""}?`}
      description={
        n > 0
          ? `Its ${n} ${n === 1 ? "I/O device leaves" : "I/O devices leave"} it, with their numbers and names. The devices themselves stay.`
          : "This action can't be undone."
      }
      pending={m.isPending}
      onConfirm={() => s && m.mutate(s)}
    />
  )
}
