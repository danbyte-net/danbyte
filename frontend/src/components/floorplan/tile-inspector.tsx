import { useEffect } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  PanelRight,
  RotateCw,
  Rows3,
  Scaling,
  Trash2,
  Waypoints,
} from "lucide-react"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import type {
  CameraAim,
  DeviceRole,
  FloorPlanLinkKind,
  FloorPlanPlaceable,
  FloorPlanRiserOption,
  FloorPlanTile,
  FloorTileStatus,
  FloorTileTypeOption,
  PowerPanelOption,
} from "@/lib/api"
import { Button } from "@/components/ui/button"
import { ColorPicker } from "@/components/ui/color-picker"
import { Input } from "@/components/ui/input"
import { BarIconButton, BarTip } from "@/components/map-toolbar"
import { DevicePicker } from "@/components/device-picker"
import { DynamicIcon } from "@/components/dynamic-icon"
import {
  Field,
  FormCheckbox,
  FormCombobox,
  FormSelect,
} from "@/components/forms"
import { RackPicker } from "@/components/rack-picker"
import { cn } from "@/lib/utils"
import { isTemp } from "./use-tile-edits"

import { AimFields, FovFields } from "./camera-fields"
import type { EditGesture } from "./camera-fields"
import { CabinetLinkField } from "./cabinet-link-field"
import { tileFill, tileHasFov, tileIsZone } from "./floor-canvas"
import { mountPatch } from "./mounting"
import type { Mounting } from "./mounting"
import { MountingFields } from "./mounting-fields"
import type { MountTarget } from "./mounting-fields"

const STATUS_OPTIONS = [
  { value: "active", label: "Active" },
  { value: "planned", label: "Planned" },
  { value: "reserved", label: "Reserved" },
  { value: "decommissioning", label: "Decommissioning" },
]

const LINK_KIND_OPTIONS = [
  { value: "rack", label: "Rack" },
  { value: "cabinet", label: "Cabinet" },
  { value: "device", label: "Device" },
  { value: "powerpanel", label: "Power panel" },
  { value: "powerfeed", label: "Power feed" },
  { value: "coolingsource", label: "Cooling source" },
  { value: "floorplan", label: "Floor plan (nested)" },
]

/** A rack, a cabinet and a nested plan stand on the floor: linking one
 * takes the tile down. */
const standing = (kind: FloorPlanLinkKind): Partial<FloorPlanTile> =>
  kind === "rack" || kind === "cabinet" || kind === "floorplan"
    ? mountPatch({}, "floor")
    : {}

