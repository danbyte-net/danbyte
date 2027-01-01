import { useState } from "react"
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp } from "lucide-react"

import type { FloorPlanTile, FloorTileMount } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Field, FormCombobox } from "@/components/forms"
import { BarTip } from "@/components/map-toolbar"
import { cn } from "@/lib/utils"

import {
  MOUNT_LABEL,
  WALL_HEIGHT_MM,
  anchorHeightMm,
  canMount,
  deviceHeightMm,
  hasPole,
  isMounted,
  nearestOn,
  traySideDeg,
} from "./mounting"
import type { MountPlan, MountTray, Mounting } from "./mounting"

const MOUNTS: FloorTileMount[] = ["floor", "wall", "ceiling", "tray"]

const ARROWS = [
  { icon: ArrowUp, word: "up" },
  { icon: ArrowRight, word: "right" },
  { icon: ArrowDown, word: "down" },
  { icon: ArrowLeft, word: "left" },
]

/** One value when all tiles share it; undefined when they differ. */
function common<T>(
  tiles: readonly FloorPlanTile[],
  get: (t: FloorPlanTile) => T
): T | undefined {
  const first = get(tiles[0])
  return tiles.every((t) => get(t) === first) ? first : undefined
}

/** Refusals of the mounting's fields, by the name the server gives them. */
export type MountErrors = Partial<
  Record<
    | "mount"
    | "mount_height_mm"
    | "mount_drop_mm"
    | "mount_tray_id"
    | "mount_side"
    | "mount_tilt",
    string
  >
>

/** What to mount on, as the panel and the selection bar offer it. */
export interface MountTarget extends MountPlan {
  trays: readonly (MountTray & { name: string })[]
}

/** A tray to pick. */
export interface TrayChoice {
  id: string
  name: string
  /** Its floor plan, said when the list has trays of several. */
  plan?: string
  /** The room or location it does not run through. */
  outside?: string
}

/**
 * How one tile, or several at once, are mounted: the four ways, then only
 * the fields the chosen way has. A field the tiles differ in is empty and
 * says so; typing in it sets all of them.
 */
export function MountingFields({
  tiles: all,
  target,
  onChange,
  trayChoices,
  errors = {},
  disabled,
}: {
  tiles: readonly FloorPlanTile[]
  target: MountTarget
  onChange: (ids: string[], change: Mounting) => void
  /** The trays offered; without it all of the plan's. */
  trayChoices?: readonly TrayChoice[]
  errors?: MountErrors
  /** To read only. */
  disabled?: boolean
}) {
  const tiles = all.filter(canMount)
  if (!tiles.length) return null
  const ids = tiles.map((t) => t.id)
  const set = (change: Mounting) => onChange(ids, change)
  const mount = common(tiles, (t) => t.mount ?? "floor")
  const side = common(tiles, (t) => t.mount_side ?? "under")
  const tray = common(tiles, (t) => t.mount_tray ?? null)
  const first = tiles[0]
  const centre: [number, number] = [
    first.x + first.width / 2,
    first.y + first.height / 2,
  ]
  const trays = nearestFirst(target.trays, centre)
  const height = common(tiles, (t) => deviceHeightMm(t, target))
  // The longest pole that still ends above the floor.
  const longest = Math.min(
    ...tiles.map((t) => Math.max(0, anchorHeightMm(t, target) ?? 0))
  )
  const on = trays.find((t) => t.id === tray)
  const deg = on ? traySideDeg(on, centre) : null

  return (
    <fieldset
      className="grid min-w-0 gap-2.5"
      data-part="mounting"
      disabled={disabled}
    >
      <MountButtons
        value={mount}
        onChange={(m) => set({ mount: m })}
        noTray={!trays.length}
        error={errors.mount}
      />
      {mount === "tray" && (
        <>
          <TrayField
            // Another room starts its list afresh.
            key={trayChoices?.find((t) => t.outside)?.outside ?? ""}
            choices={trayChoices ?? trays}
            value={tray}
            onChange={(id) => set({ mount_tray: id })}
            error={errors.mount_tray_id}
          />
          <Field label="Side" error={errors.mount_side}>
            <div className="grid grid-cols-3 gap-1">
              <SideButton
                active={side === "under"}
                tip="Under the tray"
                onClick={() => set({ mount_side: "under" })}
              >
                Under
              </SideButton>
              {(["left", "right"] as const).map((s) => {
                const to = deg ? ARROWS[Math.round(deg[s] / 90) % 4] : null
                const Icon = to?.icon
                return (
                  <SideButton
                    key={s}
                    active={side === s}
                    tip={
                      to ? `On the side facing ${to.word}` : `On the ${s} side`
                    }
                    onClick={() => set({ mount_side: s, mount_drop_mm: null })}
                  >
                    {Icon ? <Icon className="h-3.5 w-3.5" /> : s}
                  </SideButton>
                )
              })}
            </div>
          </Field>
        </>
      )}
      {mount && mount !== "floor" && (
        <div className="grid grid-cols-2 gap-2">
          {mount === "wall" && (
            <MmField
              label="Height (mm)"
              error={errors.mount_height_mm}
              value={common(tiles, (t) => t.mount_height_mm ?? null)}
              max={target.ceilingMm}
              placeholder={String(Math.min(WALL_HEIGHT_MM, target.ceilingMm))}
              onChange={(v) => set({ mount_height_mm: v })}
            />
          )}
          {tiles.every(hasPole) && (
            <>
              <MmField
                label="Drop (mm)"
                error={errors.mount_drop_mm}
                value={common(tiles, (t) => t.mount_drop_mm ?? null)}
                max={longest}
                placeholder="0"
                onChange={(v) => set({ mount_drop_mm: v || null })}
              />
              <Field label="Above the floor">
                <p className="num flex h-8 items-center text-sm text-muted-foreground">
                  {height === undefined ? "Several" : `${height} mm`}
                </p>
              </Field>
            </>
          )}
          {mount === "tray" && !tiles.every(hasPole) && (
            <Field label="Above the floor">
              <p className="num flex h-8 items-center text-sm text-muted-foreground">
                {height === undefined ? "Several" : `${height} mm`}
              </p>
            </Field>
          )}
          {tiles.every(isMounted) && (
            <MmField
              label="Tilt (°)"
              error={errors.mount_tilt}
              value={common(tiles, (t) => t.mount_tilt ?? 0)}
              max={90}
              placeholder="0"
              onChange={(v) => set({ mount_tilt: v ?? 0 })}
            />
          )}
        </div>
      )}
    </fieldset>
  )
}

