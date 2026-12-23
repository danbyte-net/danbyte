import { useEffect, useState } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { RotateCcw } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  DeviceRole,
  FloorTileTypeOption,
  FloorplanPopoverSettings,
  TenantSettings,
} from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { Button } from "@/components/ui/button"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { TileBadge } from "@/components/floorplan/tile-badge"
import { QueryError } from "@/components/query-error"
import { Loading } from "@/components/loading"
import { FormSelect, FormText } from "@/components/forms"
import {
  FieldListEditor,
  FieldScopeHeading,
  FieldScopeRow,
  useCustomFieldMeta,
} from "@/components/settings/field-list-editor"
import type { FieldMeta } from "@/components/settings/field-list-editor"
import { PanelLayoutsCard } from "@/components/settings/panel-layouts-card"
import {
  SettingsCard,
  SettingsHeader,
} from "@/components/settings/settings-card"
import { apiErrorToast } from "@/lib/api-toast"

/** Labels + hints for the server's built-in vocabulary. A key without an entry
 * still renders (falling back to the raw key), so a newly-added server field is
 * never invisible here. Custom fields are labelled from their own definitions. */
const FIELD_META: Partial<Record<string, FieldMeta>> = {
  name: { label: "Name", hint: "Label, or the linked object's name" },
  type: { label: "Type", hint: "Tile type or device role" },
  status: { label: "Status", hint: "Such as planned, reserved or active" },
  linked: {
    label: "Linked object",
  },
  position: { label: "Position", hint: "Grid X, Y" },
  size: { label: "Size", hint: "In grid cells" },
  orientation: { label: "Orientation", hint: "Rotation in degrees" },
  color: { label: "Color" },
  fov: { label: "Camera view", hint: "Field of view of a camera" },
  plan: { label: "Plan" },
  created: { label: "Created" },
  updated: { label: "Updated" },
  utilization: {
    label: "Utilization",
    hint: "Racks: used units. Cabinets: devices and rails",
  },
  power: { label: "Power", hint: "Racks: power used and available" },
  cooling: { label: "Cooling", hint: "Racks: heat and cooling" },
  ports: { label: "Ports", hint: "Racks: ports in use, also on patch panels" },
  weight: { label: "Weight", hint: "Racks: weight and maximum weight" },
  device_count: {
    label: "Device count",
    hint: "Racks and cabinets: devices in it",
  },
  rail_count: { label: "Rails", hint: "Cabinets: DIN rails on the plate" },
  check: { label: "Monitoring", hint: "Such as up, degraded or down" },
  linked_status: {
    label: "Object status",
    hint: "Status of the rack or device",
  },
  linked_role: { label: "Object role", hint: "Role of the rack or device" },
  linked_site: { label: "Site" },
  linked_description: {
    label: "Description",
  },
  linked_tags: { label: "Tags" },
  linked_numid: { label: "Object number", hint: "Number such as #27" },
  linked_primary_ip: { label: "Primary IP", hint: "Devices only" },
  linked_serial: { label: "Serial", hint: "Devices only" },
  linked_asset_tag: { label: "Asset tag", hint: "Devices only" },
  faceplate: {
    label: "Faceplate",
    hint: "Devices only, front and rear panel",
  },
}

/** Groups for the "add a field" picker, so 25+ keys stay navigable. */
const GROUPS: { title: string; keys: string[] }[] = [
  {
    title: "Tile",
    keys: [
      "name",
      "type",
      "status",
      "linked",
      "position",
      "size",
      "orientation",
      "color",
      "fov",
      "plan",
      "created",
      "updated",
    ],
  },
  {
    title: "Live status",
    keys: [
      "utilization",
      "power",
      "cooling",
      "ports",
      "weight",
      "device_count",
      "rail_count",
      "check",
    ],
  },
  {
    title: "Rack or device on the tile",
    keys: [
      "linked_status",
      "linked_role",
      "linked_site",
      "linked_description",
      "linked_tags",
      "linked_numid",
      "linked_primary_ip",
      "linked_serial",
      "linked_asset_tag",
      "faceplate",
    ],
  },
]

const GLOBAL = "__global__"

const CF_MODELS = ["device", "rack", "cabinet"] as const

export const Route = createFileRoute("/settings/floorplan")({
  component: FloorplanSettingsPage,
})

