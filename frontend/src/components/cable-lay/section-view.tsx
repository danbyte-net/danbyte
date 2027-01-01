import { memo, useEffect, useMemo, useRef, useState } from "react"

import { Badge } from "@/components/ui/badge"
import { useContentWidth } from "@/lib/use-content-width"
import { cn } from "@/lib/utils"

import { bundleTarget, cableTarget, sectionAt } from "./places"
import type { BundleTarget, CableFace, CableTarget, Section } from "./places"

/** Room beside the drawing (px), and over it for the grips. */
const SIDE_PX = 24
const GRIP_PX = 18
const FLOOR_PX = 6
/** The drawing is no higher than this, for a narrow tray (px). */
const MOST_PX = 210
/** A pile over the side is drawn this far (part of the side). */
const OVER = 0.3
/** A press that moves less than this is a click (px). */
const CLICK_PX = 4

type Drag =
  | { kind: "border"; i: number; step: string }
  | { kind: "cable"; id: string; x: number; y: number; moved: boolean }
  | {
      kind: "bundle"
      section: string
      bundle: number
      x: number
      y: number
      moved: boolean
    }

interface Ghost {
  ids: ReadonlySet<string>
  dx: number
  dy: number
  target: CableTarget | null
  bundle: BundleTarget | null
}

const none: ReadonlySet<string> = new Set()

/**
 * Cables seen from the end of what carries them, to scale, with its
 * sections side by side. Press a section to choose it, drag the border
 * between two, press cables to pick them, drag them or a whole bundle (by
 * its strap) to another section. It draws and reports; the owner decides
 * what an edit does and hands the new places back.
 */
