import { useMemo, useState } from "react"
import { Link } from "@tanstack/react-router"

import { IpListCell } from "@/components/cells/ip-list"
import { CircuitEndCell } from "@/components/cells/circuit-end-cell"
import { Loading } from "@/components/loading"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { GitCompareArrows, Pencil, Plus, Trash2 } from "lucide-react"
import { type ColumnDef } from "@tanstack/react-table"
import { toast } from "sonner"

import {
  type VRFOption,
  api,
  type VLANOption,
  type VMInterface,
  type VMInterfaceModel,
  type VMInterfaceWritePayload,
} from "@/lib/api"
import { allSites } from "@/lib/use-working-site"
import { apiAll } from "@/lib/api-all"
import { Badge } from "@/components/ui/badge"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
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
  Field,
  FormCheckbox,
  FormCombobox,
  FormFooter,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { DataTable, SortHeader, selectionColumn } from "@/components/data-table"
import { ComponentBulkBar } from "@/components/component-bulk-bar"
import { QueryError } from "@/components/query-error"
import {
  AssignIpDialog,
  type AssignIpTarget,
} from "@/components/assign-ip-dialog"
import { VlanBadge } from "@/components/cells/vlan-badge"
import { useMe } from "@/lib/use-me"
import { apiErrorToast } from "@/lib/api-toast"
import { useOpened } from "@/lib/edit-conflict"
import { useSaveObject } from "@/lib/save-object"

/** Field keys as an iface_change payload spells them. */
const IFACE_DRIFT_LABELS: Record<string, string> = {
  mac_address: "MAC",
  mtu: "MTU",
  vlan_vid: "VLAN",
  index: "Index",
  model: "Model",
  bridge: "Bridge",
}

/** VMInterface.model choices, as the API spells them. */
export const VM_NIC_MODELS: { value: VMInterfaceModel; label: string }[] = [
  { value: "virtio", label: "VirtIO" },
  { value: "e1000", label: "E1000" },
  { value: "e1000e", label: "E1000E" },
  { value: "vmxnet3", label: "VMXNET3" },
  { value: "rtl8139", label: "RTL8139" },
]
const MODEL_LABEL = Object.fromEntries(
  VM_NIC_MODELS.map((m) => [m.value, m.label])
) as Record<string, string>