/** Editor inspector - label / color / status / rotate / link / delete. */
export function TileInspector({
  tile,
  planId,
  siteId,
  cellMm,
  tileTypes,
  roles,
  onChange,
  mountTarget,
  onMounting,
  onRotate,
  onSetFacing,
  free = false,
  overlaps,
  onFit,
  onLineUp,
  onDelete,
  onOpenContents,
  gesture,
  bearing,
  handAim,
}: {
  /** How a view set by hand turns the camera. */
  handAim?: CameraAim | null
  /** The way a camera's lens looks now (plan degrees). */
  bearing?: number
  /** Makes a slider's drag one undo step. */
  gesture?: EditGesture
  tile: FloorPlanTile
  planId: string
  /** The plan's site and cell size - a cabinet link reads both. */
  siteId: string
  cellMm: number
  tileTypes: FloorTileTypeOption[]
  roles: DeviceRole[]
  onChange: (patch: Partial<FloorPlanTile>) => void
  /** What it may hang on. */
  mountTarget: MountTarget
  onMounting: (ids: string[], change: Mounting) => void
  onRotate: () => void
  /** A facing in degrees: a quarter turn, or any whole degree when `free`. */
  onSetFacing: (deg: number) => void
  /** A free plan: the tile turns to any whole degree. */
  free?: boolean
  /** The racks it overlaps at its real size. */
  overlaps?: readonly { id: string; name: string; mm: number }[]
  /** Give the tile its object's real size; absent when it has it, or when
   * the size is not known. */
  onFit?: () => void
  /** Line up the row it stands in; absent when it stands alone. */
  onLineUp?: () => void
  onDelete: () => void
  onOpenContents?: () => void
}) {
  const linkKind = tile.linked?.kind ?? null
  const setLink = (kind: FloorPlanLinkKind | null, id: string | null) => {
    if (!kind || !id) {
      onChange({ link_kind: "", linked: null })
      return
    }
    onChange({
      ...standing(kind),
      ...(tile.linked?.id === id
        ? {}
        : { aim_pan: null, aim_tilt: null, aim_roll: null }),
      link_kind: kind,
      linked: {
        kind,
        id,
        name: tile.linked?.id === id ? tile.linked.name : "",
        route: "",
      },
    })
  }
  // A just-picked rack's or cabinet's name and size, once known: the tile's
  // label falls back to the name before the plan is saved, as it does after.
  useLinkedDetails(tile, planId, (linked) => onChange({ linked }))

  return (
    <aside className="flex w-72 shrink-0 flex-col gap-4 overflow-y-auto border-l border-border p-4">
      <div className="flex items-center justify-between">
        <span className="text-[11px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
          Tile
        </span>
        <span className="num text-[11px] text-muted-foreground">
          ({tile.x},{tile.y}) · {tile.width}×{tile.height}
        </span>
      </div>

      <div className="flex items-center gap-2 text-sm">
        <span
          className="inline-flex h-6 w-6 items-center justify-center rounded"
          style={{
            backgroundColor: `${tileFill(tile)}33`,
            color: tileFill(tile),
          }}
        >
          {tile.tile_type?.icon ? (
            <DynamicIcon name={tile.tile_type.icon} className="h-3.5 w-3.5" />
          ) : (
            <span
              className="h-2.5 w-2.5 rounded-sm"
              style={{ backgroundColor: tileFill(tile) }}
            />
          )}
        </span>
        <span className="font-medium">
          {tile.tile_type?.name ?? tile.role_type?.name}
        </span>
        <BarIconButton
          label="Rotate 90°"
          className="ml-auto"
          onClick={onRotate}
        >
          <RotateCw className="size-3.5" />
        </BarIconButton>
      </div>

      {/* Re-type a placed tile: any tile type (zones stay zones), or a device
        role standing in as a type. Links and geometry are untouched. */}
      <FormCombobox
        label="Type"
        value={
          tile.tile_type
            ? `tt:${tile.tile_type.id}`
            : tile.role_type
              ? `role:${tile.role_type.id}`
              : null
        }
        onChange={(v) => {
          if (!v) return
          const [kind, id] = v.split(":")
          if (kind === "tt") {
            const tt = tileTypes.find((t) => t.id === id)
            if (tt) onChange({ tile_type: tt, role_type: null })
          } else {
            const r = roles.find((x) => x.id === id)
            if (r)
              onChange({
                tile_type: null,
                role_type: {
                  id: r.id,
                  name: r.name,
                  slug: r.slug,
                  color: r.color,
                  is_patch_panel: r.is_patch_panel,
                  has_fov: r.has_fov,
                },
              })
          }
        }}
        options={[
          ...tileTypes
            .filter((tt) => tt.is_zone === !!tile.tile_type?.is_zone)
            .map((tt) => ({ value: `tt:${tt.id}`, label: tt.name })),
          ...(tile.tile_type?.is_zone
            ? []
            : roles.map((r) => ({
                value: `role:${r.id}`,
                label: `${r.name} (role)`,
              }))),
        ]}
        searchPlaceholder="Search types…"
        emptyText="No types."
      />
      {/* Facing is the TILE's own property - build-in-advance tiles need it
          set before any rack is linked, so only zones (no front) skip it. */}
      {!tileIsZone(tile) && (
        <Field label="Front faces" hint="Marked on the tile's front edge">
          <div className="grid grid-cols-4 gap-1">
            {(
              [
                { o: 0 as const, icon: ArrowUp, label: "Up" },
                { o: 90 as const, icon: ArrowRight, label: "Right" },
                { o: 180 as const, icon: ArrowDown, label: "Down" },
                { o: 270 as const, icon: ArrowLeft, label: "Left" },
              ] as const
            ).map(({ o, icon: Icon, label }) => (
              <BarTip key={o} tip={`Front faces ${label.toLowerCase()}`}>
                <Button
                  variant={tile.orientation === o ? "secondary" : "outline"}
                  size="sm"
                  className={cn(
                    "h-8 px-0",
                    tile.orientation === o && "border-primary/50"
                  )}
                  onClick={() => onSetFacing(o)}
                  aria-label={`Front faces ${label.toLowerCase()}`}
                >
                  <Icon className="h-3.5 w-3.5" />
                </Button>
              </BarTip>
            ))}
          </div>
        </Field>
      )}
      {free && (
        <Field label="Rotation" hint="degrees">
          <Input
            type="number"
            min={0}
            max={359}
            step={1}
            value={tile.orientation}
            onChange={(e) => {
              const v = Math.round(Number(e.target.value))
              if (e.target.value !== "" && Number.isFinite(v))
                onSetFacing(((v % 360) + 360) % 360)
            }}
            className="h-8 text-sm"
            aria-label="Rotation"
          />
        </Field>
      )}

      {(!!overlaps?.length || onFit || onLineUp) && (
        <Field label="Size">
          <div className="grid gap-2">
            {overlaps?.map((o) => (
              <p key={o.id} className="flex min-w-0 text-sm">
                <span className="truncate">Overlaps {o.name}</span>
                <span className="whitespace-nowrap">
                  &nbsp;by <span className="num">{o.mm}</span> mm
                </span>
              </p>
            ))}
            {onFit && (
              <Button
                variant="outline"
                size="sm"
                className="w-full"
                onClick={onFit}
              >
                <Scaling className="h-3.5 w-3.5" /> Fit to size
              </Button>
            )}
            {onLineUp && (
              <Button
                variant="outline"
                size="sm"
                className="w-full"
                onClick={onLineUp}
              >
                <Rows3 className="h-3.5 w-3.5" /> Line up row…
              </Button>
            )}
          </div>
        </Field>
      )}

      <Field label="Label" hint="Overrides the linked object's name">
        <Input
          value={tile.label}
          onChange={(e) => onChange({ label: e.target.value })}
          placeholder={tile.linked?.name || "Optional"}
          className="h-8 text-sm"
        />
      </Field>

      <Field label="Color" hint="Overrides the type color">
        <ColorPicker
          value={tile.color}
          onChange={(color) => onChange({ color })}
        />
      </Field>

      <FormSelect
        label="Status"
        value={tile.status || null}
        onChange={(v) => onChange({ status: (v ?? "") as FloorTileStatus })}
        options={STATUS_OPTIONS}
        noneLabel="-"
        placeholder="-"
      />

      <MountingFields
        tiles={[tile]}
        target={mountTarget}
        onChange={onMounting}
      />

      <AimFields
        tile={tile}
        handAim={handAim}
        onChange={onChange}
        gesture={gesture}
      />

      {tileHasFov(tile) && (
        <FovFields
          tile={tile}
          cellMm={cellMm}
          bearing={bearing}
          onChange={onChange}
          gesture={gesture}
        />
      )}

      <div className="grid gap-2">
        <FormSelect
          label="Linked object"
          hint="Drives overlays + deep links"
          value={linkKind}
          onChange={(v) => {
            if (!v) setLink(null, null)
            else if (v !== linkKind)
              onChange({
                ...standing(v as FloorPlanLinkKind),
                link_kind: v as FloorPlanLinkKind,
                linked: null,
              })
          }}
          options={LINK_KIND_OPTIONS}
          noneLabel="Not linked"
          placeholder="Not linked"
        />
        {tile.linked?.hidden ? (
          // Another site's object: nothing to show or pick from here; the
          // kind above relinks or unlinks the tile.
          <p className="text-sm text-muted-foreground">Hidden</p>
        ) : tile.link_kind === "cabinet" ? (
          <CabinetLinkField
            tile={tile}
            siteId={siteId}
            onPick={(id) => setLink("cabinet", id)}
          />
        ) : (
          <LinkTargetPicker
            kind={tile.link_kind || null}
            value={tile.linked?.id ?? null}
            planId={planId}
            roleId={tile.role_type?.id ?? null}
            onPick={(id) => setLink(tile.link_kind || null, id)}
          />
        )}
      </div>

      <RiserFields tile={tile} planId={planId} onChange={onChange} />

      <div className="mt-auto grid gap-2 border-t border-border pt-3">
        {onOpenContents && (
          <Button
            variant="outline"
            size="sm"
            className="w-full"
            onClick={onOpenContents}
          >
            {tile.linked?.kind === "device" ? (
              <Waypoints className="h-3.5 w-3.5" />
            ) : (
              <PanelRight className="h-3.5 w-3.5" />
            )}
            {tile.linked?.kind === "device" ? "Trace" : "Contents & trace"}
          </Button>
        )}
        <Button
          variant="outline"
          size="sm"
          className="w-full text-destructive hover:text-destructive"
          onClick={onDelete}
        >
          <Trash2 className="h-3.5 w-3.5" /> Remove tile
        </Button>
      </div>
    </aside>
  )
}

