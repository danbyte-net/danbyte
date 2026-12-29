import { useCallback, useEffect, useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"

import { LEGEND_PILL } from "@/components/map-legend"
import { StatusBadge } from "@/components/status-badge"
import { type Status } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import {
  AIRFLOW_HEX,
  bayHex,
  legendSignature,
  mergeLegend,
  PORT_NEUTRAL,
  SPEED_TIERS,
  speedTier,
  type LegendContent,
} from "@/lib/faceplate-colors"
import { cn } from "@/lib/utils"

/** The "idle" swatch's outline: a free cage drawn in a capable type's tier,
 * keyed with the 100G tier's hue. */
const IDLE_TIER_HEX = speedTier(100_000).hex

// ─── who tells the legend what's on screen ───────────────────────────────────
// A legend must key the pixels, and only the renderer knows which markers
// resolved to something. So the renderers REPORT what they drew and the legend
// keys that - rather than the legend re-deriving it from the device (which is
// how you end up advertising 400G under a shelf of disk bays).

/** A panel reports its content under a stable key; `null` on unmount. */
export type LegendReporter = (
  key: string,
  content: LegendContent | null
) => void

/**
 * Collect what the panels below/around this legend actually draw. Several
 * panels can report (stack members, every rack in a 3D room) and the legend
 * shows their union.
 */
export function useLegendCollector(): {
  content: LegendContent
  report: LegendReporter
} {
  const [parts, setParts] = useState<Record<string, LegendContent>>({})
  const report = useCallback<LegendReporter>((key, content) => {
    setParts((prev) => {
      if (content === null) {
        if (!(key in prev)) return prev
        const next = { ...prev }
        delete next[key]
        return next
      }
      // Compared BY VALUE, never by identity. Identity would make this loop
      // (report → setState → render → new object → report) the moment a caller
      // handed a renderer an array it rebuilt each render - which is most
      // callers, and froze the device page once.
      const cur = prev[key]
      if (cur && legendSignature(cur) === legendSignature(content)) return prev
      return { ...prev, [key]: content }
    })
  }, [])
  const content = useMemo(() => mergeLegend(Object.values(parts)), [parts])
  return { content, report }
}

/**
 * The renderer side of the collector: publish `content` while mounted, retract
 * it on unmount.
 *
 * Keyed on the content's VALUE, so an unmemoized (or imperfectly memoized)
 * `content` costs a signature comparison rather than an infinite loop. Callers
 * should still memoize - this is the floor, not the goal.
 */
export function useReportLegend(
  report: LegendReporter | undefined,
  key: string,
  content: LegendContent
) {
  const sig = legendSignature(content)
  useEffect(() => {
    if (!report) return
    report(key, content)
    return () => report(key, null)
    // `content` is deliberately not a dep: it is 1:1 with `sig`, so a closure
    // held across an identity-only change reports the same thing.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [report, key, sig])
}

/**
 * The port speed legend, drawn as a compact COLORBAR (like a map scale), not a
 * wall of labelled chips: one segmented ramp <100M→400G+ with the tier labels
 * under their segments, plus a short neutral row (free/disabled/down). Reads
 * in a glance, stays out of the way. Used identically under the 2D faceplate
 * and in the 3D room HUD so the two views can't teach different colours.
 */
export function SpeedScale({
  className,
  live,
  extras,
}: {
  className?: string
  /** Include the live-SNMP down/admin-down swatches. */
  live?: boolean
  /** Extra swatches appended INTO the single key row (e.g. trunk / live
   * dots), so callers never stack a second wrapping line. */
  extras?: React.ReactNode
}) {
  // The ramp is STATIC - always every tier, always the same width per
  // segment (wide enough for eleven labels, "<100M" the longest). It was briefly filtered to only the tiers on screen, which sounds
  // right and looks wrong: the segments are `flex-1` inside a fixed width, so
  // a two-speed panel rendered two 144px slabs. A colour ramp is a scale, and a
  // scale you can't compare between pages isn't one. Filtering belongs to the
  // HARDWARE key below, where the entries are chips and shrinking the list is
  // just a shorter list. Each segment is named by the label under it.
  return (
    <div className={cn("grid w-fit gap-1.5", className)}>
      <div className="flex h-2 w-88 gap-px overflow-hidden rounded-full">
        {SPEED_TIERS.map((t) => (
          <span
            key={t.label}
            className="h-full flex-1"
            style={{ backgroundColor: t.hex }}
          />
        ))}
      </div>
      <div className="num flex w-88 text-[9px] leading-none text-muted-foreground">
        {SPEED_TIERS.map((t) => (
          <span key={t.label} className="flex-1 text-center">
            {t.label}
          </span>
        ))}
      </div>
      <div className="mt-0.5 flex w-88 flex-nowrap items-center gap-x-3 overflow-hidden text-[10px] leading-none whitespace-nowrap text-muted-foreground">
        <span className="inline-flex items-center gap-1">
          <span
            className="h-2 w-2 rounded-[3px] border"
            style={{ borderColor: `${IDLE_TIER_HEX}66` }}
          />
          idle
        </span>
        <Swatch hex={PORT_NEUTRAL.cabled} label="cabled, no speed" />
        <Swatch hex={PORT_NEUTRAL.disabled} label="off" dashed />
        {live && <Swatch hex={PORT_NEUTRAL.down} label="down" />}
        {extras}
      </div>
    </div>
  )
}

/**
 * Key for HARDWARE markers (disk bays etc.), coloured by their part's
 * lifecycle status. Colours come from the tenant's own Status catalog, so the
 * legend can never disagree with the badges. Rendered only when the faceplate
 * actually carries hardware markers.
 */
export function HardwareStatusKey({
  className,
  statusIds,
}: {
  className?: string
  /** Status ids actually drawn on this panel. Omit for the whole catalog; pass
   * an empty set and nothing renders. A panel showing Active and Empty disks
   * shouldn't also claim Planned, Failed and Spare. */
  statusIds?: Set<string>
}) {
  const statuses = useQuery({
    queryKey: ["statuses", "inventoryitem"],
    queryFn: () =>
      apiAll<Status>("/api/statuses/?available_to=inventoryitem&picker=1"),
    staleTime: 5 * 60_000,
  })
  const rows = (statuses.data?.results ?? [])
    .filter((s) => !statusIds || statusIds.has(s.id))
    .slice(0, 6)
  if (rows.length === 0) return null
  // A status is its pill, here as everywhere - never a swatch beside a name.
  return (
    <div
      className={cn(
        "flex flex-wrap items-center gap-1 text-[10px] leading-none text-muted-foreground",
        className
      )}
    >
      <span className="mr-2 text-muted-foreground/70">Hardware</span>
      {rows.map((s) => (
        <StatusBadge key={s.id} status={s} className={LEGEND_PILL} />
      ))}
    </div>
  )
}

/**
 * Key for MODULE-BAY markers, which read occupancy rather than speed or
 * health. Shown only for the occupancies actually drawn: a device type (no
 * modules, ever) keys "empty" alone, and a fully-populated chassis keys
 * "installed" alone.
 */
export function ModuleBayKey({
  className,
  bays,
}: {
  className?: string
  /** Occupancies on this panel - "installed" / "empty". Empty set → nothing. */
  bays: Set<string>
}) {
  if (bays.size === 0) return null
  return (
    <div
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] leading-none text-muted-foreground",
        className
      )}
    >
      <span className="text-muted-foreground/70">Module bays</span>
      {bays.has("installed") && <Swatch hex={bayHex(true)} label="installed" />}
      {/* Outlined, because that is exactly how an empty bay is drawn - the
          dashed swatch means "not on this device", which is a different thing. */}
      {bays.has("empty") && (
        <Swatch hex={bayHex(false)} label="empty" outline />
      )}
    </div>
  )
}