function FloorplanSettingsPage() {
  const { canManage, canManageDeployment } = useMe()
  const qc = useQueryClient()

  // Which layer is being edited. Tenants genuinely differ, so THIS TENANT is the
  // default; the deployment default is what a tenant inherits when it doesn't
  // override, and only a deployment admin can touch it.
  const [layer, setLayer] = useState<"tenant" | "deployment">("tenant")
  const editingTenant = layer === "tenant"

  const q = useQuery({
    queryKey: editingTenant
      ? ["tenant-floorplan-popover"]
      : ["deployment-floorplan-popover"],
    queryFn: () =>
      api<FloorplanPopoverSettings>(
        editingTenant
          ? "/api/tenant-settings/floorplan-popover/"
          : "/api/deployment/floorplan-popover/"
      ),
    enabled: editingTenant ? canManage : canManageDeployment,
  })
  const tileTypes = useQuery({
    queryKey: ["floor-tile-types-picker"],
    queryFn: () =>
      apiAll<FloorTileTypeOption>("/api/floor-tile-types/?picker=1"),
  })
  const roles = useQuery({
    queryKey: ["device-roles"],
    queryFn: () => apiAll<DeviceRole>("/api/device-roles/"),
  })
  // Custom fields are the tenant's own - never enumerated server-side, so the
  // options come from their definitions and ride the generic cf_<key> convention.
  const cfMeta = useCustomFieldMeta(CF_MODELS)

  // Local working copy of BOTH layers; saved together.
  const [fields, setFields] = useState<string[] | null>(null)
  const [overrides, setOverrides] = useState<Record<string, string[]> | null>(
    null
  )
  const [override, setOverride] = useState<boolean | null>(null)
  const [scope, setScope] = useState<string>(GLOBAL)
  useEffect(() => {
    if (q.data) {
      setFields(q.data.popover_fields)
      setOverrides(q.data.tile_overrides)
      setOverride(q.data.override ?? null)
    }
  }, [q.data])

  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api<FloorplanPopoverSettings>(
        editingTenant
          ? "/api/tenant-settings/floorplan-popover/"
          : "/api/deployment/floorplan-popover/",
        { method: "PUT", body: JSON.stringify(body) }
      ),
    onSuccess: (data) => {
      setFields(data.popover_fields)
      setOverrides(data.tile_overrides)
      setOverride(data.override ?? null)
      qc.invalidateQueries({
        queryKey: editingTenant
          ? ["tenant-floorplan-popover"]
          : ["deployment-floorplan-popover"],
      })
      // The canvas reads the effective config - refresh so it takes effect
      // without a reload.
      qc.invalidateQueries({ queryKey: ["floorplan-popover"] })
      toast.success("Saved")
    },
    onError: (e) => apiErrorToast(e),
  })

  if (!canManage)
    return (
      <p className="text-sm text-muted-foreground">
        Only administrators can change this.
      </p>
    )
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data || fields === null || overrides === null) return <Loading />

  // When this tenant inherits, the whole editor is a read-only preview of what
  // it's inheriting.
  const inheriting = editingTenant && override === false

  const meta = (key: string): FieldMeta =>
    FIELD_META[key] ?? cfMeta[key] ?? { label: key, hint: "" }

  const allKeys = [...q.data.available, ...Object.keys(cfMeta)]
  const cfKeys = Object.keys(cfMeta)

  // The list being edited: the global one, or the scope's override. While this
  // tenant inherits, nothing is editable - it's a preview.
  const isGlobal = scope === GLOBAL
  const overriding = !inheriting && (isGlobal || scope in overrides)
  const current = isGlobal ? fields : (overrides[scope] ?? fields)

  const setCurrent = (next: string[]) => {
    if (isGlobal) setFields(next)
    else setOverrides({ ...overrides, [scope]: next })
  }
  const startOverride = () =>
    setOverrides({ ...overrides, [scope]: [...fields] })
  const resetToInherit = () => {
    const next = { ...overrides }
    delete next[scope]
    setOverrides(next)
  }

  const dirty =
    JSON.stringify(fields) !== JSON.stringify(q.data.popover_fields) ||
    JSON.stringify(overrides) !== JSON.stringify(q.data.tile_overrides) ||
    override !== (q.data.override ?? null)

  const scopeRow = (
    key: string,
    label: string,
    badge: { color?: string; icon?: string } | null,
    custom: boolean
  ) => (
    <FieldScopeRow
      key={key}
      active={scope === key}
      onSelect={() => setScope(key)}
      // The same badge the palette and the objects sidebar draw, so a type is
      // recognisable wherever it appears.
      badge={badge && <TileBadge color={badge.color} icon={badge.icon} />}
      label={label}
      custom={custom}
    />
  )

  return (
    <div className="space-y-6">
      <SettingsHeader title="Floor plans" />

      {/* Tenants genuinely differ here, so THIS TENANT is the default layer; the
          deployment default is what a tenant inherits when it doesn't override. */}
      {canManageDeployment && (
        <SegmentedTabs
          value={layer}
          onValueChange={setLayer}
          items={[
            { value: "tenant", label: "This tenant" },
            { value: "deployment", label: "All tenants" },
          ]}
        />
      )}

      <SettingsCard
        title="Tile pop-up"
        description="What you see when you point at a tile."
        layout="flush"
        inherit={
          editingTenant
            ? {
                overridden: !!override,
                onChange: (next) => {
                  setOverride(next)
                  // Seed the override from what it was inheriting, so you start
                  // from the current look rather than a blank slate.
                  if (next && q.data.deployment_defaults) {
                    setFields(q.data.deployment_defaults.popover_fields)
                    setOverrides(q.data.deployment_defaults.tile_overrides)
                  }
                },
                labels: { on: "Own settings", off: "Default" },
                summary: inheritedSummary(q.data.deployment_defaults, meta),
              }
            : undefined
        }
        onSave={() =>
          save.mutate({
            popover_fields: fields,
            tile_overrides: overrides,
            ...(editingTenant ? { override: !!override } : {}),
          })
        }
        dirty={dirty}
        saving={save.isPending}
        footer={
          <>
            <Button
              variant="outline"
              size="sm"
              disabled={!dirty}
              onClick={() => {
                setFields(q.data.popover_fields)
                setOverrides(q.data.tile_overrides)
              }}
            >
              Reset
            </Button>
            {isGlobal && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setFields(q.data.defaults)}
              >
                Restore defaults
              </Button>
            )}
          </>
        }
      >
        <div className="flex">
          {/* Scopes. A type without its own list inherits the default, so you
              only configure the ones that genuinely differ. */}
          <aside className="w-56 shrink-0 border-r border-border p-3">
            <FieldScopeHeading first>Applies to</FieldScopeHeading>
            {scopeRow(GLOBAL, "All tiles (default)", null, false)}

            {(tileTypes.data?.results.length ?? 0) > 0 && (
              <FieldScopeHeading>Tile types</FieldScopeHeading>
            )}
            {tileTypes.data?.results.map((t) =>
              scopeRow(
                `tt:${t.slug}`,
                t.name,
                { color: t.color, icon: t.icon },
                `tt:${t.slug}` in overrides
              )
            )}

            {(roles.data?.results.length ?? 0) > 0 && (
              <FieldScopeHeading>Device roles</FieldScopeHeading>
            )}
            {roles.data?.results.map((r) =>
              // Roles carry no icon - the badge falls back to a colour chip.
              scopeRow(
                `role:${r.slug}`,
                r.name,
                { color: r.color },
                `role:${r.slug}` in overrides
              )
            )}
          </aside>

          <div className="min-w-0 flex-1 p-4">
            <div className="mb-3 flex items-start justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold">
                  {isGlobal
                    ? "All tiles"
                    : scopeLabel(
                        scope,
                        tileTypes.data?.results,
                        roles.data?.results
                      )}
                </h2>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {isGlobal
                    ? "Fields without a value are not shown."
                    : overriding
                      ? "This type has its own fields."
                      : "This type uses the fields for all tiles."}
                </p>
              </div>
              {!isGlobal &&
                (overriding ? (
                  <Button variant="outline" size="sm" onClick={resetToInherit}>
                    <RotateCcw className="h-3.5 w-3.5" /> Use default
                  </Button>
                ) : (
                  <Button variant="outline" size="sm" onClick={startOverride}>
                    Choose own fields
                  </Button>
                ))}
            </div>

            <FieldListEditor
              value={current}
              onChange={setCurrent}
              editable={overriding}
              meta={meta}
              groups={[
                ...GROUPS,
                ...(cfKeys.length
                  ? [{ title: "Custom fields", keys: cfKeys }]
                  : []),
              ]}
              available={allKeys}
              // Insert in the vocabulary's canonical order, so ticking a field
              // on doesn't scramble the layout you already arranged.
              insert="canonical"
              empty="No fields. Only the name of the tile is shown."
            />
          </div>
        </div>
      </SettingsCard>

      <PanelLayoutsCard />

      <CableLengthsCard />

      <CableWaysCard />
    </div>
  )
}

