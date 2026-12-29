import { useCallback, useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { type ColumnDef } from "@tanstack/react-table"
import { toast } from "sonner"

import {
  api,
  type Paginated,
  type VirtChange,
  type VirtualizationSource,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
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
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { FormCombobox, FormSelect } from "@/components/forms"
import { DevicePicker } from "@/components/device-picker"
import { InfoTip } from "@/components/ui/info-tip"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"

const KIND_VARIANT: Record<
  VirtChange["kind"],
  "default" | "secondary" | "destructive" | "warning"
> = {
  new_guest: "default",
  spec_change: "secondary",
  removed_guest: "destructive",
  iface_extra: "secondary",
  iface_change: "secondary",
  new_device: "default",
  match_device: "warning",
  new_prefix: "default",
  match_prefix: "warning",
  gone: "secondary",
}

/** What accepting each kind DOES, in Danbyte - "Accept" alone hides whether
 * a row is written, created or deleted. Nothing here ever touches the
 * hypervisor: the integration only reads from it. */
const ACCEPT_LABEL: Record<VirtChange["kind"], string> = {
  new_guest: "Add VM",
  spec_change: "Take specs",
  removed_guest: "Delete VM",
  iface_extra: "Delete interface",
  iface_change: "Take values",
  new_device: "Add device",
  match_device: "Choose…",
  new_prefix: "Add network",
  match_prefix: "Choose…",
  gone: "Mark offline",
}

/** What accepting this very change does. */
function acceptLabel(c: VirtChange): string {
  if (!c.network) return ACCEPT_LABEL[c.kind]
  if (c.kind === "gone") return "Mark deprecated"
  return c.kind === "new_prefix" ? addLabel(c) : ACCEPT_LABEL[c.kind]
}

/** Adding a virtual network, or more to one that is in Danbyte already. */
function addLabel(c: VirtChange): string {
  const one = (c.detail as NetworkDetail).prefixes?.length === 1
  if (c.guest_key === "public") return one ? "Add address" : "Add addresses"
  if (c.network_known) return one ? "Add prefix" : "Add prefixes"
  return "Add network"
}

/** What a change about an Azure virtual network says. */
interface NetworkDetail {
  prefixes?: { cidr: string }[]
  vrf?: { id: string | null; name: string; new: boolean }
  reason?: string
  /** It may be the network that is recorded there. */
  same?: boolean
}
const DESTRUCTIVE: VirtChange["kind"][] = ["removed_guest", "iface_extra"]
/** Kinds that overwrite fields: on an intended VM they overwrite intent. */
const OVERWRITES: VirtChange["kind"][] = ["spec_change", "iface_change"]

// Interface fields as they appear in an iface_change payload.
const IFACE_LABELS: Record<string, string> = {
  mac_address: "MAC",
  mtu: "MTU",
  vlan_vid: "VLAN",
  index: "Index",
  model: "Model",
  bridge: "Bridge",
}

// Spec fields as they appear in change payloads, with display labels and
// value formatting (RAM in GB when it divides cleanly, disk in GB).
const SPEC_FIELDS: {
  key: string
  label: string
  fmt: (v: unknown) => string
}[] = [
  { key: "name", label: "Name", fmt: (v) => String(v) },
  { key: "vcpus", label: "vCPU", fmt: (v) => String(v) },
  {
    key: "memory_mb",
    label: "RAM",
    fmt: (v) => {
      const mb = Number(v)
      return mb >= 1024 && mb % 1024 === 0 ? `${mb / 1024} GB` : `${mb} MB`
    },
  },
  { key: "disk_gb", label: "Disk", fmt: (v) => `${v} GB` },
  { key: "vmid", label: "VMID", fmt: (v) => String(v) },
]

/** One labeled spec value, e.g. "RAM · 32 GB" or "RAM · 2 GB → 32 GB". */
function SpecChip({ label, value }: { label: string; value: string }) {
  return (
    <span className="inline-flex items-center gap-1 rounded border border-border px-1.5 py-0.5 text-[11px] whitespace-nowrap">
      <span className="text-muted-foreground">{label}</span>
      <span className="font-mono">{value}</span>
    </span>
  )
}

/** The addresses and new networks a provider's server comes with. */
function Addresses({ detail }: { detail: Record<string, unknown> }) {
  const ips = (detail.ips as string[] | undefined) ?? []
  if (!ips.length) return null
  return (
    <span className="font-mono text-[11px] text-muted-foreground">
      {ips.join(", ")}
    </span>
  )
}

function Cidrs({ detail }: { detail: NetworkDetail }) {
  const all = detail.prefixes ?? []
  const more = all.length - 6
  return (
    <span className="font-mono text-[11px]">
      {all
        .slice(0, 6)
        .map((p) => p.cidr)
        .join(", ")}
      {more > 0 && ` and ${more} more`}
    </span>
  )
}

/** Structured "What changes" cell: the affected spec columns as chips. */
function ChangeDetail({ c }: { c: VirtChange }) {
  if (c.kind === "removed_guest") {
    return (
      <span className="text-xs text-muted-foreground">
        Removes the synced VM
      </span>
    )
  }
  if (c.kind === "gone" && c.network) {
    return (
      <span className="text-xs text-muted-foreground">
        <Cidrs detail={c.detail} />. Keeps them and sets the status of those the
        sync made to deprecated
      </span>
    )
  }
  if (c.kind === "gone") {
    return (
      <span className="text-xs text-muted-foreground">
        Keeps the record and sets its status to offline
      </span>
    )
  }
  if (c.kind === "match_device") {
    return (
      <span className="text-xs">
        {(c.detail as { reason?: string }).reason}
        {c.candidates.length > 0 &&
          `: ${c.candidates.map((d) => d.name).join(", ")}`}
      </span>
    )
  }
  if (c.network) {
    const d = c.detail as NetworkDetail
    return (
      <span className="flex flex-wrap items-center gap-2">
        <Cidrs detail={d} />
        {d.vrf && c.kind === "new_prefix" && (
          <SpecChip label={d.vrf.new ? "New VRF" : "VRF"} value={d.vrf.name} />
        )}
        {d.reason && (
          <span className="text-xs text-muted-foreground">{d.reason}</span>
        )}
      </span>
    )
  }
  if (c.kind === "new_prefix") {
    const nets = (c.detail as { prefixes?: { cidr: string }[] }).prefixes ?? []
    return (
      <span className="font-mono text-[11px]">
        {nets.map((n) => n.cidr).join(", ")}
      </span>
    )
  }
  if (c.kind === "new_guest" || c.kind === "new_device") {
    const d = c.detail as Record<string, unknown>
    // A provider's server is named in the first column already.
    const chips = SPEC_FIELDS.filter(
      (f) => d[f.key] != null && !(f.key === "name" && (d.ips || d.region))
    ).map((f) => (
      <SpecChip key={f.key} label={f.label} value={f.fmt(d[f.key])} />
    ))
    return (
      <span className="flex flex-wrap items-center gap-1">
        {chips}
        {!chips.length && c.kind === "new_guest" && (
          <span className="text-xs">Create VM</span>
        )}
        <Addresses detail={d} />
      </span>
    )
  }
  if (c.kind === "iface_extra") {
    // {names: [...]}. Without this the generic branch below rendered it as
    // "names · undefined → undefined".
    const names = (c.detail as { names?: string[] }).names ?? []
    return (
      <span className="flex flex-wrap items-center gap-1">
        {names.map((n) => (
          <SpecChip key={n} label="Not on hypervisor" value={n} />
        ))}
      </span>
    )
  }
  if (c.kind === "iface_change") {
    // {interfaces: {name: {field: {danbyte, hypervisor}}}}
    const ifaces =
      (
        c.detail as {
          interfaces?: Record<
            string,
            Record<string, { danbyte: unknown; hypervisor: unknown }>
          >
        }
      ).interfaces ?? {}
    return (
      <span className="flex flex-wrap items-center gap-1">
        {Object.entries(ifaces).flatMap(([name, fields]) =>
          Object.entries(fields).map(([key, v]) => (
            <SpecChip
              key={`${name}.${key}`}
              label={`${name} ${IFACE_LABELS[key] ?? key}`}
              value={`${v.danbyte ?? "-"} → ${v.hypervisor ?? "-"}`}
            />
          ))
        )}
      </span>
    )
  }
  // spec_change: {field: {danbyte, hypervisor}} - old → new per column.
  const diffs = c.detail as Record<
    string,
    { danbyte: unknown; hypervisor: unknown }
  >
  return (
    <span className="flex flex-wrap items-center gap-1">
      {Object.entries(diffs).map(([key, v]) => {
        const f = SPEC_FIELDS.find((s) => s.key === key)
        const fmt = f?.fmt ?? ((x: unknown) => String(x))
        return (
          <SpecChip
            key={key}
            label={f?.label ?? key}
            value={`${fmt(v.danbyte)} → ${fmt(v.hypervisor)}`}
          />
        )
      })}
    </span>
  )
}

/** The review inbox for one virtualization source. Rendered inline on the
 * source's own page and inside {@link VirtChangesDialog} from the list. */
export function VirtChangesPanel({ source }: { source: VirtualizationSource }) {
  const [confirm, setConfirm] = useState<VirtChange | null>(null)
  const [linking, setLinking] = useState<VirtChange | null>(null)
  const azure = source.kind === "azure"
  const datalix = source.kind === "datalix"
  const going = (azure || datalix) && !!source.syncing
  const [placing, setPlacing] = useState<VirtChange | null>(null)
  const qc = useQueryClient()
  // Intended VMs of this source: taking the hypervisor's values on one
  // overwrites what Danbyte holds as intent, so it asks first.
  const intendedQ = useQuery({
    queryKey: ["virtual-machines", "intended", source.id],
    queryFn: () =>
      apiAll<{ id: string }>(
        `/api/virtual-machines/?picker=1&intended=true&virt_source=${source.id}`
      ),
    staleTime: 60_000,
  })
  const intendedIds = useMemo(
    () => new Set((intendedQ.data?.results ?? []).map((v) => v.id)),
    [intendedQ.data]
  )
  const needsConfirm = useCallback(
    (c: VirtChange) =>
      DESTRUCTIVE.includes(c.kind) ||
      (OVERWRITES.includes(c.kind) && !!c.vm && intendedIds.has(c.vm)),
    [intendedIds]
  )
  const query = useQuery({
    queryKey: ["virt-changes", source.id],
    queryFn: () =>
      api<Paginated<VirtChange>>(
        `/api/virt-changes/?source=${source.id}&page_size=500`
      ),
  })
  const rows = query.data?.results ?? []

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["virt-changes"] })
    qc.invalidateQueries({ queryKey: ["virtualization-sources"] })
    for (const key of [
      "virtualization-source",
      "source-vms",
      "source-vms-list",
      "source-hosts",
      "source-hosts-list",
      "azure-networks",
      "azure-subscriptions",
    ])
      qc.invalidateQueries({ queryKey: [key, source.id] })
  }

  const resolve = useMutation({
    mutationFn: ({
      c,
      action,
      device,
      vrf,
    }: {
      c: VirtChange
      action: "accept" | "ignore"
      /** The device a dedicated server is; null adds a new one. */
      device?: string | null
      /** Where a virtual network goes. */
      vrf?: VrfChoice
    }) =>
      api<{ notes?: string[] }>(`/api/virt-changes/${c.id}/${action}/`, {
        method: "POST",
        body: JSON.stringify({
          ...(device === undefined ? {} : { device_id: device }),
          ...vrf,
        }),
      }),
    onSuccess: (r, { action }) => {
      if (r.notes?.length)
        toast.warning("Change applied", { description: r.notes.join("\n") })
      else
        toast.success(action === "accept" ? "Change applied" : "Change ignored")
      setLinking(null)
      setPlacing(null)
      invalidate()
    },
    onError: (e) => apiErrorToast(e),
  })

  const columns = useMemo<ColumnDef<VirtChange>[]>(
    () => [
      {
        id: "vm",
        header: azure ? "Name" : datalix ? "Server" : "VM",
        enableSorting: false,
        cell: ({ row }) => {
          // A Cloud Director guest is keyed by a 39-character urn, which is
          // not something to print beside every row - there the name is the
          // identity, and there is no node either.
          const id = row.original.vmid == null ? "" : String(row.original.vmid)
          const node = row.original.node
          return (
            <span className="font-medium">
              {row.original.vm_name || row.original.guest_key}
              {(id || node) && (
                <span className="ml-2 font-mono text-[11px] text-muted-foreground">
                  {[id, node].filter(Boolean).join(" · ")}
                </span>
              )}
            </span>
          )
        },
      },
      {
        id: "kind",
        header: "Change",
        enableSorting: false,
        cell: ({ row }) => (
          <Badge
            variant={KIND_VARIANT[row.original.kind]}
            className="text-[10px]"
          >
            {row.original.kind_display}
          </Badge>
        ),
      },
      {
        id: "detail",
        header: "What changes",
        enableSorting: false,
        cell: ({ row }) => <ChangeDetail c={row.original} />,
      },
      {
        id: "actions",
        enableHiding: false,
        cell: ({ row }) => (
          <span className="flex justify-end gap-1">
            <Button
              writes="POST /api/virt-changes/{}/{}/"
              size="sm"
              variant={
                DESTRUCTIVE.includes(row.original.kind)
                  ? "destructive"
                  : "default"
              }
              className="h-7 px-2 text-xs"
              disabled={resolve.isPending}
              onClick={() => {
                // Deleting inventory a person entered, or overwriting an
                // intended VM, deserves a beat.
                if (row.original.kind === "match_prefix") {
                  setPlacing(row.original)
                  return
                }
                if (row.original.kind === "match_device") {
                  setLinking(row.original)
                  return
                }
                if (needsConfirm(row.original)) {
                  setConfirm(row.original)
                  return
                }
                resolve.mutate({ c: row.original, action: "accept" })
              }}
            >
              {acceptLabel(row.original)}
            </Button>
            {row.original.kind === "new_device" && (
              <Button
                size="sm"
                variant="outline"
                className="h-7 px-2 text-xs"
                disabled={resolve.isPending}
                onClick={() => setLinking(row.original)}
              >
                Link…
              </Button>
            )}
            {row.original.kind === "new_prefix" &&
              row.original.network &&
              row.original.guest_key !== "public" && (
                <Button
                  size="sm"
                  variant="outline"
                  className="h-7 px-2 text-xs"
                  disabled={resolve.isPending}
                  onClick={() => setPlacing(row.original)}
                >
                  Other VRF…
                </Button>
              )}
            <Button
              writes="POST /api/virt-changes/{}/{}/"
              size="sm"
              variant="ghost"
              className="h-7 px-2 text-xs"
              disabled={resolve.isPending}
              onClick={() =>
                resolve.mutate({ c: row.original, action: "ignore" })
              }
            >
              Ignore
            </Button>
          </span>
        ),
      },
    ],
    [resolve, needsConfirm, datalix, azure]
  )

  return (
    <>
      {query.data &&
      rows.length === 0 &&
      (going ||
        source.unplaced
          .length) ? null : query // What it says instead stands above: a sync going on, or a question.
        .data && rows.length === 0 ? (
        <EmptyState title="Nothing to review.">
          {azure
            ? "New networks and VMs appear here after the next sync."
            : datalix
              ? "New servers and changes appear here after the next sync."
              : "The inventory matches the hypervisor. New VMs, spec changes and removals will appear here after the next sync."}
        </EmptyState>
      ) : (
        <DataTable
          data={rows}
          total={query.data?.count}
          columns={columns}
          tableId="virt-changes"
          flexColumn="detail"
          searchable
          searchPlaceholder="Search changes…"
        />
      )}
      {placing && (
        <NetworkVrfDialog
          change={placing}
          pending={resolve.isPending}
          onOpenChange={(o) => !o && setPlacing(null)}
          onAccept={(vrf) =>
            resolve.mutate({ c: placing, action: "accept", vrf })
          }
        />
      )}
      {linking && (
        <LinkServerDialog
          change={linking}
          pending={resolve.isPending}
          onOpenChange={(o) => !o && setLinking(null)}
          onAccept={(device) =>
            resolve.mutate({ c: linking, action: "accept", device })
          }
        />
      )}
      <AlertDialog
        open={!!confirm}
        onOpenChange={(o) => !o && setConfirm(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {confirm && OVERWRITES.includes(confirm.kind)
                ? "Hypervisor differs from intent"
                : confirm?.kind === "removed_guest"
                  ? `Delete ${confirm?.vm_name || "this VM"} from Danbyte?`
                  : "Delete these interfaces from Danbyte?"}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {confirm && OVERWRITES.includes(confirm.kind)
                ? `${confirm.vm_name || "This VM"} is intended. Accepting replaces its intended values with the hypervisor's.`
                : confirm?.kind === "removed_guest"
                  ? "The hypervisor no longer has this VM. Its Danbyte record and everything hanging off it goes."
                  : "The hypervisor doesn't report these interfaces, so accepting removes the Danbyte rows - including anything cabled or addressed on them."}{" "}
              Nothing on the hypervisor is touched either way.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              writes="POST /api/virt-changes/{}/{}/"
              variant={
                confirm && OVERWRITES.includes(confirm.kind)
                  ? "default"
                  : "destructive"
              }
              onClick={(e) => {
                e.preventDefault()
                if (confirm) resolve.mutate({ c: confirm, action: "accept" })
                setConfirm(null)
              }}
            >
              {confirm && OVERWRITES.includes(confirm.kind)
                ? "Take hypervisor values"
                : "Delete in Danbyte"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

/** Which device a dedicated server is: one you have, or a new one. */
function LinkServerDialog({
  change,
  pending,
  onOpenChange,
  onAccept,
}: {
  change: VirtChange
  pending: boolean
  onOpenChange: (open: boolean) => void
  onAccept: (device: string | null) => void
}) {
  const [device, setDevice] = useState<string | null>(
    change.candidates.length === 1 ? change.candidates[0].id : null
  )
  const reason = (change.detail as { reason?: string }).reason
  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>Which device is {change.vm_name}?</DialogTitle>
        </DialogHeader>
        <div className="space-y-3">
          {reason && (
            <p className="text-sm text-muted-foreground">
              {reason}
              {change.candidates.length > 0 &&
                `: ${change.candidates.map((d) => d.name).join(", ")}`}
              .
            </p>
          )}
          <DevicePicker value={device} onChange={setDevice} />
        </div>
        <DialogFooter>
          <Button
            variant="outline"
            disabled={pending}
            onClick={() => onAccept(null)}
          >
            Add as a new device
          </Button>
          <Button
            disabled={pending || !device}
            onClick={() => onAccept(device)}
          >
            {pending ? "Saving…" : "Link"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

type VrfChoice = { own_vrf: true } | { vrf_id: string | null }

/** Which VRF a virtual network goes in: the one where its range is recorded
 * already, one of its own, or another. */
function NetworkVrfDialog({
  change,
  pending,
  onOpenChange,
  onAccept,
}: {
  change: VirtChange
  pending: boolean
  onOpenChange: (open: boolean) => void
  onAccept: (vrf: VrfChoice) => void
}) {
  const detail = change.detail as NetworkDetail
  const [where, setWhere] = useState<string | null>(null)
  const [vrf, setVrf] = useState<string | null>(null)
  const vrfs = useQuery({
    queryKey: ["vrfs-picker"],
    queryFn: () => apiAll<{ id: string; name: string }>("/api/vrfs/?picker=1"),
    staleTime: 5 * 60_000,
  })
  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>Which VRF is {change.vm_name} in?</DialogTitle>
        </DialogHeader>
        <div className="space-y-3">
          {detail.reason && (
            <p className="text-sm text-muted-foreground">{detail.reason}.</p>
          )}
          <FormSelect
            label="VRF"
            value={where}
            onChange={setWhere}
            placeholder="Choose…"
            options={[
              ...(detail.same
                ? [
                    {
                      value: "same",
                      label: `${detail.vrf?.name}: it is the same network`,
                    },
                  ]
                : []),
              { value: "own", label: "A new VRF: it is another network" },
              { value: "other", label: "A VRF you have" },
            ]}
          />
          {where === "other" && (
            <FormCombobox
              label="Which one"
              value={vrf}
              onChange={setVrf}
              placeholder="Global"
              noneLabel="Global"
              options={(vrfs.data?.results ?? []).map((v) => ({
                value: v.id,
                label: v.name,
              }))}
              searchPlaceholder="Search VRFs…"
              emptyText="No VRFs."
            />
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            writes="POST /api/virt-changes/{}/{}/"
            disabled={pending || !where}
            onClick={() =>
              onAccept(
                where === "own"
                  ? { own_vrf: true }
                  : {
                      vrf_id: where === "same" ? (detail.vrf?.id ?? null) : vrf,
                    }
              )
            }
          >
            {pending ? "Adding…" : addLabel(change)}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** The same inbox as a modal, opened from the sources list. */
export function VirtChangesDialog({
  source,
  onOpenChange,
}: {
  source: VirtualizationSource
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent size="6xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-1.5">
            Pending changes - {source.name}
            <InfoTip>
              Danbyte only ever READS from{" "}
              {source.kind === "azure"
                ? "Azure"
                : source.kind === "datalix"
                  ? "Datalix"
                  : "a hypervisor"}{" "}
              - nothing here can change anything on {source.name}. This source
              is in {source.sync_mode} mode, so nothing is applied until you
              accept it, and accepting writes to the Danbyte inventory only.
              Ignore hides a row until it changes again.
            </InfoTip>
          </DialogTitle>
        </DialogHeader>
        <VirtChangesPanel source={source} />
      </DialogContent>
    </Dialog>
  )
}
