import { useMemo, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Plus } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import type {
  Platform,
  PlatformSoftware,
  PlatformSoftwareCounts,
  PlatformTarget,
  PlatformVersion,
} from "@/lib/api"
import { dash } from "@/components/cells/dash"
import { ColorBadge } from "@/components/cells/color-badge"
import { SOFTWARE_TARGET_LABELS } from "@/components/cells/software-version-cell"
import type { DeviceColumnId } from "@/components/columns/device-columns"
import type { VmColumnId } from "@/components/columns/vm-columns"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { EmbeddedDeviceTable } from "@/components/embedded-device-table"
import { EmbeddedVmTable } from "@/components/embedded-tables"
import { CopyButton } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import {
  PlatformTargetDialog,
  PlatformVersionDialog,
  usePlatformVersions,
  useSoftwareChanged,
} from "@/components/platform-software-dialogs"
import { PlatformVersionStatusBadge } from "@/components/platform-version-status"
import { QueryError } from "@/components/query-error"
import { RowActions } from "@/components/row-actions"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { TruncatedText } from "@/components/ui/truncated-text"

// A platform's Software tab (#395): who is on target, the targets, the
// versions, and the devices and VMs that run something else.

const CHECKSUM_LABELS = {
  "": "",
  md5: "MD5",
  sha1: "SHA-1",
  sha256: "SHA-256",
  sha512: "SHA-512",
}

const DEVICE_COLUMNS: DeviceColumnId[] = [
  "name",
  "role",
  "type",
  "site",
  "software_version",
  "software_target",
]
const VM_COLUMNS: VmColumnId[] = [
  "name",
  "role",
  "site",
  "software_version",
  "software_target",
]

const STATES = [
  { key: "on", label: SOFTWARE_TARGET_LABELS.on, variant: "success" },
  { key: "off", label: SOFTWARE_TARGET_LABELS.off, variant: "warning" },
  {
    key: "unknown",
    label: SOFTWARE_TARGET_LABELS.unknown,
    variant: "secondary",
  },
  { key: "no_target", label: "No target", variant: "secondary" },
] as const

type Dialog =
  | { kind: "version"; item: PlatformVersion | null }
  | { kind: "target"; item: PlatformTarget | null }
  | { kind: "delete-version"; item: PlatformVersion }
  | { kind: "delete-target"; item: PlatformTarget }

