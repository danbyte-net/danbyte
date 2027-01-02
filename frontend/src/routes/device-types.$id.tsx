import { AssignToSiteButton, useCatalogScope } from "@/components/local-catalog"
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { rackMountSummary, sideOffsetText } from "@/lib/rack-mount"
import { useUrlTab } from "@/lib/use-url-tab"
import { plainDescription } from "@/lib/description-links"
import { useQuery } from "@tanstack/react-query"
import { useCallback, useState } from "react"

import { api, type DeviceType } from "@/lib/api"
import { PROFILE_LABELS, fmtMm } from "@/lib/din-geometry"
import { choiceLabel, useDcimChoices } from "@/lib/use-dcim-choices"
import { formatWatts } from "@/lib/rack-capacity"
import { CoolingMethodText } from "@/components/cells/cooling-cell"
import { Button } from "@/components/ui/button"
import { TagList } from "@/components/cells/tag-list"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { DeviceTypeDeleteDialog } from "@/components/device-type-delete-dialog"
import { DeviceTypeImages } from "@/components/device-type-images"
import {
  DEVICE_TYPE_COMPONENT_SUBS,
  DeviceTypeComponentsPane,
} from "@/components/device-type-components-pane"
import { lensSummary } from "@/lib/camera-lenses"
import { upsSummary } from "@/lib/ups"
import type { SectionKind } from "@/components/device-type-components-pane"
import { DeviceTypeFaceplatePane } from "@/components/device-type-faceplate-pane"
import { DeviceSensorsCard } from "@/components/device-sensors-card"
import { useExportBundle } from "@/components/device-bundle"
import { SyncDevicesButton } from "@/components/device-type-sync-dialog"
import { DeviceTypeImagePortsPane } from "@/components/device-type-image-ports-pane"
import {
  EditButton,
  DeleteButton,
  CloneMenuItem,
} from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { ObjectDocuments } from "@/components/object-documents"
import { SnmpVrfControl } from "@/components/snmp-vrf-control"
import {
  LocalityBadge,
  PromoteToGlobalButton,
} from "@/components/locality-badge"
import { EmbeddedDeviceTable } from "@/components/embedded-device-table"
import { KvCard, dash, type KvRow } from "@/components/kv-card"
import { NamedIcon } from "@/components/dynamic-icon"
import { LifecycleCard } from "@/components/lifecycle-card"
import { LifecycleBadge } from "@/components/cells/lifecycle-cell"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { CustomFieldValues } from "@/components/custom-field-display"
import { SnmpBindingControl } from "@/components/snmp-binding-control"
import { objCan, useMe } from "@/lib/use-me"
import { VulnerabilityMappingCard } from "@/components/vulnerabilities/mapping-card"
import { Model3DCard } from "@/components/model-3d-card"
import { ModelViewerCard } from "@/components/model-viewer-card"
import { useView3d, view3dSearch } from "@/lib/use-view-3d"
import type { View3dSearch } from "@/lib/use-view-3d"
import {
  CopyChangesCard,
  CopyOfBadge,
  CopyToSiteButton,
  LocalCopiesSection,
  MoveMembersButton,
} from "@/components/type-copies"

const DEVICE_TYPE_TABS = [
  "overview",
  "components",
  "faceplate",
  "photo-ports",
  "sensors",
  "devices",
  "documents",
  "journal",
  "history",
] as const
type DeviceTypeTab = (typeof DEVICE_TYPE_TABS)[number]

export const Route = createFileRoute("/device-types/$id")({
  // `?tab=components&sub=power-port` deep-links a component section. Both are
  // allow-listed here, so an unknown value never becomes part of the route's
  // search and the page falls back to its default instead of an empty pane.
  // Declaring them also puts both in the route's typed contract, so a `Link`
  // elsewhere can deep-link a section.
  validateSearch: (
    s: Record<string, unknown>
  ): { tab?: DeviceTypeTab; sub?: SectionKind } & View3dSearch => ({
    // The open view of the 3D model.
    ...view3dSearch(s),
    ...(typeof s.tab === "string" &&
    DEVICE_TYPE_TABS.includes(s.tab as DeviceTypeTab)
      ? { tab: s.tab as DeviceTypeTab }
      : {}),
    ...(typeof s.sub === "string" &&
    DEVICE_TYPE_COMPONENT_SUBS.includes(s.sub as SectionKind)
      ? { sub: s.sub as SectionKind }
      : {}),
  }),
  component: DeviceTypeDetail,
})

function DeviceTypeDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["device-type", id],
    queryFn: () => api<DeviceType>(`/api/device-types/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body deviceType={q.data} />
}

function Body({ deviceType: d }: { deviceType: DeviceType }) {
  const [tab, setTab] = useUrlTab<DeviceTypeTab>(
    "overview",
    "tab",
    DEVICE_TYPE_TABS
  )
  const { canDo, editableSites } = useMe()
  const nav = useNavigate()
  const { canAssign } = useCatalogScope(d, "devicetype")
  const canPromote =
    !!d.owning_site && editableSites === "all" && canDo("devicetype", "change")
  const canAddDevice = canDo("device", "add")
  const [deleting, setDeleting] = useState<DeviceType | null>(null)
  // Everything that makes this model work, as one shareable file.
  const bundle = useExportBundle({
    deviceTypeId: d.id,
    name: d.name,
    hasPhotos: !!(d.front_image || d.rear_image),
  })
  const goBack = useCallback(() => nav({ to: "/device-types" }), [nav])

  return (
    <DetailShell
      backTo="/device-types"
      backLabel="Device types"
      title={d.name}
      presence={{ type: "devicetype", id: d.id }}
      edit={
        canDo("devicetype", "change") && (
          <EditButton to="/device-types/$id/edit" params={{ id: d.id }} />
        )
      }
      actions={
        <>
          {/* Local IT changes a global type through its own copy. */}
          {!d.owning_site && !d.copied_from && canDo("devicetype", "add") && (
            <CopyToSiteButton kind="device-types" type={d} />
          )}
          {/* Push this model's templates at the fleet built from it (#103),
              instead of opening each device's own sync. */}
          {canDo("device", "change") && (
            <SyncDevicesButton
              deviceTypeId={d.id}
              name={d.name}
              deviceCount={d.device_count}
            />
          )}
        </>
      }
      exports={bundle.item}
      more={
        canDo("devicetype", "add") && (
          <CloneMenuItem to="/device-types/new" search={{ clone: d.id }} />
        )
      }
      remove={
        canDo("devicetype", "delete") && (
          <DeleteButton onClick={() => setDeleting(d)} />
        )
      }
      hero={
        <DetailHero
          title={d.name}
          image={d.iso_image}
          badges={
            <>
              <LifecycleBadge state={d.lifecycle_state} />
              <LocalityBadge owningSite={d.owning_site} />
              {d.copied_from && (
                <CopyOfBadge kind="device-types" origin={d.copied_from} />
              )}
              {canPromote && (
                <PromoteToGlobalButton
                  url={`/api/device-types/${d.id}/promote/`}
                  name={d.name}
                  invalidate={[["device-types"], ["device-type", d.id]]}
                />
              )}
              {canAssign && (
                <AssignToSiteButton
                  endpoint="/api/device-types/"
                  entry={d}
                  invalidate={[["device-types"], ["device-type", d.id]]}
                  copy={{ detailTo: "/device-types/$id" }}
                />
              )}
            </>
          }
          tags={
            d.tags.length > 0 && (
              <TagList tags={d.tags} listTo="/device-types" />
            )
          }
          description={plainDescription(d.description)}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "components", label: "Components", count: d.component_count },
        { value: "faceplate", label: "Faceplate" },
        ...(d.front_image || d.rear_image
          ? [{ value: "photo-ports", label: "Photo ports" }]
          : []),
        { value: "sensors", label: "Sensors", count: d.sensor_count },
        { value: "devices", label: "Devices", count: d.device_count },
        { value: "documents", label: "Documents", count: d.document_count },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        {d.copied_from && (
          <div className="mb-6">
            <CopyChangesCard
              kind="device-types"
              type={{ ...d, copied_from: d.copied_from }}
              memberCount={d.device_count}
            />
          </div>
        )}
        <DeviceTypeOverview deviceType={d} />
        {!d.copied_from && !d.owning_site && (
          <div className="mt-6">
            <LocalCopiesSection kind="device-types" type={d} />
          </div>
        )}

        <div className="mt-6">
          <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
            Rack-face images
          </h2>
          <p className="mb-3 max-w-2xl text-[12px] text-muted-foreground">
            Front and rear images are painted onto this type's devices in rack
            elevations.
          </p>
          <DeviceTypeImages deviceType={d} />
        </div>
      </DetailTab>
      <DetailTab value="components" bare>
        <DeviceTypeComponentsPane deviceTypeId={d.id} />
      </DetailTab>
      <DetailTab value="faceplate">
        <DeviceTypeFaceplatePane deviceType={d} />
      </DetailTab>
      <DetailTab value="photo-ports">
        <DeviceTypeImagePortsPane deviceType={d} />
      </DetailTab>
      {/* Not `bare`: that mode is for panes that fill the tab edge-to-edge and
          bring their own scroll region (Components). A Section-based card needs
          the shell's standard p-4/lg:p-6 like every other tab, or its heading
          sits flush against the tab strip. */}
      <DetailTab value="sensors">
        {/* Sensors belong to the MODEL, not one box: an OID that reads drive
            health on this chassis reads it on every one you own. Defined here,
            every device of this type inherits them. */}
        <DeviceSensorsCard deviceTypeId={d.id} typeScoped />
      </DetailTab>
      <DetailTab value="devices">
        <div className="grid gap-3">
          {(canAddDevice || canDo("device", "change")) && (
            <div className="flex justify-end gap-2">
              {canDo("device", "change") && (
                <MoveMembersButton
                  kind="device-types"
                  type={d}
                  origin={d.copied_from ?? null}
                />
              )}
              {canAddDevice && (
                <Button size="sm" asChild>
                  <Link to="/devices/new" search={{ device_type: d.id }}>
                    Add device
                  </Link>
                </Button>
              )}
            </div>
          )}
          <EmbeddedDeviceTable
            filter={{ device_type: d.id }}
            emptyText="No devices of this type yet."
          />
        </div>
      </DetailTab>
      <DetailTab value="documents">
        {/* Manuals/datasheets attached to the MODEL carry to every device of
            this type - each device's Documents tab lists them read-only. */}
        <ObjectDocuments objectType="api.devicetype" objectId={d.id} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.devicetype" objectId={d.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.devicetype" objectId={d.id} />
      </DetailTab>

      <DeviceTypeDeleteDialog
        deviceType={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
      {bundle.dialog}
    </DetailShell>
  )
}

/** Device-type attributes that used to crowd the header, grouped into labelled
 * tables. Only the identifying manufacturer/model stay up top. */
function DeviceTypeOverview({ deviceType: d }: { deviceType: DeviceType }) {
  const { humanIds, canDo } = useMe()
  const choices = useDcimChoices()
  const view3d = useView3d()

  const hardware: KvRow[] = [
    ...(humanIds && d.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{d.numid}</span>,
          } satisfies KvRow,
        ]
      : []),
    {
      label: "Manufacturer",
      value: d.manufacturer ? (
        <Link
          to="/manufacturers/$id"
          params={{ id: d.manufacturer.id }}
          className="link"
        >
          {d.manufacturer.name}
        </Link>
      ) : (
        dash
      ),
    },
    {
      label: "Model",
      value: d.model ? (
        <span className="font-mono text-[13px]">{d.model}</span>
      ) : (
        dash
      ),
    },
    { label: "Part number", value: d.part_number || dash },
    {
      label: "Icon",
      value: d.icon ? (
        <span className="inline-flex items-center gap-1.5">
          <NamedIcon name={d.icon} className="size-4" />
          <span className="font-mono text-[13px]">{d.icon}</span>
        </span>
      ) : (
        dash
      ),
    },
    {
      label: "Rack units",
      value: <span className="num">{d.u_height}U</span>,
    },
    {
      label: "Rack mounting",
      value:
        d.u_height > 0
          ? rackMountSummary(d.rack_mount)
          : (sideOffsetText(d.rack_mount) ?? dash),
    },
    ...(d.camera ? [{ label: "Lenses", value: lensSummary(d.camera) }] : []),
    ...(d.ups ? [{ label: "UPS", value: upsSummary(d.ups) }] : []),
    {
      label: "Airflow",
      value: d.airflow ? choiceLabel(choices.airflow, d.airflow) : dash,
    },
    {
      // A blank method reads as air for the type's devices (#434).
      label: "Cooling",
      value: (
        <span className="inline-flex items-center gap-2">
          <CoolingMethodText value={d.cooling_method || "air"} />
          {!d.cooling_method && (
            <span className="text-[11px] text-muted-foreground">(default)</span>
          )}
        </span>
      ),
    },
    {
      label: "Heat output",
      value:
        d.heat_output_w != null ? (
          <span className="num">{formatWatts(d.heat_output_w)}</span>
        ) : (
          dash
        ),
    },
  ]

  // The body's size and the DIN rails it mounts on (#277).
  const mmOrDash = (v: number | null) => (v != null ? `${fmtMm(v)} mm` : dash)
  const sizeRows: KvRow[] = [
    { label: "Width", value: mmOrDash(d.width_mm) },
    { label: "Height", value: mmOrDash(d.height_mm) },
    { label: "Depth", value: mmOrDash(d.depth_mm) },
    {
      label: "DIN rail profiles",
      value: d.din_profiles.length
        ? d.din_profiles.map((p) => PROFILE_LABELS[p]).join(", ")
        : dash,
    },
    ...(d.din_profiles.length
      ? [
          {
            label: "Rail position",
            value:
              d.din_rail_mm != null ? `${fmtMm(d.din_rail_mm)} mm` : "Middle",
          } satisfies KvRow,
        ]
      : []),
  ]

  const usage: KvRow[] = [
    {
      label: "Devices",
      value:
        d.device_count > 0 ? (
          <Link to="/devices" search={{ type: d.id }} className="num link">
            {d.device_count}
          </Link>
        ) : (
          <span className="num text-muted-foreground">0</span>
        ),
    },
  ]

  // The Components tab's breakdown, surfaced where people first look.
  // Every row deep-links to its section; kinds with nothing stay silent.
  const componentRows: KvRow[] = Object.entries(d.component_counts ?? {}).map(
    ([sub, n]) => ({
      label: COMPONENT_KIND_LABELS[sub] ?? sub,
      value: (
        <Link
          to="/device-types/$id"
          params={{ id: d.id }}
          search={{ tab: "components", sub: sub as SectionKind }}
          className="num link"
        >
          {n}
        </Link>
      ),
    })
  )

  const monitoring: KvRow[] = [
    {
      label: "SNMP profile",
      value: (
        <SnmpBindingControl
          aria-label="SNMP profile"
          scope="device_type"
          objectId={d.id}
          canEdit={canDo("devicetype", "change")}
          inline
        />
      ),
    },
    {
      label: "Discovered-IP VRF",
      value: (
        <SnmpVrfControl
          scope="device_type"
          objectId={d.id}
          canEdit={canDo("devicetype", "change")}
        />
      ),
    },
  ]

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-2">
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
        <KvCard title="Hardware" rows={hardware} />
        <CustomFieldValues
          model="devicetype"
          values={d.custom_fields}
          layout="cards"
        />
        <KvCard title="Size and DIN rail" rows={sizeRows} />
        {componentRows.length > 0 && (
          <KvCard title="Components" rows={componentRows} />
        )}
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
        {d.model_3d ? (
          <ModelViewerCard
            source={{
              model: {
                url: d.model_3d,
                fit: d.model_3d_fit ?? "auto",
                up: d.model_3d_up ?? "y",
                front: d.model_3d_front ?? "+z",
                views: d.model_3d_views,
              },
              sizeMm: d,
              templatePorts: d.model_ports ?? null,
            }}
            {...view3d}
          />
        ) : (
          d.model_3d_generated && (
            <ModelViewerCard
              sourceLabel="Generated"
              source={{
                model: {
                  url: d.model_3d_generated.url,
                  fit: "native",
                  up: "y",
                  front: "-z",
                },
                templatePorts: d.model_3d_generated.model_ports,
              }}
            />
          )
        )}
        <KvCard title="Usage" rows={usage} />
        <KvCard title="Monitoring" rows={monitoring} />
        <LifecycleCard item={d} />
        <VulnerabilityMappingCard
          subject="device_type"
          object={{ id: d.id, name: d.model || d.name }}
          canEdit={objCan(d, "change", canDo("devicetype", "change"))}
        />
        <Model3DCard
          kind="device-types"
          id={d.id}
          own={d.model_3d ?? null}
          farUrl={d.model_3d_far ?? null}
          scan={d.model_3d_scan ?? null}
          fit={d.model_3d_fit ?? "auto"}
          up={d.model_3d_up ?? "y"}
          front={d.model_3d_front ?? "+z"}
          canEdit={objCan(d, "change", canDo("devicetype", "change"))}
          queryKey={["device-type", d.id]}
          typeId={d.id}
          generated={d.model_3d_generated ?? null}
          studio={{
            pending: !!d.images_pending,
            generated: !!(d.front_image || d.rear_image || d.iso_image),
            reference: d.model_reference ?? null,
            source: d.images_source ?? null,
          }}
        />
      </div>
    </div>
  )
}

/** Sub-tab slug → human label, matching the Components tab's sections. */
const COMPONENT_KIND_LABELS: Record<string, string> = {
  interface: "Interfaces",
  "console-port": "Console ports",
  "console-server-port": "Console server ports",
  "power-port": "Power ports",
  "power-outlet": "Power outlets",
  "rear-port": "Rear ports",
  "front-port": "Front ports",
  "device-bay": "Device bays",
  "module-bay": "Module bays",
  "inventory-item": "Hardware",
  "aux-port": "Aux ports",
  antenna: "Antennas",
}