export function SectionView({
  label,
  caption,
  width,
  height,
  sections,
  faces,
  current,
  picked,
  hot,
  readOnly = false,
  apart = false,
  unnamed = false,
  onPress,
  onCurrent,
  onPick,
  onHot,
  onBorder,
  onDropCables,
  onDropBundle,
}: {
  label: string
  /** Under a section's name; how full it is unless given. */
  caption?: (section: Section) => string
  width: number
  height: number
  sections: readonly Section[]
  faces: ReadonlyMap<string, CableFace>
  current: string | null
  picked: ReadonlySet<string>
  /** The cable under the pointer, here or elsewhere. */
  hot: string | null
  readOnly?: boolean
  /** The sections stand by themselves, like the gaps between fingers: each
   * has its own outline. */
  apart?: boolean
  /** They are too narrow for their names. */
  unnamed?: boolean
  /** With `readOnly`: a cable is pressed, to go to it. */
  onPress?: (cable: string) => void
  onCurrent: (section: string) => void
  onPick: (ids: ReadonlySet<string>) => void
  /** A cable, or the bundle of this number in a section. */
  onHot: (
    cable: string | null,
    bundle?: { section: string; bundle: number }
  ) => void
  /** The border left of section `i`: the one before it is to be `want` mm.
   * `step` is the same for one drag. Left out, the borders are fixed. */
  onBorder?: (i: number, want: number, step: string) => void
  onDropCables: (cables: string[], to: CableTarget) => void
  onDropBundle?: (
    from: { section: string; bundle: number },
    to: BundleTarget
  ) => void
}) {
  const [box, setBox] = useState<HTMLDivElement | null>(null)
  const room = useContentWidth(box) || 800
  const scale = Math.min((room - 2 * SIDE_PX) / width, MOST_PX / height)
  const wide = width * scale
  const left = (room - wide) / 2
  // Room over the side for a pile that needs it.
  const pile = Math.max(
    ...sections.flatMap((s) => s.cables.map((c) => c.y + c.r)),
    height
  )
  const top = GRIP_PX + 4 + Math.min(pile - height, height * OVER) * scale
  const floor = top + height * scale
  const high = floor + FLOOR_PX

  const svg = useRef<SVGSVGElement>(null)
  const drag = useRef<Drag | null>(null)
  const steps = useRef(0)
  const over = useRef("")
  const [ghost, setGhost] = useState<Ghost | null>(null)
  const [grip, setGrip] = useState<number | null>(null)

  /** The pointer in mm, from the left side and up from the floor. */
  const mm = (e: { clientX: number; clientY: number }): [number, number] => {
    const r = (svg.current as SVGSVGElement).getBoundingClientRect()
    return [
      (e.clientX - r.left - left) / scale,
      (floor - (e.clientY - r.top)) / scale,
    ]
  }
  /** Let go this far outside, nothing is moved. */
  const outside = (x: number, y: number) =>
    x < -0.1 * width || x > 1.1 * width || y < -0.5 * height || y > 2 * height

  const stop = () => {
    drag.current = null
    setGhost(null)
    setGrip(null)
  }
  const dragging = ghost !== null
  useEffect(() => {
    if (!dragging) return
    // Esc lets go; the dialog around stays open.
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return
      e.preventDefault()
      e.stopPropagation()
      stop()
    }
    window.addEventListener("keydown", key, true)
    return () => window.removeEventListener("keydown", key, true)
  }, [dragging])

  const down = (e: React.PointerEvent<SVGSVGElement>) => {
    if (e.button !== 0) return
    const on = (e.target as Element).closest<SVGElement>(
      "[data-grip],[data-cable],[data-strap]"
    )
    const [x, y] = mm(e)
    if (on?.dataset.grip && onBorder && !readOnly) {
      steps.current += 1
      const i = Number(on.dataset.grip)
      drag.current = { kind: "border", i, step: `border-${steps.current}` }
      setGrip(i)
    } else if (on?.dataset.cable)
      drag.current = {
        kind: "cable",
        id: on.dataset.cable,
        x,
        y,
        moved: false,
      }
    else if (on?.dataset.strap)
      drag.current = {
        kind: "bundle",
        section: on.dataset.section ?? "",
        bundle: Number(on.dataset.strap),
        x,
        y,
        moved: false,
      }
    else {
      const s = sectionAt(sections, x)
      if (s) onCurrent(s.id)
      if (picked.size) onPick(none)
      return
    }
    e.currentTarget.setPointerCapture(e.pointerId)
    e.preventDefault()
  }

  const ringOf = (d: { section: string; bundle: number }) => {
    const s = sections.find((q) => q.id === d.section)
    const ring = s?.rings.find((r) => r.number === d.bundle)
    if (!s || !ring) return []
    return s.cables
      .filter((c) => Math.hypot(c.x - ring.x, c.y - ring.y) <= ring.r)
      .map((c) => c.id)
  }
  const movable = (ids: Iterable<string>) =>
    new Set([...ids].filter((id) => faces.get(id) && !faces.get(id)?.hidden))

  const move = (e: React.PointerEvent<SVGSVGElement>) => {
    const d = drag.current
    if (!d) {
      const on = (e.target as Element).closest<SVGElement>(
        "[data-cable],[data-strap]"
      )?.dataset
      const now = on?.cable ?? (on?.strap ? `${on.section} ${on.strap}` : "")
      if (now === over.current) return
      over.current = now
      if (on?.strap)
        onHot(null, { section: on.section ?? "", bundle: Number(on.strap) })
      else onHot(on?.cable ?? null)
      return
    }
    const [x, y] = mm(e)
    if (d.kind === "border") {
      const before = sections[d.i - 1]
      onBorder?.(d.i, Math.round((x - before.x) / 5) * 5, d.step)
      return
    }
    if (readOnly) return
    if (!d.moved && Math.hypot(x - d.x, y - d.y) * scale < CLICK_PX) return
    if (!d.moved) {
      if (d.kind === "cable") {
        if (faces.get(d.id)?.hidden) return
        if (!picked.has(d.id)) onPick(new Set([d.id]))
      } else if (!onDropBundle) return
      d.moved = true
    }
    const away = outside(x, y)
    setGhost({
      ids:
        d.kind === "cable"
          ? picked.has(d.id)
            ? picked
            : new Set([d.id])
          : new Set(ringOf(d)),
      dx: x - d.x,
      dy: y - d.y,
      target: d.kind === "cable" && !away ? cableTarget(sections, x, y) : null,
      bundle:
        d.kind === "bundle" && !away ? bundleTarget(sections, d, x, y) : null,
    })
  }

  const up = () => {
    const d = drag.current
    const g = ghost
    stop()
    if (!d || d.kind === "border") return
    if (d.moved) {
      if (d.kind === "bundle") {
        if (g?.bundle) onDropBundle?.(d, g.bundle)
      } else if (g?.target) onDropCables([...g.ids], g.target)
      return
    }
    const ids = [...movable(d.kind === "cable" ? [d.id] : ringOf(d))]
    const s =
      d.kind === "bundle"
        ? d.section
        : sections.find((q) => q.cables.some((c) => c.id === d.id))?.id
    if (s) onCurrent(s)
    if (readOnly && d.kind === "cable" && ids.length) onPress?.(ids[0])
    if (readOnly || !ids.length) return
    const next = new Set(picked)
    const all = ids.every((id) => next.has(id))
    for (const id of ids)
      if (all) next.delete(id)
      else next.add(id)
    onPick(next)
  }

  const X = (x: number) => left + x * scale
  const Y = (y: number) => floor - y * scale
  const at = useMemo(
    () => new Map(sections.flatMap((s) => s.cables.map((c) => [c.id, c]))),
    [sections]
  )
  const warm = hot ? at.get(hot) : undefined
  const lit = ghost?.target ?? null
  const before = (() => {
    const b = ghost?.bundle
    const s = b && sections.find((q) => q.id === b.section)
    if (!s || s.id !== (drag.current as { section?: string } | null)?.section)
      return null
    const ring = s.rings.find((r) => r.number === b.before)
    const last = s.rings.at(-1)
    return ring
      ? { x: ring.x - ring.r - 1, ring }
      : last && { x: last.x + last.r + 1, ring: last }
  })()

  return (
    <div ref={setBox} className="select-none">
      <div className={cn("relative h-12", unnamed && "hidden")}>
        {sections.map((s) => (
          <button
            key={s.id}
            type="button"
            aria-pressed={s.id === current}
            onClick={() => onCurrent(s.id)}
            style={{ left: X(s.x), width: s.width * scale }}
            className={cn(
              "absolute top-0 flex h-12 flex-col justify-center gap-0.5 overflow-hidden rounded-md px-2 text-left hover:bg-muted/60",
              s.id === current && "bg-muted"
            )}
          >
            <span className="w-full truncate text-[13px] font-medium">
              {s.name}
            </span>
            {s.tooFull ? (
              <Badge variant="warning" className="h-4 px-1.5 text-[11px]">
                Too full
              </Badge>
            ) : (
              <span className="num text-xs whitespace-nowrap text-muted-foreground">
                {caption ? caption(s) : `${Math.round(s.full)}% full`}
              </span>
            )}
          </button>
        ))}
      </div>
      <svg
        ref={svg}
        role="group"
        aria-label={label}
        width={room}
        height={high}
        className="block w-full touch-none"
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={stop}
        onPointerLeave={() => {
          if (drag.current) return
          over.current = ""
          onHot(null)
        }}
      >
        {apart &&
          sections.map((s) => (
            <rect
              key={s.id}
              data-section={s.id}
              x={X(s.x)}
              y={top}
              width={s.width * scale}
              height={height * scale}
              rx={3}
              className={
                s.tooFull
                  ? "fill-amber-500/20 stroke-amber-500"
                  : "fill-background stroke-zinc-400 dark:stroke-zinc-500"
              }
            />
          ))}
        {sections.map(
          (s) =>
            (s.id === current ||
              s.id === lit?.section ||
              s.id === ghost?.bundle?.section) && (
              <rect
                key={s.id}
                data-section-fill={s.id}
                rx={apart ? 3 : undefined}
                x={X(s.x)}
                y={top}
                width={s.width * scale}
                height={height * scale}
                className={
                  s.id === (lit?.section ?? ghost?.bundle?.section)
                    ? "fill-primary/15"
                    : "fill-muted"
                }
              />
            )
        )}
        {sections.map((s) => (
          <SectionCables
            key={s.id}
            section={s}
            faces={faces}
            left={left}
            floor={floor}
            scale={scale}
            picked={picked}
            faded={ghost?.ids ?? none}
            lit={lit?.section === s.id ? lit.bundle : null}
            movable={!readOnly}
            pressable={readOnly && !!onPress}
          />
        ))}
        {/* The way of the cable under the pointer, over the others. */}
        {warm && !ghost && (
          <circle
            cx={X(warm.x)}
            cy={Y(warm.y)}
            r={warm.r * scale + 1.5}
            fill="none"
            strokeWidth={2}
            className="pointer-events-none stroke-foreground"
          />
        )}
        {(apart ? [] : sections.slice(1)).map((s, n) => (
          <g
            key={s.id}
            data-grip={n + 1}
            className={cn(onBorder && !readOnly && "cursor-ew-resize")}
          >
            <path
              d={`M${X(s.x)} ${top}V${floor}`}
              className={
                s.divider
                  ? "stroke-zinc-400 dark:stroke-zinc-500"
                  : "stroke-border"
              }
              strokeWidth={s.divider ? 3 : 1.5}
              strokeDasharray={s.divider ? undefined : "4 3"}
            />
            {onBorder && !readOnly && (
              <>
                <rect
                  x={X(s.x) - 6}
                  y={top - GRIP_PX}
                  width={12}
                  height={floor - top + GRIP_PX}
                  fill="transparent"
                />
                <rect
                  x={X(s.x) - 4}
                  y={top - GRIP_PX}
                  width={8}
                  height={GRIP_PX - 2}
                  rx={4}
                  className={
                    grip === n + 1 ? "fill-primary" : "fill-foreground/70"
                  }
                />
              </>
            )}
          </g>
        ))}
        {!apart && (
          <path
            d={`M${left - 2} ${top}V${floor + 2}H${left + wide + 2}V${top}`}
            fill="none"
            strokeWidth={4}
            strokeLinejoin="round"
            strokeLinecap="round"
            className="pointer-events-none stroke-zinc-400 dark:stroke-zinc-500"
          />
        )}
        {before && (
          <path
            d={`M${X(before.x)} ${Y(before.ring.y + before.ring.r)}V${Y(before.ring.y - before.ring.r)}`}
            strokeWidth={3}
            strokeLinecap="round"
            className="pointer-events-none stroke-primary"
          />
        )}
        {ghost && (
          <g
            className="pointer-events-none"
            transform={`translate(${ghost.dx * scale} ${-ghost.dy * scale})`}
          >
            {[...ghost.ids].map((id) => {
              const c = at.get(id)
              return (
                c && (
                  <circle
                    key={id}
                    cx={X(c.x)}
                    cy={Y(c.y)}
                    r={c.r * scale}
                    fill={faces.get(id)?.color}
                    className="stroke-foreground"
                    strokeWidth={1.5}
                  />
                )
              )
            })}
          </g>
        )}
      </svg>
    </div>
  )
}