/** Fill in what a just-picked link doesn't carry yet: a rack's or cabinet's
 * name and its real size. */
function useLinkedDetails(
  tile: FloorPlanTile,
  planId: string,
  onLinked: (linked: NonNullable<FloorPlanTile["linked"]>) => void
) {
  const l = tile.linked
  const wanted =
    l &&
    !l.hidden &&
    l.id &&
    (l.kind === "rack" || l.kind === "cabinet") &&
    l.size_mm === undefined
      ? l
      : null
  const q = useQuery({
    queryKey: ["floor-plan-placeable", planId, "size", wanted?.id],
    queryFn: () =>
      api<{ results: FloorPlanPlaceable[] }>(
        `/api/floor-plans/${planId}/placeable/?ids=${wanted!.id}&kind=${wanted!.kind}`
      ),
    enabled: !!wanted,
    staleTime: 60_000,
  })
  const row = q.data?.results.find((r) => r.id === wanted?.id)
  useEffect(() => {
    if (wanted && row)
      onLinked({
        ...wanted,
        name: wanted.name || row.name,
        size_mm: row.size_mm ?? null,
        reach_mm: row.reach_mm ?? null,
      })
    // Once per answer: the patched link has its size and asks no more.
  }, [row?.id, wanted?.id])
}

/** A riser: cables leave this floor through it, to the riser it pairs
 * with on another floor of the site. */