export function VMInterfacesPane({
  vmId,
  vmName,
}: {
  vmId: string
  vmName?: string
}) {
  const { canDo } = useMe()
  const canAdd = canDo("vminterface", "add")
  const canEdit = canDo("vminterface", "change")
  const canDelete = canDo("vminterface", "delete")
  const canAddIp = canDo("ipaddress", "add")
  const [assignTarget, setAssignTarget] = useState<AssignIpTarget | null>(null)
  const qc = useQueryClient()
  const [editing, setEditing] = useState<VMInterface | null>(null)
  const [adding, setAdding] = useState(false)
  const [deleting, setDeleting] = useState<VMInterface | null>(null)
  const [selected, setSelected] = useState<VMInterface[]>([])

  const q = useQuery({
    queryKey: ["vm-interfaces", vmId],
    queryFn: () => apiAll<VMInterface>(`/api/vm-interfaces/?vm=${vmId}`),
  })
  // Children render under their parent (wg0 under eth0), indented - the
  // list reads as the VM's real interface tree. Orphans (parent filtered or
  // deleted) fall back to the top level.
  const rows = useMemo(() => {
    const all = q.data?.results ?? []
    const byParent = new Map<string, VMInterface[]>()
    const ids = new Set(all.map((r) => r.id))
    const roots: VMInterface[] = []
    for (const r of all) {
      if (r.parent && ids.has(r.parent.id)) {
        const list = byParent.get(r.parent.id) ?? []
        list.push(r)
        byParent.set(r.parent.id, list)
      } else {
        roots.push(r)
      }
    }
    const out: VMInterface[] = []
    const walk = (r: VMInterface) => {
      out.push(r)
      for (const c of byParent.get(r.id) ?? []) walk(c)
    }
    roots.forEach(walk)
    return out
  }, [q.data])
  // The Circuit column shows only on a VM that terminates one (#432).
  const hasCircuit = rows.some((r) => r.circuit_termination)
  // Index, Model and Bridge show once any NIC states one.
  const hasBuild = rows.some((r) => r.index != null || !!r.model || !!r.bridge)

  // Interfaces the hypervisor doesn't report. Raised as drift rather than
  // deleted - a NIC you added is yours, and might be one you're about to
  // create on the hypervisor.
  const drift = useQuery({
    queryKey: ["vm-drift", vmId],
    queryFn: () =>
      apiAll<{ kind: string; detail: { names?: string[] } }>(
        `/api/virt-changes/?vm=${vmId}`
      ),
    retry: false,
  })
  // Sorted + joined so it is a stable value the columns memo can depend on:
  // a fresh Set every render would rebuild the table on every render.
  const driftNames = (drift.data?.results ?? [])
    .filter((c) => c.kind === "iface_extra")
    .flatMap((c) => c.detail?.names ?? [])
    .sort()
    .join("\u0000")
  const notOnHypervisor = useMemo(
    () => new Set(driftNames ? driftNames.split("\u0000") : []),
    [driftNames]
  )
  // Fields that disagree, per interface (issue #38). Serialised for the same
  // reason as above - a fresh object each render rebuilds the table.
  const fieldDriftJson = JSON.stringify(
    Object.assign(
      {},
      ...(drift.data?.results ?? [])
        .filter((c) => c.kind === "iface_change")
        .map((c) => (c.detail as { interfaces?: object }).interfaces ?? {})
    )
  )
  const fieldDrift = useMemo(
    () =>
      JSON.parse(fieldDriftJson) as Record<
        string,
        Record<string, { danbyte: unknown; hypervisor: unknown }>
      >,
    [fieldDriftJson]
  )

  const invalidate = () =>
    qc.invalidateQueries({ queryKey: ["vm-interfaces", vmId] })

  const columns = useMemo<ColumnDef<VMInterface>[]>(
    () => [
      selectionColumn<VMInterface>(),
      {
        id: "name",
        accessorKey: "name",
        header: ({ column }) => (
          <SortHeader column={column} label="Interface" />
        ),
        cell: ({ row }) => (
          <span className="inline-flex items-center gap-2">
            {row.original.parent && (
              <span className="pl-3 text-muted-foreground">└</span>
            )}
            <span className="font-mono font-medium">{row.original.name}</span>
            {fieldDrift[row.original.name] && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <Badge variant="warning" className="gap-1 text-[10px]">
                    <GitCompareArrows className="h-3 w-3" />
                    drift
                  </Badge>
                </TooltipTrigger>
                <TooltipContent variant="panel" className="max-w-72">
                  <p className="mb-1">
                    The hypervisor reports different values for this interface:
                  </p>
                  <ul className="space-y-0.5">
                    {Object.entries(fieldDrift[row.original.name]).map(
                      ([field, v]) => (
                        <li key={field} className="font-mono text-[11px]">
                          {IFACE_DRIFT_LABELS[field] ?? field}:{" "}
                          {String(v.danbyte ?? "-")} &rarr;{" "}
                          {String(v.hypervisor ?? "-")}
                        </li>
                      )
                    )}
                  </ul>
                  <p className="mt-1">
                    Review it on the source&rsquo;s changes list to take the
                    hypervisor&rsquo;s values, or edit here to keep yours.
                  </p>
                </TooltipContent>
              </Tooltip>
            )}
            {notOnHypervisor.has(row.original.name) && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <Badge variant="warning" className="gap-1 text-[10px]">
                    <GitCompareArrows className="h-3 w-3" />
                    drift
                  </Badge>
                </TooltipTrigger>
                <TooltipContent variant="panel" className="max-w-72">
                  This interface isn&rsquo;t on the hypervisor. Nothing was
                  changed or deleted. Either delete it here, or create it on the
                  hypervisor - the flag clears on the next sync.
                </TooltipContent>
              </Tooltip>
            )}
          </span>
        ),
      },
      {
        id: "kind",
        header: "Type",
        cell: ({ row }) =>
          row.original.kind ? (
            <Badge variant="outline" className="capitalize">
              {row.original.kind}
            </Badge>
          ) : (
            <span className="text-xs text-muted-foreground">Virtual</span>
          ),
      },
      ...(hasBuild
        ? ([
            {
              id: "index",
              header: "Index",
              cell: ({ row }) =>
                row.original.index != null ? (
                  <span className="num text-xs">{row.original.index}</span>
                ) : (
                  <span className="text-muted-foreground">-</span>
                ),
            },
            {
              id: "model",
              header: "Model",
              cell: ({ row }) =>
                row.original.model ? (
                  <span className="text-xs">
                    {MODEL_LABEL[row.original.model] ?? row.original.model}
                  </span>
                ) : (
                  <span className="text-muted-foreground">-</span>
                ),
            },
            {
              id: "bridge",
              header: "Bridge",
              cell: ({ row }) =>
                row.original.bridge ? (
                  <span className="font-mono text-xs">
                    {row.original.bridge}
                  </span>
                ) : (
                  <span className="text-muted-foreground">-</span>
                ),
            },
          ] satisfies ColumnDef<VMInterface>[])
        : []),
      {
        id: "enabled",
        header: "Enabled",
        cell: ({ row }) =>
          row.original.enabled ? (
            <Badge variant="success">Enabled</Badge>
          ) : (
            <Badge variant="secondary">Disabled</Badge>
          ),
      },
      {
        id: "mac",
        header: "MAC",
        cell: ({ row }) =>
          row.original.mac_address ? (
            <Link
              to="/macs/$mac"
              params={{ mac: row.original.mac_address }}
              className="link font-mono text-xs"
            >
              {row.original.mac_address}
            </Link>
          ) : (
            <span className="text-muted-foreground">-</span>
          ),
      },
      {
        id: "mtu",
        header: "MTU",
        cell: ({ row }) =>
          row.original.mtu != null ? (
            <span className="num text-xs">{row.original.mtu}</span>
          ) : (
            <span className="text-muted-foreground">-</span>
          ),
      },
      {
        id: "speed",
        header: "Speed",
        cell: ({ row }) =>
          row.original.speed ? (
            <span className="text-xs">{row.original.speed}</span>
          ) : (
            <span className="text-muted-foreground">-</span>
          ),
      },
      {
        id: "vlan",
        header: "VLAN",
        cell: ({ row }) =>
          row.original.vlan ? (
            <VlanBadge vlan={row.original.vlan} />
          ) : (
            <span className="text-muted-foreground">-</span>
          ),
      },
      {
        id: "vrf",
        header: "VRF",
        cell: ({ row }) =>
          row.original.vrf ? (
            <Link
              to="/vrfs/$id"
              params={{ id: row.original.vrf.id }}
              className="link text-xs"
            >
              {row.original.vrf.name}
            </Link>
          ) : (
            <span className="text-xs text-muted-foreground">Global</span>
          ),
      },
      {
        id: "ips",
        header: "IPs",
        cell: ({ row }) => <IpListCell ips={row.original.ip_addresses} />,
      },
      ...(hasCircuit
        ? [
            {
              id: "circuit",
              header: "Circuit",
              cell: ({ row }) => (
                <CircuitEndCell end={row.original.circuit_termination} />
              ),
            } satisfies ColumnDef<VMInterface>,
          ]
        : []),
      {
        id: "actions",
        header: "",
        cell: ({ row }) => (
          <div className="flex items-center justify-end gap-0.5">
            {/* Labelled, like the device interface pane - an icon-only button
                here was missed entirely (#36). */}
            {canAddIp && (
              <Button size="sm" variant="ghost" asChild className="h-7">
                <Link
                  to="/ips/new"
                  search={{ vm: vmId, vm_interface: row.original.id }}
                >
                  + Add IP
                </Link>
              </Button>
            )}
            {canAddIp && (
              <Button
                size="sm"
                variant="ghost"
                className="h-7"
                onClick={() =>
                  setAssignTarget({
                    vmId,
                    vmName,
                    vmInterfaceId: row.original.id,
                    interfaceName: row.original.name,
                  })
                }
              >
                Assign IP
              </Button>
            )}
            {canEdit && (
              <Button
                variant="ghost"
                size="icon"
                className="h-7 w-7 text-muted-foreground hover:text-foreground"
                title="Edit"
                onClick={() => setEditing(row.original)}
              >
                <Pencil className="h-3.5 w-3.5" />
                <span className="sr-only">Edit</span>
              </Button>
            )}
            {canDelete && (
              <Button
                variant="ghost"
                size="icon"
                className="h-7 w-7 text-muted-foreground hover:text-destructive"
                title="Delete"
                onClick={() => setDeleting(row.original)}
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span className="sr-only">Delete</span>
              </Button>
            )}
          </div>
        ),
      },
    ],
    // notOnHypervisor matters: without it the columns are built once with an
    // empty drift set and the badge never appears on a direct page load.
    [
      canEdit,
      canDelete,
      canAddIp,
      vmId,
      vmName,
      notOnHypervisor,
      fieldDrift,
      hasCircuit,
      hasBuild,
    ]
  )

  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />

  return (
    <div className="space-y-3">
      {(canAdd || canAddIp) && (
        <div className="flex justify-end gap-2">
          {canAddIp && rows.length > 0 && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => setAssignTarget({ vmId, vmName })}
            >
              Assign IP
            </Button>
          )}
          {canAdd && (
            <Button size="sm" onClick={() => setAdding(true)}>
              <Plus className="h-3.5 w-3.5" /> Add interface
            </Button>
          )}
        </div>
      )}

      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">No interfaces yet.</p>
      ) : (
        <DataTable
          data={rows}
          columns={columns}
          embedded
          searchable
          searchPlaceholder="Search interfaces…"
          onSelectedRowsChange={setSelected}
        />
      )}
      <ComponentBulkBar
        endpoint="/api/vm-interfaces/"
        kindLabel="VM interface"
        selected={selected}
        onCleared={() => setSelected([])}
        invalidate={[["vm-interfaces", vmId]]}
        fields={[
          { key: "enabled", label: "Enabled", kind: "bool" },
          {
            key: "mode",
            label: "802.1Q mode",
            kind: "choice",
            choices: "interface_modes",
          },
          { key: "vlan_id", label: "Untagged VLAN", kind: "vlan" },
          { key: "vrf_id", label: "VRF", kind: "vrf" },
          { key: "mtu", label: "MTU", kind: "int" },
          { key: "description", label: "Description", kind: "text" },
        ]}
        tags
      />

      <AssignIpDialog
        target={assignTarget}
        onOpenChange={(o) => !o && setAssignTarget(null)}
      />

      <VMInterfaceFormDialog
        vmId={vmId}
        iface={editing}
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

      <VMInterfaceDeleteDialog
        iface={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={invalidate}
      />
    </div>
  )
}