export function PlatformSoftwareTab({
  platform,
  canEdit,
}: {
  platform: Platform
  canEdit: boolean
}) {
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const close = () => setDialog(null)
  const changed = useSoftwareChanged(platform.id)
  const counts = useQuery({
    queryKey: ["platform-software", platform.id],
    queryFn: () =>
      api<PlatformSoftware>(`/api/platforms/${platform.id}/software/`),
  })
  const versions = usePlatformVersions(platform.id)
  const targets = useQuery({
    queryKey: ["platform-targets", platform.id],
    queryFn: () =>
      apiAll<PlatformTarget>(`/api/platform-targets/?platform=${platform.id}`),
  })
  const remove = useMutation({
    mutationFn: (path: string) => api<void>(path, { method: "DELETE" }),
    onSuccess: () => {
      changed()
      toast.success("Deleted")
      close()
    },
    onError: (err) => apiErrorToast(err),
  })
  const offFilter = useMemo(
    () => ({ effective_platform: platform.id, software_target: "off" }),
    [platform.id]
  )
  const vmFilter = useMemo(
    () => ({ platform: platform.id, software_target: "off" }),
    [platform.id]
  )

  const error = counts.error ?? versions.error ?? targets.error
  if (error) return <QueryError error={error} />
  if (!counts.data || !versions.data || !targets.data) return <Loading />

  const { devices, virtual_machines: vms, running } = counts.data
  const versionRows = versions.data.results
  const targetRows = targets.data.results
  const known = new Map(versionRows.map((v) => [v.version, v]))
  const runs = new Map(running.map((r) => [r.version, r]))
  const hasVms = platform.vm_count > 0

  /** A target version, with its status when that isn't Approved. */
  const wanted = (version: string) => {
    const v = known.get(version)
    return (
      <span className="inline-flex items-center gap-2">
        <span className="font-mono text-xs">{version}</span>
        {v?.status === "not_approved" && (
          <PlatformVersionStatusBadge status={v.status} />
        )}
      </span>
    )
  }

  const countColumns: SimpleColumn<(typeof STATES)[number]>[] = [
    {
      id: "state",
      header: "Status",
      cell: (s) => <Badge variant={s.variant}>{s.label}</Badge>,
      flex: true,
    },
    {
      id: "devices",
      header: "Devices",
      align: "right",
      cell: (s) => <span className="num">{devices[s.key]}</span>,
    },
    ...(hasVms
      ? [
          {
            id: "vms",
            header: "VMs",
            align: "right",
            cell: (s: (typeof STATES)[number]) => (
              <span className="num">{vms[s.key]}</span>
            ),
          } satisfies SimpleColumn<(typeof STATES)[number]>,
        ]
      : []),
  ]

  const targetColumns: SimpleColumn<PlatformTarget | null>[] = [
    {
      id: "type",
      header: "Device type",
      flex: true,
      cell: (t) =>
        t ? (t.device_type?.name ?? <Any />) : <Any label="All others" />,
    },
    {
      id: "role",
      header: "Role",
      cell: (t) =>
        t?.role ? (
          <ColorBadge name={t.role.name} color={t.role.color || undefined} />
        ) : (
          t && <Any />
        ),
    },
    {
      id: "site",
      header: "Site",
      cell: (t) => t && (t.site?.name ?? <Any />),
    },
    {
      id: "version",
      header: "Target version",
      cell: (t) => wanted(t ? t.version : (platform.target_version ?? "")),
    },
    ...(canEdit
      ? [
          {
            id: "actions",
            header: "",
            align: "right",
            stuck: true,
            cell: (t: PlatformTarget | null) =>
              t ? (
                <RowActions
                  onEdit={() => setDialog({ kind: "target", item: t })}
                  onDelete={() => setDialog({ kind: "delete-target", item: t })}
                />
              ) : (
                <RowActions
                  editTo="/platforms/$id/edit"
                  editParams={{ id: platform.id }}
                />
              ),
          } satisfies SimpleColumn<PlatformTarget | null>,
        ]
      : []),
  ]

  const versionColumns: SimpleColumn<PlatformVersion>[] = [
    {
      id: "version",
      header: "Version",
      cell: (v) => <span className="font-mono text-xs">{v.version}</span>,
    },
    {
      id: "status",
      header: "Status",
      cell: (v) => <PlatformVersionStatusBadge status={v.status} />,
    },
    {
      id: "devices",
      header: "Devices",
      align: "right",
      cell: (v) => (
        <span className="num">{runs.get(v.version)?.devices ?? 0}</span>
      ),
    },
    ...(hasVms
      ? [
          {
            id: "vms",
            header: "VMs",
            align: "right",
            cell: (v: PlatformVersion) => (
              <span className="num">
                {runs.get(v.version)?.virtual_machines ?? 0}
              </span>
            ),
          } satisfies SimpleColumn<PlatformVersion>,
        ]
      : []),
    {
      id: "file",
      header: "File address",
      cell: (v) => <Copyable value={v.file_address} />,
    },
    {
      id: "checksum",
      header: "Checksum",
      cell: (v) => (
        <Copyable
          value={v.checksum}
          before={CHECKSUM_LABELS[v.checksum_type]}
          className="max-w-32"
        />
      ),
    },
    {
      id: "notes",
      header: "Release notes",
      cell: (v) =>
        v.release_notes_url ? (
          <a
            href={v.release_notes_url}
            target="_blank"
            rel="noreferrer"
            className="link"
          >
            Open
          </a>
        ) : (
          dash
        ),
    },
    {
      id: "note",
      header: "Note",
      flex: true,
      cell: (v) =>
        v.note ? (
          <TruncatedText className="max-w-64">{v.note}</TruncatedText>
        ) : (
          dash
        ),
    },
    ...(canEdit
      ? [
          {
            id: "actions",
            header: "",
            align: "right",
            stuck: true,
            cell: (v: PlatformVersion) => (
              <RowActions
                onEdit={() => setDialog({ kind: "version", item: v })}
                onDelete={() => setDialog({ kind: "delete-version", item: v })}
              />
            ),
          } satisfies SimpleColumn<PlatformVersion>,
        ]
      : []),
  ]

  const shownTargets: (PlatformTarget | null)[] = platform.target_version
    ? [...targetRows, null]
    : targetRows

  return (
    <div className="space-y-6">
      <div className="max-w-md">
        <Section title="On target">
          <SimpleTable
            columns={countColumns}
            data={STATES.filter(
              (s) => s.key !== "no_target" || any(devices, vms)
            )}
            getRowKey={(s) => s.key}
          />
        </Section>
      </div>

      <Section
        title="Targets"
        actions={
          canEdit && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => setDialog({ kind: "target", item: null })}
            >
              <Plus className="h-3.5 w-3.5" /> Add target
            </Button>
          )
        }
      >
        <SimpleTable
          columns={targetColumns}
          data={shownTargets}
          getRowKey={(t) => t?.id ?? "platform"}
          empty="No targets."
        />
      </Section>

      <Section
        title="Versions"
        actions={
          canEdit && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => setDialog({ kind: "version", item: null })}
            >
              <Plus className="h-3.5 w-3.5" /> Add version
            </Button>
          )
        }
      >
        <SimpleTable
          columns={versionColumns}
          data={versionRows}
          getRowKey={(v) => v.id}
          empty="No versions."
        />
      </Section>

      {devices.off > 0 && (
        <Section title="Devices off target" count={devices.off}>
          <EmbeddedDeviceTable
            filter={offFilter}
            include={DEVICE_COLUMNS}
            tableId="platform-off-target-devices"
          />
        </Section>
      )}
      {vms.off > 0 && (
        <Section title="Virtual machines off target" count={vms.off}>
          <EmbeddedVmTable
            filter={vmFilter}
            include={VM_COLUMNS}
            tableId="platform-off-target-vms"
          />
        </Section>
      )}

      {dialog?.kind === "version" && (
        <PlatformVersionDialog
          platformId={platform.id}
          item={dialog.item}
          onClose={close}
        />
      )}
      {dialog?.kind === "target" && (
        <PlatformTargetDialog
          platformId={platform.id}
          item={dialog.item}
          onClose={close}
        />
      )}
      {dialog?.kind === "delete-version" && (
        <ConfirmDialog
          open
          onOpenChange={(o) => !o && close()}
          title={`Delete version ${dialog.item.version}?`}
          description="Targets with this version stay as they are."
          pending={remove.isPending}
          onConfirm={() =>
            remove.mutate(`/api/platform-versions/${dialog.item.id}/`)
          }
        />
      )}
      {dialog?.kind === "delete-target" && (
        <ConfirmDialog
          open
          onOpenChange={(o) => !o && close()}
          title={`Delete the target ${dialog.item.version}?`}
          description="Its devices then follow the next target that fits."
          pending={remove.isPending}
          onConfirm={() =>
            remove.mutate(`/api/platform-targets/${dialog.item.id}/`)
          }
        />
      )}
    </div>
  )
}

function any(devices: PlatformSoftwareCounts, vms: PlatformSoftwareCounts) {
  return devices.no_target + vms.no_target > 0
}

function Any({ label = "Any" }: { label?: string }) {
  return <span className="text-muted-foreground">{label}</span>
}

/** A long text on one line, with a button that copies all of it. */
function Copyable({
  value,
  before,
  className = "max-w-64",
}: {
  value: string
  before?: string
  className?: string
}) {
  if (!value) return dash
  return (
    <span className="inline-flex items-center gap-1.5 text-xs">
      {before && <span className="text-muted-foreground">{before}</span>}
      <TruncatedText className={`font-mono ${className}`}>
        {value}
      </TruncatedText>
      <CopyButton value={value} />
    </span>
  )
}