const LENGTH_KEYS = [
  "cable_slack_pct",
  "cable_service_loop_mm",
  "cable_length_step_mm",
  "cable_standalone_height_mm",
] as const
type LengthKey = (typeof LENGTH_KEYS)[number]

/** How a route on a plan becomes a cable length - this tenant's rules
 * (core.effective_settings.cable_length_rules). */
function CableLengthsCard() {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["tenant-settings"],
    queryFn: () => api<TenantSettings>("/api/tenant-settings/"),
  })
  const [form, setForm] = useState<Record<LengthKey, string> | null>(null)
  useEffect(() => {
    if (q.data)
      setForm(
        Object.fromEntries(
          LENGTH_KEYS.map((k) => [k, String(q.data[k])])
        ) as Record<LengthKey, string>
      )
  }, [q.data])
  const save = useMutation({
    mutationFn: (patch: Partial<TenantSettings>) =>
      api<TenantSettings>("/api/tenant-settings/", {
        method: "PUT",
        body: JSON.stringify(patch),
      }),
    onSuccess: (data) => {
      qc.setQueryData(["tenant-settings"], data)
      qc.invalidateQueries({ queryKey: ["floor-plan-cable-plan"] })
      toast.success("Saved")
    },
    onError: (e) => apiErrorToast(e),
  })
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data || !form) return <Loading />
  const server = q.data
  const dirty = LENGTH_KEYS.some((k) => Number(form[k]) !== server[k])
  const field = (
    key: LengthKey,
    label: string,
    hint: string,
    info: string,
    max: number
  ) => (
    <FormText
      label={label}
      hint={hint}
      info={info}
      type="number"
      min={0}
      max={max}
      value={form[key]}
      onChange={(v) => setForm({ ...form, [key]: v })}
    />
  )
  return (
    <SettingsCard
      title="Cable lengths"
      description="How Danbyte calculates the length of a cable from its route."
      layout="plain"
      onSave={() =>
        save.mutate(
          Object.fromEntries(
            LENGTH_KEYS.map((k) => [k, Number(form[k]) || 0])
          ) as Partial<TenantSettings>
        )
      }
      dirty={dirty}
      saving={save.isPending}
    >
      <div className="grid gap-4 sm:max-w-xl sm:grid-cols-2">
        {field(
          "cable_slack_pct",
          "Extra length",
          "%",
          "Added to every cable, for example for termination.",
          100
        )}
        {field(
          "cable_service_loop_mm",
          "Service loop",
          "mm per end",
          "Extra cable at each end.",
          20000
        )}
        {field(
          "cable_length_step_mm",
          "Round up to",
          "mm",
          "For example 500 gives 1500 or 2000 mm. 0 rounds to whole millimeters.",
          10000
        )}
        {field(
          "cable_standalone_height_mm",
          "Port height without a rack",
          "mm",
          "Height above the floor of the ports of a device that is not in a rack. In a rack, the rack unit gives the height.",
          20000
        )}
      </div>
    </SettingsCard>
  )
}