/** The trays a device can hang on, the one nearest the point first. */
export function nearestFirst<T extends MountTray>(
  trays: readonly T[],
  p: [number, number]
): T[] {
  return trays
    .filter((t) => t.level !== "underfloor")
    .map((t) => ({ t, d: nearestOn(t.points, p)?.d ?? Infinity }))
    .sort((a, b) => a.d - b.d)
    .map(({ t }) => t)
}

/** The tray picker. Trays outside the room or location are left out until
 * asked for; the one picked always stays. */
function TrayField({
  choices,
  value,
  onChange,
  error,
}: {
  choices: readonly TrayChoice[]
  /** Undefined: the tiles differ. */
  value: string | null | undefined
  onChange: (id: string) => void
  error?: string
}) {
  const [all, setAll] = useState(false)
  const picked = choices.find((t) => t.id === value)
  const outside = choices.filter((t) => t.outside)
  const inside = choices.filter((t) => !t.outside)
  const cut = !all && outside.length > 0
  const offered = cut
    ? choices.filter((t) => !t.outside || t === picked)
    : choices
  const none =
    outside.length && !inside.length ? `No trays in ${outside[0].outside}.` : ""
  const plans = new Set(choices.map((t) => t.plan)).size > 1
  return (
    <div className="grid gap-1.5">
      <FormCombobox
        label="Tray"
        value={value ?? null}
        onChange={(id) => id && onChange(id)}
        options={offered.map((t) => ({
          value: t.id,
          label: t.name,
          detail: t.plan,
        }))}
        placeholder={value === undefined ? "Several" : "Pick a tray"}
        searchPlaceholder="Search trays…"
        emptyText={none || "No trays."}
        listFooter={
          cut && (
            <>
              {none && offered.length > 0 && (
                <p className="px-2 py-1 text-xs text-muted-foreground">
                  {none}
                </p>
              )}
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-7 w-full justify-start px-2 text-xs text-muted-foreground"
                onClick={() => setAll(true)}
              >
                {plans
                  ? "Show all trays on these plans"
                  : "Show all trays on this plan"}
              </Button>
            </>
          )
        }
        error={error}
      />
      {(none || picked?.outside) && (
        <p className="text-xs text-muted-foreground">
          {none || `${picked!.name} is not in ${picked!.outside}.`}
        </p>
      )}
    </div>
  )
}

/** The four ways to mount. `value` undefined: the tiles differ. */
export function MountButtons({
  value,
  onChange,
  noTray,
  error,
}: {
  value: FloorTileMount | undefined
  onChange: (mount: FloorTileMount) => void
  /** The plan has no tray to mount on. */
  noTray: boolean
  error?: string
}) {
  return (
    <Field label="Mounting" error={error}>
      <div className="grid grid-cols-4 gap-1">
        {MOUNTS.map((m) => (
          <Button
            key={m}
            type="button"
            variant={value === m ? "secondary" : "outline"}
            size="sm"
            className={cn(
              "h-8 px-0 text-xs",
              value === m && "border-primary/50"
            )}
            aria-pressed={value === m}
            disabled={m === "tray" && noTray}
            onClick={() => value !== m && onChange(m)}
          >
            {MOUNT_LABEL[m]}
          </Button>
        ))}
      </div>
    </Field>
  )
}

function SideButton({
  active,
  tip,
  onClick,
  children,
}: {
  active: boolean
  tip: string
  onClick: () => void
  children: React.ReactNode
}) {
  return (
    <BarTip tip={tip}>
      <Button
        type="button"
        variant={active ? "secondary" : "outline"}
        size="sm"
        className={cn("h-8 px-0 text-xs", active && "border-primary/50")}
        aria-label={tip}
        aria-pressed={active}
        onClick={onClick}
      >
        {children}
      </Button>
    </BarTip>
  )
}

/** A whole number from 0 to `max`; empty is null. `value` undefined: the
 * tiles differ. */
function MmField({
  label,
  value,
  max,
  placeholder,
  error,
  onChange,
}: {
  label: string
  value: number | null | undefined
  max: number
  placeholder: string
  error?: string
  onChange: (v: number | null) => void
}) {
  return (
    <Field label={label} error={error}>
      <Input
        type="number"
        inputMode="numeric"
        min={0}
        max={max}
        value={value || (value === 0 && placeholder !== "0") ? value : ""}
        placeholder={value === undefined ? "Several" : placeholder}
        aria-label={label}
        className="num h-8 text-sm"
        onChange={(e) => {
          if (e.target.value === "") {
            onChange(null)
            return
          }
          const v = Math.round(Number(e.target.value))
          if (Number.isFinite(v)) onChange(Math.max(0, Math.min(max, v)))
        }}
      />
    </Field>
  )
}