function RiserFields({
  tile,
  planId,
  onChange,
}: {
  tile: FloorPlanTile
  planId: string
  onChange: (patch: Partial<FloorPlanTile>) => void
}) {
  const options = useQuery({
    queryKey: ["floor-plan-risers", planId],
    queryFn: () =>
      api<{ risers: FloorPlanRiserOption[] }>(
        `/api/floor-plans/${planId}/risers/`
      ),
    enabled: !!tile.riser,
    staleTime: 30_000,
  })
  const pair = tile.riser_pair ?? null
  const free = (options.data?.risers ?? []).filter(
    (r) => !r.pair || r.pair === tile.id || r.id === pair?.id
  )
  return (
    <div className="grid gap-2" data-part="riser">
      <FormCheckbox
        label="Riser"
        checked={!!tile.riser}
        onChange={(v) =>
          onChange(
            v
              ? { riser: true }
              : { riser: false, riser_pair: null, riser_height_mm: null }
          )
        }
        className="items-center text-[13px]"
      />
      {tile.riser &&
        (pair?.hidden ? (
          <Field label="Pairs with">
            <p className="text-sm text-muted-foreground">Hidden</p>
          </Field>
        ) : (
          <FormCombobox
            label="Pairs with"
            value={pair?.id ?? null}
            onChange={(id) => {
              const r = free.find((x) => x.id === id)
              onChange({
                riser_pair: r
                  ? {
                      id: r.id,
                      label: r.label,
                      floor_plan: {
                        id: r.floor_plan.id,
                        name: r.floor_plan.name,
                      },
                    }
                  : null,
              })
            }}
            options={free.map((r) => ({
              value: r.id,
              label: `${r.label} · ${r.floor_plan.name}`,
              group: r.floor_plan.stack || undefined,
            }))}
            noneLabel="Not paired"
            placeholder="Not paired"
            searchPlaceholder="Search risers…"
            emptyText="No risers on other floors."
          />
        ))}
      {tile.riser && !isTemp(tile.id) && <RiserThrough tileId={tile.id} />}
      {tile.riser && (
        <Field label="Height (mm)" hint="Blank: from the floors">
          <Input
            type="number"
            min={0}
            value={tile.riser_height_mm ?? ""}
            onChange={(e) => {
              const v = e.target.value
              onChange({
                riser_height_mm:
                  v === "" ? null : Math.max(0, Math.round(Number(v))),
              })
            }}
            className="h-8 text-sm"
          />
        </Field>
      )}
    </div>
  )
}

/** On a floor plan with aligned floors: the levels a riser runs through.
 * Ticking a level places a riser at the same place there (risers at one
 * place pair on their own); unticking takes it off. Written at once. */
