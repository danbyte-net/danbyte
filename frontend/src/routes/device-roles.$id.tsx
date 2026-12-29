import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useUrlTab } from "@/lib/use-url-tab"
import { useQuery } from "@tanstack/react-query"
import { useCallback, useState } from "react"

import { api, type DeviceRole } from "@/lib/api"
import { cssColor } from "@/lib/utils"
import { ColorBadge } from "@/components/cells/color-badge"
import { MOUNT_LABEL } from "@/components/floorplan/mounting"
import { NamedIcon } from "@/components/dynamic-icon"
import { TileBadge } from "@/components/floorplan/tile-badge"
import { TimeCell } from "@/components/cells/time-ago"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { QueryError } from "@/components/query-error"
import { Loading } from "@/components/loading"
import { DeviceRoleDeleteDialog } from "@/components/device-role-delete-dialog"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { EmbeddedDeviceTable } from "@/components/embedded-device-table"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { CustomFieldValues } from "@/components/custom-field-display"
import { SnmpBindingControl } from "@/components/snmp-binding-control"
import { useMe } from "@/lib/use-me"
import {
  LocalCopyButton,
  ScopeBadges,
  useCatalogScope,
} from "@/components/local-catalog"

export const Route = createFileRoute("/device-roles/$id")({
  component: DeviceRoleDetail,
})

function DeviceRoleDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["device-role", id],
    queryFn: () => api<DeviceRole>(`/api/device-roles/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body role={q.data} />
}

function Body({ role: r }: { role: DeviceRole }) {
  const [tab, setTab] = useUrlTab<
    "overview" | "devices" | "journal" | "history"
  >("overview")
  const nav = useNavigate()
  const [deleting, setDeleting] = useState<DeviceRole | null>(null)
  const goBack = useCallback(() => nav({ to: "/device-roles" }), [nav])
  const scope = useCatalogScope(r, "devicerole")
  const invalidate = [["device-roles"], ["device-role", r.id]] as const

  return (
    <DetailShell
      backTo="/device-roles"
      backLabel="Device roles"
      title={r.name}
      presence={{ type: "devicerole", id: r.id }}
      edit={
        scope.canChange && (
          <EditButton to="/device-roles/$id/edit" params={{ id: r.id }} />
        )
      }
      actions={
        // A global role a site editor can't change: their site's own copy.
        scope.canCopy && (
          <LocalCopyButton
            endpoint="/api/device-roles/"
            entry={r}
            detailTo="/device-roles/$id"
            invalidate={[["device-roles"], ["device-roles-picker"]]}
          />
        )
      }
      remove={
        scope.canRemove && <DeleteButton onClick={() => setDeleting(r)} />
      }
      hero={
        <>
          <DetailHero
            title={
              <ColorBadge
                name={r.name}
                color={r.color || undefined}
                icon={<NamedIcon name={r.icon} />}
              />
            }
            badges={
              <ScopeBadges
                row={r}
                slug="devicerole"
                promoteUrl={`/api/device-roles/${r.id}/promote/`}
                invalidate={invalidate}
                copy={{ detailTo: "/device-roles/$id" }}
              />
            }
            description={r.description}
          />

          <section className="border-b border-border px-6 py-4">
            <div className="flex flex-wrap items-center gap-3">
              <h2 className="text-sm font-semibold">SNMP profile</h2>
              <SnmpBindingControl
                scope="device_role"
                objectId={r.id}
                canEdit={scope.canChange}
              />
            </div>
            <p className="mt-1 text-[11px] text-muted-foreground">
              Default SNMP profile for devices with this role - a device or
              device type can override it.
            </p>
          </section>
        </>
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "devices", label: "Devices", count: r.device_count },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        <DeviceRoleOverview role={r} />
      </DetailTab>
      <DetailTab value="devices">
        <EmbeddedDeviceTable filter={{ role: r.id }} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.devicerole" objectId={r.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.devicerole" objectId={r.id} />
      </DetailTab>

      <DeviceRoleDeleteDialog
        role={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
    </DetailShell>
  )
}

/** Device-role attributes that used to crowd the header, grouped into tables.
 * Only the colored name badge and description stay up top. */
function DeviceRoleOverview({ role: r }: { role: DeviceRole }) {
  const { humanIds } = useMe()

  const details: KvRow[] = [
    ...(humanIds && r.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{r.numid}</span>,
          } satisfies KvRow,
        ]
      : []),
    {
      label: "Slug",
      value: <span className="font-mono text-[13px]">{r.slug}</span>,
      copy: r.slug,
    },
    {
      label: "Color",
      value: r.color ? (
        <span className="inline-flex items-center gap-1.5">
          <span
            className="h-3 w-3 rounded-sm border border-border"
            style={{ backgroundColor: cssColor(r.color) }}
          />
          <span className="font-mono">{r.color}</span>
        </span>
      ) : (
        dash
      ),
    },
    {
      label: "Icon",
      value: r.icon ? (
        <span className="inline-flex items-center gap-1.5">
          <TileBadge color={r.color} icon={r.icon} className="size-4" />
          <span className="font-mono">{r.icon}</span>
        </span>
      ) : (
        dash
      ),
    },
    { label: "Devices", value: <span className="num">{r.device_count}</span> },
    { label: "VMs", value: <span className="num">{r.vm_count}</span> },
    { label: "Created", value: <TimeCell iso={r.created_at} /> },
    { label: "Updated", value: <TimeCell iso={r.updated_at} /> },
  ]

  const behaviour: KvRow[] = [
    { label: "Patch-panel role", value: r.is_patch_panel ? "Yes" : "No" },
    { label: "Camera field of view", value: r.has_fov ? "Yes" : "No" },
    {
      label: "Default mounting",
      value: MOUNT_LABEL[r.default_mount || "floor"],
    },
    { label: "Config template", value: r.config_template?.name ?? dash },
  ]

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <KvCard title="Device role" rows={details} />
      <KvCard title="Behaviour" rows={behaviour} />
      <CustomFieldValues
        model="devicerole"
        values={r.custom_fields}
        layout="cards"
      />
    </div>
  )
}