function VMInterfaceFormDialog({
  vmId,
  iface,
  open,
  onOpenChange,
  onSaved,
}: {
  vmId: string
  iface: VMInterface | null
  open: boolean
  onOpenChange: (open: boolean) => void
  onSaved: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="xl" className="max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>
            {iface ? `Edit ${iface.name}` : "Add interface"}
          </DialogTitle>
        </DialogHeader>
        {open && (
          <VMInterfaceForm
            vmId={vmId}
            iface={iface}
            onSaved={onSaved}
            onCancel={() => onOpenChange(false)}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

function VMInterfaceForm({
  vmId,
  iface,
  onSaved,
  onCancel,
}: {
  vmId: string
  iface: VMInterface | null
  onSaved: () => void
  onCancel: () => void
}) {
  const isEdit = !!iface
  const { fieldErrors, handleApiError } = useFieldErrors()
  const opened = useOpened(iface, "/api/vm-interfaces/")
  const saveObject = useSaveObject()

  const [name, setName] = useState(iface?.name ?? "")
  const [kind, setKind] = useState(iface?.kind ?? "")
  const [parentId, setParentId] = useState<string | null>(
    iface?.parent?.id ?? null
  )
  const [enabled, setEnabled] = useState(iface?.enabled ?? true)
  const [ignoreIps, setIgnoreIps] = useState(iface?.sync_ignore_ips ?? false)
  const [mac, setMac] = useState(iface?.mac_address ?? "")
  const [snmpName, setSnmpName] = useState(iface?.snmp_name ?? "")
  const [mtu, setMtu] = useState(iface?.mtu != null ? String(iface.mtu) : "")
  const [speed, setSpeed] = useState(iface?.speed ?? "")
  const [description, setDescription] = useState(iface?.description ?? "")
  const [mode, setMode] = useState<string>(iface?.mode ?? "")
  const [vlanId, setVlanId] = useState<string | null>(iface?.vlan?.id ?? null)
  const [taggedVlanIds, setTaggedVlanIds] = useState<string[]>(
    iface?.tagged_vlans.map((v) => v.id) ?? []
  )
  const [vrfId, setVrfId] = useState<string | null>(iface?.vrf?.id ?? null)
  const [index, setIndex] = useState(
    iface?.index != null ? String(iface.index) : ""
  )
  const [model, setModel] = useState<VMInterfaceModel>(iface?.model ?? "")
  const [bridge, setBridge] = useState(iface?.bridge ?? "")

  const siblings = useQuery({
    queryKey: ["vm-interfaces", vmId],
    queryFn: () => apiAll<VMInterface>(`/api/vm-interfaces/?vm=${vmId}`),
    staleTime: 30_000,
  })
  const vlans = useQuery({
    queryKey: ["vlans-picker"],
    queryFn: () => apiAll<VLANOption>(allSites("/api/vlans/")),
    staleTime: 10 * 60_000,
  })
  const vrfs = useQuery({
    queryKey: ["vrfs-picker"],
    queryFn: () => apiAll<VRFOption>("/api/vrfs/?picker=1"),
    staleTime: 10 * 60_000,
  })

  const mutation = useMutation({
    mutationFn: () => {
      const payload: VMInterfaceWritePayload = {
        vm_id: vmId,
        name: name.trim(),
        kind,
        parent_id: parentId,
        enabled,
        sync_ignore_ips: ignoreIps,
        snmp_name: snmpName.trim(),
        // A tunnel/loopback has no meaningful MAC or link speed (#140).
        mac_address: kind === "tunnel" || kind === "loopback" ? "" : mac.trim(),
        mtu: mtu.trim() === "" ? null : Number(mtu),
        speed: kind === "tunnel" || kind === "loopback" ? "" : speed.trim(),
        mode,
        vlan_id: vlanId,
        tagged_vlan_ids: mode === "tagged" ? taggedVlanIds : [],
        vrf_id: vrfId,
        index: index.trim() === "" ? null : Number(index),
        model,
        bridge: bridge.trim(),
        description: description.trim(),
      }
      return saveObject<VMInterface>({
        objectType: "api.vminterface",
        endpoint: "/api/vm-interfaces/",
        id: isEdit ? iface!.id : undefined,
        base: opened,
        payload,
      })
    },
    onSuccess: (saved) => {
      toast.success(isEdit ? `Updated ${saved.name}` : `Created ${saved.name}`)
      onSaved()
    },
    onError: (err) => {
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
      <FormText
        label="Name"
        required
        autoFocus={!isEdit}
        value={name}
        onChange={setName}
        mono
        placeholder="eth0"
        error={fieldErrors.name}
      />
      <div className="grid grid-cols-2 gap-3">
        <FormCombobox
          label="Parent interface"
          value={parentId}
          onChange={setParentId}
          noneLabel="None"
          options={(siblings.data?.results ?? [])
            .filter((row) => row.id !== iface?.id)
            .map((row) => ({ value: row.id, label: row.name }))}
          error={fieldErrors.parent_id}
          searchPlaceholder="Search interfaces…"
          emptyText="No interfaces."
        />
        <FormSelect
          label="Type"
          value={kind || null}
          onChange={(v) =>
            setKind((v ?? "") as "" | "bridge" | "loopback" | "tunnel")
          }
          noneLabel="Virtual"
          options={[
            { value: "bridge", label: "Bridge" },
            { value: "loopback", label: "Loopback" },
            { value: "tunnel", label: "Tunnel" },
          ]}
          error={fieldErrors.kind}
        />
        <FormText
          label="MTU"
          type="number"
          value={mtu}
          onChange={setMtu}
          placeholder="1500"
          error={fieldErrors.mtu}
        />
        {kind !== "tunnel" && kind !== "loopback" && (
          <>
            <FormText
              label="MAC address"
              value={mac}
              onChange={setMac}
              mono
              placeholder="00:1b:44:11:3a:b7"
              error={fieldErrors.mac_address}
            />
            <FormText
              label="Speed"
              value={speed}
              onChange={setSpeed}
              placeholder="10G, 1G, 25G…"
              error={fieldErrors.speed}
            />
            <FormText
              label="SNMP name"
              value={snmpName}
              onChange={setSnmpName}
              mono
              placeholder="ether1"
              info="What the guest calls this NIC over SNMP when it differs from the hypervisor's name, so the SNMP card can read them against each other."
              error={fieldErrors.snmp_name}
            />
          </>
        )}
      </div>
      {/* ── Build: how the hypervisor attaches it ── */}
      <div className="grid grid-cols-3 gap-3">
        <FormText
          label="Index"
          type="number"
          min={0}
          value={index}
          onChange={setIndex}
          placeholder="0"
          error={fieldErrors.index}
        />
        <FormSelect
          label="Model"
          value={model || null}
          onChange={(v) => setModel((v ?? "") as VMInterfaceModel)}
          noneLabel="-"
          options={VM_NIC_MODELS}
          error={fieldErrors.model}
        />
        <FormText
          label="Bridge"
          value={bridge}
          onChange={setBridge}
          mono
          placeholder="vmbr0"
          error={fieldErrors.bridge}
        />
      </div>
      {/* ── L2 switching ── */}
      <div className="grid grid-cols-2 gap-3">
        <FormSelect
          label="802.1Q mode"
          value={mode || null}
          onChange={(v) => setMode(v ?? "")}
          noneLabel="-"
          options={[
            { value: "access", label: "Access" },
            { value: "tagged", label: "Tagged (trunk)" },
            { value: "tagged-all", label: "Tagged (all VLANs)" },
          ]}
          error={fieldErrors.mode}
        />
        <FormCombobox
          label={mode === "tagged" ? "Untagged / native VLAN" : "Untagged VLAN"}
          value={vlanId}
          onChange={setVlanId}
          noneLabel="No VLAN"
          options={(vlans.data?.results ?? []).map((v) => ({
            value: v.id,
            label: `${v.vlan_id} · ${v.name}`,
          }))}
          error={fieldErrors.vlan_id}
          searchPlaceholder="Search VLANs…"
          emptyText="No VLANs."
        />
      </div>
      {mode === "tagged" && (
        <Field label="Tagged VLANs (trunk)" error={fieldErrors.tagged_vlan_ids}>
          <div className="max-h-40 space-y-1 overflow-auto rounded-md border border-border p-2">
            {(vlans.data?.results ?? []).length === 0 ? (
              <p className="text-xs text-muted-foreground">No VLANs yet.</p>
            ) : (
              (vlans.data?.results ?? []).map((v) => (
                <label
                  key={v.id}
                  className="flex items-center gap-2 text-[13px]"
                >
                  <Checkbox
                    checked={taggedVlanIds.includes(v.id)}
                    onCheckedChange={(c) =>
                      setTaggedVlanIds((cur) =>
                        c ? [...cur, v.id] : cur.filter((id) => id !== v.id)
                      )
                    }
                  />
                  <span className="font-mono">
                    {v.vlan_id} · {v.name}
                  </span>
                </label>
              ))
            )}
          </div>
        </Field>
      )}

      {/* ── L3 routing ── */}
      <FormCombobox
        label="VRF"
        value={vrfId}
        onChange={setVrfId}
        noneLabel="Global (no VRF)"
        placeholder="Global (no VRF)"
        searchPlaceholder="Search VRFs…"
        emptyText="No VRFs."
        options={(vrfs.data?.results ?? []).map((v) => ({
          value: v.id,
          label: v.name,
          color: v.color,
        }))}
        error={fieldErrors.vrf_id}
      />
      <FormTextarea
        label="Description"
        value={description}
        onChange={setDescription}
        error={fieldErrors.description}
      />
      <FormCheckbox label="Enabled" checked={enabled} onChange={setEnabled} />
      <FormCheckbox
        label="Ignore IPs from sync"
        hint="the hypervisor's guest-reported addresses on this NIC are noise (e.g. a Docker bridge)"
        checked={ignoreIps}
        onChange={setIgnoreIps}
      />
      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create interface"}
      />
    </form>
  )
}

function VMInterfaceDeleteDialog({
  iface,
  onOpenChange,
  onDeleted,
}: {
  iface: VMInterface | null
  onOpenChange: (open: boolean) => void
  onDeleted: () => void
}) {
  const m = useMutation({
    mutationFn: () =>
      api<void>(`/api/vm-interfaces/${iface!.id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success(`Deleted ${iface!.name}`)
      onOpenChange(false)
      onDeleted()
    },
    onError: (err) => apiErrorToast(err),
  })
  return (
    <AlertDialog open={!!iface} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete {iface?.name}?</AlertDialogTitle>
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