function RiserThrough({ tileId }: { tileId: string }) {
  const qc = useQueryClient()
  const key = ["floor-plan-riser-through", tileId]
  const levels = useQuery({
    queryKey: key,
    queryFn: () =>
      api<{ levels: { id: string; name: string; tile: string | null }[] }>(
        `/api/floor-plan-tiles/${tileId}/through/`
      ),
    staleTime: 30_000,
  })
  const save = useMutation({
    mutationFn: (floors: string[]) =>
      api<{ levels: { id: string; name: string; tile: string | null }[] }>(
        `/api/floor-plan-tiles/${tileId}/through/`,
        { method: "POST", body: JSON.stringify({ floors }) }
      ),
    onSuccess: (data) => {
      qc.setQueryData(key, data)
      void qc.invalidateQueries({ queryKey: ["floor-plan-contents"] })
      void qc.invalidateQueries({ queryKey: ["floor-plan-scene"] })
      void qc.invalidateQueries({ queryKey: ["floor-plan-risers"] })
    },
    onError: (e) => apiErrorToast(e),
  })
  const rows = levels.data?.levels ?? []
  if (!rows.length) return null
  const on = rows.filter((r) => r.tile).map((r) => r.id)
  return (
    <Field label="Through to">
      <div className="grid gap-1">
        {[...rows].reverse().map((r) => (
          <FormCheckbox
            key={r.id}
            label={r.name}
            checked={!!r.tile}
            disabled={save.isPending}
            onChange={(v) =>
              save.mutate(v ? [...on, r.id] : on.filter((x) => x !== r.id))
            }
            className="items-center text-[13px]"
          />
        ))}
      </div>
    </Field>
  )
}

function LinkTargetPicker({
  kind,
  value,
  planId,
  roleId,
  onPick,
}: {
  kind: FloorPlanLinkKind | null
  value: string | null
  planId: string
  /** The tile's device role (role tiles) - devices with it sort first in the
   * picker, and the advanced dialog opens pre-filtered to it. */
  roleId?: string | null
  onPick: (id: string | null) => void
}) {
  const panels = useQuery({
    queryKey: ["power-panels-picker"],
    queryFn: () => apiAll<PowerPanelOption>("/api/power-panels/?picker=1"),
    enabled: kind === "powerpanel",
  })
  const feeds = useQuery({
    queryKey: ["power-feeds-picker"],
    queryFn: () =>
      apiAll<{ id: string; name: string; power_panel: PowerPanelOption }>(
        "/api/power-feeds/"
      ),
    enabled: kind === "powerfeed",
  })
  const sources = useQuery({
    queryKey: ["cooling-sources-picker"],
    queryFn: () =>
      apiAll<{ id: string; name: string }>("/api/cooling-sources/?picker=1"),
    enabled: kind === "coolingsource",
  })
  const plans = useQuery({
    queryKey: ["floor-plans-picker"],
    queryFn: () =>
      apiAll<{ id: string; name: string; stack_name: string | null }>(
        "/api/floor-plans/?picker=1"
      ),
    enabled: kind === "floorplan",
  })

  if (!kind) return null
  if (kind === "rack")
    return <RackPicker label="Rack" value={value} onChange={onPick} />
  if (kind === "device")
    return (
      <DevicePicker
        label="Device"
        value={value}
        onChange={onPick}
        preferQuery={roleId ? `role=${roleId}` : undefined}
        initialFilters={roleId ? { role: roleId } : undefined}
      />
    )
  if (kind === "powerpanel")
    return (
      <FormCombobox
        label="Power panel"
        value={value}
        onChange={onPick}
        options={(panels.data?.results ?? []).map((p) => ({
          value: p.id,
          label: p.name,
        }))}
        placeholder="Select a panel…"
        searchPlaceholder="Search panels…"
        emptyText="No power panels."
      />
    )
  if (kind === "powerfeed")
    return (
      <FormCombobox
        label="Power feed"
        value={value}
        onChange={onPick}
        options={(feeds.data?.results ?? []).map((f) => ({
          value: f.id,
          label: `${f.name} (${f.power_panel.name})`,
        }))}
        placeholder="Select a feed…"
        searchPlaceholder="Search feeds…"
        emptyText="No power feeds."
      />
    )
  if (kind === "coolingsource")
    return (
      <FormCombobox
        label="Cooling source"
        value={value}
        onChange={onPick}
        options={(sources.data?.results ?? []).map((s) => ({
          value: s.id,
          label: s.name,
        }))}
        placeholder="Select a source…"
        searchPlaceholder="Search sources…"
        emptyText="No cooling sources."
      />
    )
  return (
    <FormCombobox
      label="Floor plan"
      value={value}
      onChange={onPick}
      options={(plans.data?.results ?? [])
        .filter((p) => p.id !== planId)
        .map((p) => ({
          value: p.id,
          label:
            p.stack_name && p.stack_name !== p.name
              ? `${p.stack_name} · ${p.name}`
              : p.name,
        }))}
      placeholder="Select a plan…"
      searchPlaceholder="Search plans…"
      emptyText="No other floor plans."
    />
  )
}