/**
 * Key for the 3D room's airflow cones. Renders only what the glyph layer
 * actually drew (both chips on a mixed-airflow room, one on a uniform one),
 * from the same hexes the cones use - the key can't disagree with the pixels.
 */
export function AirflowKey({
  className,
  airflow,
}: {
  className?: string
  /** Kinds drawn - "intake" / "exhaust". Empty set → nothing. */
  airflow: Set<string>
}) {
  if (airflow.size === 0) return null
  return (
    <div
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] leading-none text-muted-foreground",
        className
      )}
    >
      <span className="text-muted-foreground/70">Airflow</span>
      {airflow.has("intake") && (
        <Swatch hex={AIRFLOW_HEX.intake} label="intake" />
      )}
      {airflow.has("exhaust") && (
        <Swatch hex={AIRFLOW_HEX.exhaust} label="exhaust" />
      )}
    </div>
  )
}

function Swatch({
  hex,
  label,
  dim,
  dashed,
  outline,
}: {
  hex: string
  label: string
  dim?: boolean
  /** Dashed border, no fill - the "absent / not here" reading. */
  dashed?: boolean
  /** Solid border, no fill - the "present but unlit" reading (idle port, empty
   * bay), matching how those are actually drawn on a panel. */
  outline?: boolean
}) {
  const hollow = dashed || outline
  return (
    <span className="inline-flex items-center gap-1">
      <span
        className={cn(
          "h-2 w-2 rounded-[3px]",
          hollow && "border",
          dashed && "border-dashed"
        )}
        style={{
          backgroundColor: hollow ? "transparent" : hex,
          borderColor: hollow ? hex : undefined,
          opacity: dim ? 0.55 : 0.9,
        }}
      />
      {label}
    </span>
  )
}