type CableWaysMode = TenantSettings["cable_ways_mode"]

/** Whether a cable's way through a rack waits to be accepted or is recorded
 * straight away - this tenant's (core.effective_settings.cable_ways_mode). */
function CableWaysCard() {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["tenant-settings"],
    queryFn: () => api<TenantSettings>("/api/tenant-settings/"),
  })
  const [mode, setMode] = useState<CableWaysMode | null>(null)
  useEffect(() => {
    if (q.data) setMode(q.data.cable_ways_mode)
  }, [q.data])
  const save = useMutation({
    mutationFn: (patch: Partial<TenantSettings>) =>
      api<TenantSettings>("/api/tenant-settings/", {
        method: "PUT",
        body: JSON.stringify(patch),
      }),
    onSuccess: (data) => {
      qc.setQueryData(["tenant-settings"], data)
      qc.invalidateQueries({ queryKey: ["cable-ways"] })
      toast.success("Saved")
    },
    onError: (e) => apiErrorToast(e),
  })
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data || !mode) return <Loading />
  return (
    <SettingsCard
      title="Cable routes"
      description="Which rack pathways a cable goes through."
      layout="plain"
      onSave={() => save.mutate({ cable_ways_mode: mode })}
      dirty={mode !== q.data.cable_ways_mode}
      saving={save.isPending}
    >
      <div className="sm:max-w-xs">
        <FormSelect
          label="When Danbyte finds a route"
          info="Suggest: the route counts after someone accepts it. Save: the route is saved when both ends are set, and changed when an end changes. A route you set yourself is never changed."
          value={mode}
          onChange={(v) => setMode(v === "record" ? "record" : "propose")}
          options={[
            { value: "propose", label: "Suggest the route" },
            { value: "record", label: "Save the route" },
          ]}
        />
      </div>
    </SettingsCard>
  )
}

/** What a tenant gets while it inherits: the deployment fields, in order. */
function inheritedSummary(
  defaults: FloorplanPopoverSettings["deployment_defaults"],
  meta: (key: string) => { label: string }
) {
  if (!defaults) return null
  const labels = defaults.popover_fields.map((k) => meta(k).label)
  const types = Object.keys(defaults.tile_overrides).length
  return (
    <span>
      {labels.length ? labels.join(" · ") : "Name only"}
      {types > 0 &&
        `, ${types} type ${types === 1 ? "has" : "have"} own fields`}
    </span>
  )
}

function scopeLabel(
  scope: string,
  tileTypes: FloorTileTypeOption[] | undefined,
  roles: DeviceRole[] | undefined
): string {
  const [kind, slug] = scope.split(":")
  const hit =
    kind === "tt"
      ? tileTypes?.find((t) => t.slug === slug)
      : roles?.find((r) => r.slug === slug)
  return hit?.name ?? slug
}
