import { useEffect, useState } from "react"
import type { ReactNode } from "react"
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
import {
  LevelChoice,
  LevelMark,
  OwnSettings,
  OwnSwitch,
  useCardLevel,
} from "@/components/settings/levels"
import { useSettingsScopes } from "@/components/settings/use-settings-scopes"
import { Button } from "@/components/ui/button"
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
  const { canManage, isLoading } = useMe()
  if (isLoading) return <Loading />
  if (!canManage)
    return (
      <p className="text-sm text-muted-foreground">
        Only administrators can open this page.
      </p>
    )
  return (
    <div className="space-y-6">
      <SettingsHeader title="Floor plans" />
      <TilePopoverCard />
      <PanelLayoutsCard />
      <CableLengthsCard />
      <CableWaysCard />
    </div>
  )
}

/** What shows when somebody points at a tile, for all tenants or this one. */
export function TilePopoverCard() {
  const held = useSettingsScopes()
  const own = useQuery({
    queryKey: ["tenant-floorplan-popover"],
    queryFn: () =>
      api<FloorplanPopoverSettings>("/api/tenant-settings/floorplan-popover/"),
    enabled: held.tenant,
  })
  const { levels, level, setLevel } = useCardLevel(
    "Tile pop-up",
    ["deployment", "tenant"],
    held.tenant ? own.data?.override : false
  )
  if (own.isError) return <QueryError error={own.error} />
  if (!level || level === "site") return <Loading />
  return (
    <TilePopover
      key={level}
      layer={level}
      aside={
        levels.length > 1 ? (
          <LevelChoice levels={levels} value={level} onChange={setLevel} />
        ) : (
          <LevelMark level={level} />
        )
      }
    />
  )
}

function TilePopover({
  layer,
  aside,
}: {
  layer: "tenant" | "deployment"
  aside: ReactNode
}) {
  const qc = useQueryClient()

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
  const [own, setFields] = useState<string[] | null>(null)
  const [ownOverrides, setOverrides] = useState<Record<
    string,
    string[]
  > | null>(null)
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
      void qc.invalidateQueries({ queryKey: ["tenant-floorplan-popover"] })
      void qc.invalidateQueries({ queryKey: ["deployment-own-values"] })
      toast.success("Saved")
    },
    onError: (e) => apiErrorToast(e),
  })

  if (q.isError) return <QueryError error={q.error} />
  if (!q.data || own === null || ownOverrides === null) return <Loading />

  // When this tenant inherits, the whole editor is a read-only preview of what
  // it's inheriting.
  const inheriting = editingTenant && override === false
  const defaults = q.data.deployment_defaults
  const fields = (inheriting && defaults?.popover_fields) || own
  const overrides = (inheriting && defaults?.tile_overrides) || ownOverrides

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

  const changed = (now: unknown, key: "popover_fields" | "tile_overrides") =>
    JSON.stringify(now) !== JSON.stringify(q.data[key])
  const starts = !!override && !q.data.override
  const dirty =
    override !== (q.data.override ?? null) ||
    (!inheriting &&
      (changed(fields, "popover_fields") ||
        changed(overrides, "tile_overrides")))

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
    <SettingsCard
      title="Tile pop-up"
      description="What you see when you point at a tile."
      layout="flush"
      aside={aside}
      locked={inheriting}
      bar={
        editingTenant ? (
          <OwnSwitch
            level="tenant"
            own={!!override}
            onChange={(next) => {
              setOverride(next)
              // Own fields start as what the tenant has until now.
              if (next && defaults) {
                setFields(defaults.popover_fields)
                setOverrides(defaults.tile_overrides)
              }
            }}
          />
        ) : (
          <OwnSettings group="floorplan_popover" />
        )
      }
      onSave={() =>
        save.mutate({
          // Only what changed. Back to the default leaves the fields the
          // tenant had; its own are sent whole when they begin.
          ...(!inheriting && (starts || changed(fields, "popover_fields"))
            ? { popover_fields: fields }
            : {}),
          ...(!inheriting && (starts || changed(overrides, "tile_overrides"))
            ? { tile_overrides: overrides }
            : {}),
          ...(editingTenant && override !== q.data.override
            ? { override: !!override }
            : {}),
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
              setOverride(q.data.override ?? null)
            }}
          >
            Reset
          </Button>
          {isGlobal && !inheriting && (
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