/** One section's cables and straps. Drawn again only when they change, not
 * while the pointer moves over them. */
const SectionCables = memo(function SectionCables({
  section,
  faces,
  left,
  floor,
  scale,
  picked,
  faded,
  lit,
  movable,
  pressable,
}: {
  section: Section
  faces: ReadonlyMap<string, CableFace>
  left: number
  floor: number
  scale: number
  picked: ReadonlySet<string>
  /** Being dragged. */
  faded: ReadonlySet<string>
  /** The bundle that gets what is dragged. */
  lit: number | "new" | null
  movable: boolean
  pressable: boolean
}) {
  return (
    <g>
      {section.rings.map((r) => (
        <g key={r.number}>
          <circle
            cx={left + r.x * scale}
            cy={floor - r.y * scale}
            r={r.r * scale}
            fill="none"
            strokeWidth={lit === r.number ? 4 : 1.5}
            className={
              lit === r.number ? "stroke-primary" : "stroke-muted-foreground"
            }
          />
          {/* The strap, as wide as a finger needs it. */}
          <circle
            data-strap={r.number}
            data-section={section.id}
            cx={left + r.x * scale}
            cy={floor - r.y * scale}
            r={r.r * scale}
            fill="transparent"
            stroke="transparent"
            strokeWidth={8}
            className={cn(movable && "cursor-grab")}
          />
        </g>
      ))}
      {section.cables.map((c) => {
        const face = faces.get(c.id)
        const on = picked.has(c.id)
        return (
          <circle
            key={c.id}
            data-cable={c.id}
            data-picked={on || undefined}
            cx={left + c.x * scale}
            cy={floor - c.y * scale}
            r={Math.max(0.5, c.r * scale - (on ? 1.5 : 0.5))}
            fill={face?.color}
            fillOpacity={faded.has(c.id) ? 0.25 : 1}
            strokeWidth={on ? 3 : 1}
            className={cn(
              on ? "stroke-foreground" : "stroke-black/35 dark:stroke-white/60",
              movable && !face?.hidden && "cursor-grab",
              pressable && !face?.hidden && "cursor-pointer"
            )}
          />
        )
      })}
    </g>
  )
})
