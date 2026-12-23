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
  status: { label: "Status", hint: "Planned / reserved / active / …" },
  linked: {
    label: "Linked object",
    hint: "A link to the object it represents",
  },
  position: { label: "Position", hint: "Grid X, Y" },
  size: { label: "Size", hint: "Footprint in cells" },
  orientation: { label: "Orientation", hint: "Rotation in degrees" },
  color: { label: "Color", hint: "The tile's paint color" },
  fov: { label: "Coverage", hint: "Camera FOV / PTZ reach" },
  plan: { label: "Plan", hint: "Which floor plan it's on" },
  created: { label: "Created", hint: "When the tile was placed" },
  updated: { label: "Updated", hint: "When the tile last changed" },
  utilization: {
    label: "Utilization",
    hint: "Racks: used U + a bar · cabinets: devices, rails",
  },
  power: { label: "Power", hint: "Racks: demand vs supply" },
  cooling: { label: "Cooling", hint: "Racks: heat vs cooling capacity" },
  ports: { label: "Ports", hint: "Racks: ports and panel ports in use" },
  weight: { label: "Weight", hint: "Racks: total vs maximum load" },
  device_count: {
    label: "Device count",
    hint: "Racks and cabinets: devices in it",
  },
  rail_count: { label: "Rails", hint: "Cabinets: DIN rails on the plate" },
  check: { label: "Monitoring", hint: "Live up / degraded / down" },
  linked_status: {
    label: "Object status",
    hint: "The rack/device's own status",
  },
  linked_role: { label: "Object role", hint: "The rack/device's role" },
  linked_site: { label: "Site", hint: "The object's site" },
  linked_description: {
    label: "Description",
    hint: "The object's description",
  },
  linked_tags: { label: "Tags", hint: "The object's tags" },
  linked_numid: { label: "Object ID", hint: "The human-readable #id" },
  linked_primary_ip: { label: "Primary IP", hint: "Devices only" },
  linked_serial: { label: "Serial", hint: "Devices only" },
  linked_asset_tag: { label: "Asset tag", hint: "Devices only" },
  faceplate: {
    label: "Faceplate",
    hint: "Devices only - the front/rear panel",
  },
}

/** Groups for the "add a field" picker, so 25+ keys stay navigable. */
const GROUPS: { title: string; keys: string[] }[] = [
  {
    title: "The tile",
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
    title: "Live state",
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
    title: "The linked rack / device",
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
    "Tile popover",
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
      title="Tile popover"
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
      saveLabel="Save"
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
                  ? "Shown in this order. A field with nothing to say for a tile is skipped automatically."
                  : overriding
                    ? "This type shows its own fields instead of the default."
                    : "Inherits the default. Override only if this type needs different fields."}
              </p>
            </div>
            {!isGlobal &&
              (overriding ? (
                <Button variant="outline" size="sm" onClick={resetToInherit}>
                  <RotateCcw className="h-3.5 w-3.5" /> Inherit
                </Button>
              ) : (
                <Button variant="outline" size="sm" onClick={startOverride}>
                  Override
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
            empty="No fields - the popover shows just the tile's name."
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
      toast.success("Cable lengths saved")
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
      description="How a cable's route on a plan becomes its length."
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
      saveLabel="Save cable lengths"
    >
      <div className="grid gap-4 sm:max-w-xl sm:grid-cols-2">
        {field(
          "cable_slack_pct",
          "Slack",
          "%",
          "Added to the route for dressing and termination.",
          100
        )}
        {field(
          "cable_service_loop_mm",
          "Service loop",
          "mm per end",
          "Left coiled at each end.",
          20000
        )}
        {field(
          "cable_length_step_mm",
          "Round up to",
          "mm",
          "Lengths round up to a multiple of this. 0 rounds to the millimetre.",
          10000
        )}
        {field(
          "cable_standalone_height_mm",
          "Standalone port height",
          "mm",
          "Where the ports of a device on its own tile, or in a cabinet, sit above the floor. A racked device's come from its rack unit.",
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
      toast.success("Cable ways saved")
    },
    onError: (e) => apiErrorToast(e),
  })
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data || !mode) return <Loading />
  return (
    <SettingsCard
      title="Cable ways"
      description="A cable's way through the pathways of its racks."
      layout="plain"
      onSave={() => save.mutate({ cable_ways_mode: mode })}
      dirty={mode !== q.data.cable_ways_mode}
      saving={save.isPending}
      saveLabel="Save cable ways"
    >
      <div className="sm:max-w-xs">
        <FormSelect
          label="Cable ways"
          info="Propose: a worked-out way shows on the cable until someone accepts it, and counts only then. Record automatically: it is recorded when the cable's ends are set, and replaced when they change. A way someone set by hand is never replaced."
          value={mode}
          onChange={(v) => setMode(v === "record" ? "record" : "propose")}
          options={[
            { value: "propose", label: "Propose" },
            { value: "record", label: "Record automatically" },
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
