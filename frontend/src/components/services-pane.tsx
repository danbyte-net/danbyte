import { useMemo, useState } from "react"
import { DevicePicker } from "@/components/device-picker"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Pencil, Plus, Radar, Trash2 } from "lucide-react"
import { type ColumnDef } from "@tanstack/react-table"
import { toast } from "sonner"

import {
  api,
  ApiError,
  type Paginated,
  type Service,
  type ServiceWritePayload,
  type ServiceTemplate,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import {
  FormCheckbox,
  FormCombobox,
  FormFooter,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { buildServiceColumns } from "@/components/columns/service-columns"
import { DataTable } from "@/components/data-table"
import { IpPicker } from "@/components/ip-picker"
import { QueryError } from "@/components/query-error"
import { apiErrorToast } from "@/lib/api-toast"
import { useOpened } from "@/lib/edit-conflict"
import { useSaveObject } from "@/lib/save-object"
import {
  EMPTY_SERVICE_PORTS,
  parseServicePorts,
  ServicePortsField,
  servicePortsFromApi,
  servicePortsLabel,
  type ServicePortsValue,
} from "@/components/service-ports-field"

/** `ip`: services on one address, whose device or VM (when it has one) a new
 * service gets as well. */
type Parent =
  | { kind: "device" | "vm"; id: string }
  | { kind: "ip"; id: string; device?: string; vm?: string }

/** Parse a free-text "443, 8443 22" field into a deduped, valid port list. */
// Thrown to abort the save when a port field is wrong: the message is already
// on the field, so onError skips its generic toast.
const CLIENT_INVALID_PORTS = "client-invalid-ports"

export function parsePorts(input: string): number[] {
  const seen = new Set<number>()
  const out: number[] = []
  for (const tok of input.split(/[,\s]+/)) {
    if (tok === "") continue
    const n = Number(tok)
    if (!Number.isInteger(n) || n < 1 || n > 65535) continue
    if (seen.has(n)) continue
    seen.add(n)
    out.push(n)
  }
  return out
}

export function ServicesPane({
  parent,
  parentHasPrimaryIp,
}: {
  parent: Parent
  /** Whether the parent device/VM has a primary IP. When false, a service with
   * no IP of its own can't resolve a target, so Monitor is disabled. Undefined
   * (caller can't tell) keeps Monitor enabled and falls back to the error toast. */
  parentHasPrimaryIp?: boolean
}) {
  const qc = useQueryClient()
  const [editing, setEditing] = useState<Service | null>(null)
  const [adding, setAdding] = useState(false)
  const [deleting, setDeleting] = useState<Service | null>(null)

  const queryParam = parent.kind === "ip" ? "ip_address" : parent.kind
  const q = useQuery({
    queryKey: ["services", parent.kind, parent.id],
    queryFn: () => apiAll<Service>(`/api/services/?${queryParam}=${parent.id}`),
    // The status is live while something here is monitored.
    refetchInterval: (query) =>
      query.state.data?.results.some((s) => s.monitored) ? 60_000 : false,
  })
  const rows = q.data?.results ?? []

  const invalidate = () =>
    qc.invalidateQueries({ queryKey: ["services", parent.kind, parent.id] })

  // Monitoring is a flag on the service - toggling PATCHes `monitored` and the
  // backend reconciles the per-port checks (monitoring/service_checks.py).
  const toggle = useMutation({
    mutationFn: (svc: Service) =>
      api<Service>(`/api/services/${svc.id}/`, {
        method: "PATCH",
        body: JSON.stringify({ monitored: !svc.monitored }),
      }),
    onSuccess: (saved) => {
      if (saved.monitored && saved.check_count === 0)
        toast.warning(
          `${saved.name} is monitored, but has no target IP yet - set an IP on the service or a primary IP on its device/VM.`
        )
      else if (saved.monitored)
        toast.success(
          `Monitoring ${saved.check_count} port(s) on ${saved.name}`
        )
      else toast.success(`Stopped monitoring ${saved.name}`)
      invalidate()
      qc.invalidateQueries({ queryKey: ["prefix-checks"] })
      qc.invalidateQueries({ queryKey: ["ip-mon-status"] })
    },
    onError: (err) => {
      const detail =
        err instanceof ApiError && err.body && typeof err.body === "object"
          ? String((err.body as { detail?: unknown }).detail ?? err.message)
          : (err as Error).message
      toast.error(detail)
    },
  })

  const columns = useMemo<ColumnDef<Service>[]>(
    () => [
      // The shared service columns, rendered plainly: this pane's own edit
      // dialog is the way into a row, so name / IP aren't links here.
      ...buildServiceColumns<Service>({
        include: [
          "name",
          "ports",
          "ip",
          "software",
          "monitored",
          "source",
          "last_seen",
          "description",
        ],
        linked: false,
      }),
      {
        id: "actions",
        header: "",
        cell: ({ row }) => {
          const svc = row.original
          // The backend resolves a target from the service's own IP, falling
          // back to the parent device/VM's primary IP. When neither exists we
          // still allow enabling - it parks as "No IP" until one appears - but
          // hint that in the tooltip.
          const hasTarget = !!svc.ip_address || parentHasPrimaryIp !== false
          return (
            <div className="flex items-center justify-end gap-0.5">
              <Button
                variant={svc.monitored ? "secondary" : "outline"}
                size="sm"
                className="h-7"
                title={
                  svc.monitored
                    ? "Stop monitoring this service"
                    : hasTarget
                      ? "Monitor each port of this service"
                      : "Enable monitoring - activates once the service or its device/VM has an IP"
                }
                disabled={toggle.isPending}
                onClick={() => toggle.mutate(svc)}
              >
                <Radar className="h-3.5 w-3.5" />
                {svc.monitored ? "Stop monitoring" : "Monitor"}
              </Button>
              <Button
                variant="ghost"
                size="icon"
                className="h-7 w-7 text-muted-foreground hover:text-foreground"
                title="Edit"
                onClick={() => setEditing(svc)}
              >
                <Pencil className="h-3.5 w-3.5" />
                <span className="sr-only">Edit</span>
              </Button>
              <Button
                variant="ghost"
                size="icon"
                className="h-7 w-7 text-muted-foreground hover:text-destructive"
                title="Delete"
                onClick={() => setDeleting(svc)}
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span className="sr-only">Delete</span>
              </Button>
            </div>
          )
        },
      },
    ],
    [toggle, parentHasPrimaryIp]
  )

  if (q.isLoading)
    return <p className="text-sm text-muted-foreground">Loading…</p>
  if (q.isError) return <QueryError error={q.error} />

  return (
    <div className="space-y-3">
      <div className="flex justify-end">
        <Button size="sm" onClick={() => setAdding(true)}>
          <Plus className="h-3.5 w-3.5" /> Add service
        </Button>
      </div>

      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">No services yet.</p>
      ) : (
        <DataTable
          data={rows}
          total={q.data?.count}
          columns={columns}
          flexColumn="description"
          embedded
          searchable
          searchPlaceholder="Search services…"
        />
      )}

      <ServiceFormDialog
        parent={parent}
        service={editing}
        open={adding || editing != null}
        onOpenChange={(o) => {
          if (!o) {
            setAdding(false)
            setEditing(null)
          }
        }}
        onSaved={() => {
          invalidate()
          setAdding(false)
          setEditing(null)
        }}
      />

      <ServiceDeleteDialog
        service={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={invalidate}
      />
    </div>
  )
}

/** Create/edit form for one service, in a dialog. Shared by the device/VM
 * Services tab (create + edit) and the service detail page's Edit action -
 * services have no `/services/$id/edit` route, this dialog *is* the editor. */
export function ServiceFormDialog({
  parent,
  service,
  open,
  onOpenChange,
  onSaved,
}: {
  /** Which device/VM a *new* service attaches to. Omitted when editing: the
   * parent is fixed and the PATCH payload never carries it. */
  parent?: Parent
  service: Service | null
  open: boolean
  onOpenChange: (open: boolean) => void
  onSaved: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="lg" className="max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>
            {service ? `Edit ${service.name}` : "Add service"}
          </DialogTitle>
        </DialogHeader>
        {open && (
          <ServiceForm
            parent={parent}
            service={service}
            onSaved={onSaved}
            onCancel={() => onOpenChange(false)}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

function ServiceForm({
  parent,
  service,
  onSaved,
  onCancel,
}: {
  parent?: Parent
  service: Service | null
  onSaved: () => void
  onCancel: () => void
}) {
  const isEdit = !!service
  const { fieldErrors, handleApiError } = useFieldErrors()
  const opened = useOpened(service, "/api/services/")
  const saveObject = useSaveObject()

  const [name, setName] = useState(service?.name ?? "")
  const [ports, setPorts] = useState<ServicePortsValue>(
    service
      ? servicePortsFromApi(
          service.protocol_ports,
          service.protocol,
          service.ports
        )
      : EMPTY_SERVICE_PORTS
  )
  const [portErrors, setPortErrors] = useState<{
    tcp: string | null
    udp: string | null
  }>({ tcp: null, udp: null })
  const [description, setDescription] = useState(service?.description ?? "")
  const [ipId, setIpId] = useState<string | null>(
    service?.ip_address?.id ?? (parent?.kind === "ip" ? parent.id : null)
  )
  const [monitored, setMonitored] = useState(service?.monitored ?? false)
  const [templateId, setTemplateId] = useState<string | null>(null)
  // Opened from the fleet Services list there's no parent yet - the operator
  // picks the device here (#112). Device/VM tabs pass `parent` and hide this.
  const [pickedDeviceId, setPickedDeviceId] = useState<string | null>(null)

  // "From template" (create only) - pick a saved ServiceTemplate and stamp its
  // name / protocol / ports / description into the form. A reusable definition
  // ("HTTPS - TCP 443") you apply on a device.
  const templates = useQuery({
    queryKey: ["service-templates", "all"],
    queryFn: () =>
      api<Paginated<ServiceTemplate>>("/api/service-templates/?page_size=200"),
    enabled: !isEdit,
    staleTime: 5 * 60_000,
  })
  const templateOptions = useMemo(
    () =>
      (templates.data?.results ?? []).map((t) => ({
        value: t.id,
        label: `${t.name} · ${servicePortsLabel(
          t.protocol_ports,
          t.protocol,
          t.ports
        )}`,
      })),
    [templates.data]
  )
  const applyTemplate = (id: string | null) => {
    setTemplateId(id)
    const t = templates.data?.results.find((x) => x.id === id)
    if (!t) return
    setName(t.name)
    setPorts(servicePortsFromApi(t.protocol_ports, t.protocol, t.ports))
    if (t.description) setDescription(t.description)
  }

  const mutation = useMutation({
    mutationFn: () => {
      const parsed = parseServicePorts(ports)
      setPortErrors({ tcp: parsed.errors.tcp, udp: parsed.errors.udp })
      if (parsed.errors.tcp || parsed.errors.udp || parsed.errors.form) {
        if (parsed.errors.form)
          setPortErrors({ tcp: parsed.errors.form, udp: null })
        throw new Error(CLIENT_INVALID_PORTS)
      }
      const payload: ServiceWritePayload = {
        name: name.trim(),
        protocol: parsed.protocol,
        ports: parsed.ports,
        protocol_ports: parsed.protocol_ports,
        description: description.trim(),
        ip_address_id: ipId,
        monitored,
      }
      if (!isEdit && parent) {
        if (parent.kind === "ip") {
          if (parent.device) payload.device_id = parent.device
          else if (parent.vm) payload.virtual_machine_id = parent.vm
        } else if (parent.kind === "device") payload.device_id = parent.id
        else payload.virtual_machine_id = parent.id
      } else if (!isEdit && pickedDeviceId) {
        payload.device_id = pickedDeviceId
      }
      return saveObject<Service>({
        objectType: "api.service",
        endpoint: "/api/services/",
        id: isEdit ? service!.id : undefined,
        base: opened,
        payload,
      })
    },
    onSuccess: (saved) => {
      toast.success(isEdit ? `Updated ${saved.name}` : `Created ${saved.name}`)
      onSaved()
    },
    onError: (err) => {
      if ((err as Error).message === CLIENT_INVALID_PORTS) return
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        mutation.mutate()
      }}
      className="grid gap-4"
    >
      {!isEdit && !parent && (
        <DevicePicker
          label="Device"
          value={pickedDeviceId}
          onChange={setPickedDeviceId}
          error={fieldErrors.device_id}
        />
      )}
      {!isEdit && templateOptions.length > 0 && (
        <FormCombobox
          label="From template"
          hint="optional - prefills the fields below"
          value={templateId}
          onChange={applyTemplate}
          options={templateOptions}
          noneLabel="None"
          placeholder="Start from a saved template…"
          searchPlaceholder="Search templates…"
          emptyText="No templates."
        />
      )}
      <FormText
        label="Name"
        required
        autoFocus={!isEdit}
        value={name}
        onChange={setName}
        placeholder="HTTPS"
        error={fieldErrors.name}
      />
      <ServicePortsField
        value={ports}
        onChange={(v) => {
          setPorts(v)
          setPortErrors({ tcp: null, udp: null })
        }}
        errors={{
          tcp:
            portErrors.tcp ?? fieldErrors.ports ?? fieldErrors.protocol_ports,
          udp: portErrors.udp,
        }}
      />
      <IpPicker
        label="IP address"
        hint="optional"
        value={ipId}
        onChange={setIpId}
        noneLabel="No IP"
        placeholder="No IP - uses device/VM primary"
        error={fieldErrors.ip_address_id}
      />
      <FormCheckbox
        label="Monitor this service"
        checked={monitored}
        onChange={setMonitored}
        hint="Watch each port with a TCP/UDP check against the target IP"
      />
      <FormTextarea
        label="Description"
        value={description}
        onChange={setDescription}
        error={fieldErrors.description}
      />
      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create service"}
      />
    </form>
  )
}

function ServiceDeleteDialog({
  service,
  onOpenChange,
  onDeleted,
}: {
  service: Service | null
  onOpenChange: (open: boolean) => void
  onDeleted: () => void
}) {
  const m = useMutation({
    mutationFn: () =>
      api<void>(`/api/services/${service!.id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success(`Deleted ${service!.name}`)
      onOpenChange(false)
      onDeleted()
    },
    onError: (err) => apiErrorToast(err),
  })
  return (
    <AlertDialog open={!!service} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete {service?.name}?</AlertDialogTitle>
          <AlertDialogDescription>
            This action can&apos;t be undone.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={m.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            disabled={m.isPending}
            onClick={(e) => {
              e.preventDefault()
              m.mutate()
            }}
          >
            {m.isPending ? "Deleting…" : "Delete"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
