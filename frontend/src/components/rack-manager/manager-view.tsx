import { useEffect, useMemo, useRef, useState } from "react"

import type { CableFace } from "@/components/cable-lay/places"
import { useContentWidth } from "@/lib/use-content-width"
import { cn } from "@/lib/utils"

import { drawingOf, pathOf, targetAt } from "./manager-draw"
import type { Target } from "./manager-draw"
import { bundlesOf, canLeave, wayOutOf } from "./manager-edit"
import type { ManagerCables, ManagerDraft, WayOut } from "./manager-edit"

/** A press that moves less than this is a click (px). */
const CLICK_PX = 5

interface Drag {
  ids: string[]
  x: number
  y: number
  moved: boolean
  add: boolean
  /** What was taken: a cable, or a bundle by its strap. */
  id: string | null
  bundle?: { out: WayOut; number: number }
  /** The way out of it. */
  out: WayOut | ""
}

/**
 * The manager from its front with its cables as lines: from the port,
 * through an opening, along the manager and out. Press a cable to pick it,
 * drag it to another opening or pull it to a side: it goes there while the
 * pointer is still down. A strap takes its whole bundle.
 */
export function ManagerView({
  m,
  draft,
  picture,
  faces,
  full,
  picked,
  hot,
  readOnly,
  onPick,
  onHot,
  move,
  onMove,
}: {
  m: ManagerCables
  draft: ManagerDraft
  picture: string | null
  faces: ReadonlyMap<string, CableFace>
  /** Percent, by opening and way out. */
  full: ReadonlyMap<string, number>
  picked: ReadonlySet<string>
  hot: string | null
  readOnly: boolean
  onPick: (ids: ReadonlySet<string>) => void
  onHot: (cable: string | null) => void
  /** The draft with these cables there; the one it gets when none may. */
  move: (d: ManagerDraft, ids: readonly string[], to: Target) => ManagerDraft
  onMove: (ids: readonly string[], to: Target) => void
}) {
  const [box, setBox] = useState<HTMLDivElement | null>(null)
  const width = useContentWidth(box) || 900
  const svg = useRef<SVGSVGElement>(null)
  const drag = useRef<Drag | null>(null)
  const [held, setHeld] = useState<{
    ids: readonly string[]
    to: Target | null
    whole: boolean
  } | null>(null)

  // While a cable is dragged it is drawn where it would go.
  const shown = useMemo(
    () => (held?.to ? move(draft, held.ids, held.to) : draft),
    [draft, held, move]
  )
  const drawing = useMemo(() => drawingOf(m, shown, width), [m, shown, width])
  const { box: body, stroke } = drawing

  /** What the cables being dragged may use. */
  const mayOf = (ids: readonly string[]) => ({
    sides: new Set(
      m.cables
        .filter((c) => ids.includes(c.id))
        .flatMap((c) => c.ends.map((e) => e.side))
    ),
    outs: new Set(
      m.ways_out
        .map((o) => o.way_out)
        .filter((o) => ids.some(canLeave(m, draft, o)))
    ),
  })
  const may = held && mayOf(held.ids)

  const stop = () => {
    drag.current = null
    setHeld(null)
  }
  const dragging = held !== null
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

  const at = (e: { clientX: number; clientY: number }) => {
    const r = (svg.current as SVGSVGElement).getBoundingClientRect()
    return [e.clientX - r.left, e.clientY - r.top] as const
  }
  const cableAt = (e: React.PointerEvent) =>
    (e.target as Element).closest<SVGElement>("[data-cable]")?.dataset.cable

  const down = (e: React.PointerEvent<SVGSVGElement>) => {
    if (e.button !== 0) return
    const [x, y] = at(e)
    const take = (d: Pick<Drag, "id" | "ids" | "bundle" | "out">) => {
      const add = e.ctrlKey || e.metaKey || e.shiftKey
      drag.current = { ...d, x, y, moved: false, add }
      e.currentTarget.setPointerCapture(e.pointerId)
      e.preventDefault()
    }
    const strap = (e.target as Element).closest<SVGElement>("[data-strap]")
    if (strap) {
      const s = drawing.straps[Number(strap.dataset.strap)]
      const ids = bundlesOf(m, draft, s.out).find(
        (b) => b.number === s.bundle
      )?.cables
      if (ids)
        take({
          id: null,
          ids,
          bundle: { out: s.out, number: s.bundle },
          out: s.out,
        })
      return
    }
    const id = cableAt(e)
    if (!id) {
      if (picked.size) onPick(new Set())
      return
    }
    const c = m.cables.find((v) => v.id === id)
    if (!c || c.hidden) return
    take({
      id,
      ids: picked.has(id) ? [...picked] : [id],
      out: wayOutOf(c, draft),
    })
  }
  const over = (e: React.PointerEvent<SVGSVGElement>) => {
    const d = drag.current
    if (!d) {
      const id = cableAt(e) ?? null
      if (id !== hot) onHot(id)
      return
    }
    if (readOnly) return
    const [x, y] = at(e)
    if (!d.moved && Math.hypot(x - d.x, y - d.y) < CLICK_PX) return
    d.moved = true
    const use = mayOf(d.ids)
    const to = d.bundle
      ? targetAt(drawing, x, y, { ...use, sides: new Set() }, d)
      : targetAt(drawing, x, y, use, d)
    if (to?.kind === "out" && d.bundle) to.bundle = d.bundle
    setHeld((was) =>
      was && JSON.stringify(was.to) === JSON.stringify(to)
        ? was
        : { ids: d.ids, to, whole: !!d.bundle }
    )
  }
  const up = () => {
    const d = drag.current
    const to = held?.to
    stop()
    if (!d) return
    if (d.moved) {
      if (to) onMove(d.ids, to)
      return
    }
    const next = new Set(d.add ? picked : [])
    if (d.ids.every((id) => picked.has(id)) && d.id === null)
      for (const id of d.ids) next.delete(id)
    else if (d.id === null) for (const id of d.ids) next.add(id)
    else if (picked.has(d.id)) next.delete(d.id)
    else next.add(d.id)
    onPick(next)
  }

  const lit = new Set(held ? held.ids : hot ? [hot] : picked)
  const dim = lit.size > 0
  const on = (to: Target) =>
    to.kind === "opening"
      ? held?.to?.kind === "opening" && held.to.name === to.name
      : held?.to?.kind === "out" && held.to.out === to.out
  // The lit ones over the others.
  const order = [...drawing.cables].sort(
    (a, b) => Number(lit.has(a.id)) - Number(lit.has(b.id))
  )
  const label = (out: WayOut) =>
    m.ways_out.find((o) => o.way_out === out)?.label ?? ""

  return (
    <div ref={setBox} className="select-none">
      <svg
        ref={svg}
        role="group"
        aria-label={`Cables in ${m.label}`}
        width={width}
        height={drawing.height}
        className="block w-full touch-none"
        onPointerDown={down}
        onPointerMove={over}
        onPointerUp={up}
        onPointerCancel={stop}
        onPointerLeave={() => !drag.current && onHot(null)}
      >
        {drawing.devices.map((v) => (
          <text
            key={v.side}
            x={width / 2}
            y={v.y}
            textAnchor="middle"
            className="fill-foreground text-[13px] font-medium"
          >
            {v.text}
          </text>
        ))}
        <rect
          x={body.x}
          y={body.y}
          width={body.w}
          height={body.h}
          rx={4}
          className="fill-zinc-800 stroke-zinc-500 dark:fill-zinc-900"
        />
        {picture && (
          <image
            href={picture}
            x={body.x}
            y={body.y}
            width={body.w}
            height={body.h}
            preserveAspectRatio="none"
          />
        )}

        {(["top", "bottom"] as const).map(
          (side) =>
            m.openings.some((o) => o.side === side) &&
            !m.cables.some((c) => c.ends.some((e) => e.side === side)) && (
              <text
                key={side}
                x={width / 2}
                y={side === "top" ? body.y - 14 : body.y + body.h + 22}
                textAnchor="middle"
                className="fill-muted-foreground text-xs"
              >
                {side === "top"
                  ? "No cables from ports above"
                  : "No cables from ports below"}
              </text>
            )
        )}
        {drawing.zones.map((z) => {
          const rear = z.out === "rear"
          const open = !!may?.outs.has(z.out)
          const pct = full.get(z.out) ?? 0
          return (
            <g key={z.out} data-zone={z.out}>
              <rect
                x={z.x}
                y={z.y}
                width={z.w}
                height={z.h}
                rx={6}
                strokeDasharray="5 4"
                className={cn(
                  "fill-transparent stroke-border",
                  rear && "stroke-transparent",
                  open && "fill-primary/15 stroke-primary",
                  on({ kind: "out", out: z.out }) && "fill-primary/40"
                )}
              />
              <text
                x={z.x + z.w / 2}
                y={rear ? body.y + body.h + 16 : body.y - 8}
                textAnchor="middle"
                className="fill-muted-foreground text-xs"
              >
                {label(z.out)}
                {pct > 0 && `, ${Math.round(pct)} % full`}
              </text>
            </g>
          )
        })}

        {drawing.gaps.map((g) => {
          const pct = full.get(g.name) ?? 0
          const to = { kind: "opening", name: g.name } as const
          return (
            <rect
              key={g.name}
              data-gap={g.name}
              x={g.x - g.w / 2}
              y={g.y - 8}
              width={g.w}
              height={16}
              rx={3}
              strokeWidth={1.5}
              className={cn(
                "fill-background stroke-zinc-400 dark:stroke-zinc-500",
                pct > 100 && "fill-amber-500/40 stroke-amber-500",
                !held?.whole &&
                  may?.sides.has(g.side) &&
                  "fill-primary/30 stroke-primary",
                on(to) && "fill-primary"
              )}
            />
          )
        })}

        {order.map((c) => {
          const face = faces.get(c.id)
          const path = [pathOf(c.points), pathOf(c.back)].join("")
          const bright = lit.has(c.id)
          return (
            <g
              key={c.id}
              data-cable={c.id}
              data-picked={picked.has(c.id) || undefined}
              opacity={dim && !bright ? 0.2 : 1}
              className={cn(!face?.hidden && "cursor-pointer")}
            >
              {/* As wide as a finger needs it. */}
              <path
                d={path}
                fill="none"
                stroke="transparent"
                strokeWidth={Math.max(stroke + 6, 12)}
              />
              <path
                d={path}
                fill="none"
                strokeLinecap="round"
                strokeWidth={stroke + (bright ? 4 : 1.5)}
                className={bright ? "stroke-foreground" : "stroke-black/50"}
              />
              <path
                d={path}
                fill="none"
                strokeLinecap="round"
                strokeWidth={stroke}
                stroke={face?.color}
              />
              {c.out && m.ways_out.some((o) => o.way_out === "rear") && (
                <circle
                  cx={c.out[0]}
                  cy={c.out[1]}
                  r={stroke}
                  className="fill-black stroke-zinc-300"
                />
              )}
            </g>
          )
        })}

        {drawing.straps.map((s, i) => (
          <g
            key={`${s.out} ${s.bundle}`}
            data-strap={i}
            className={readOnly ? "cursor-pointer" : "cursor-grab"}
          >
            <rect
              x={s.x - 12}
              y={s.y0 - 6}
              width={24}
              height={s.y1 - s.y0 + 12}
              fill="transparent"
            />
            <rect
              x={s.x - 3}
              y={s.y0 - 2}
              width={6}
              height={s.y1 - s.y0 + 4}
              rx={3}
              className="fill-foreground stroke-background"
            />
            {s.name && (
              <text
                x={s.x}
                y={s.y0 - 7}
                textAnchor="middle"
                className="fill-foreground text-[11px]"
              >
                {s.name}
              </text>
            )}
          </g>
        ))}

        {drawing.ports.map((p) => (
          <g
            key={`${p.cable} ${p.x} ${p.y}`}
            data-cable={p.cable}
            opacity={dim && !lit.has(p.cable) ? 0.35 : 1}
            className="cursor-pointer"
          >
            <rect
              x={p.x - 8}
              y={p.y - 8}
              width={16}
              height={16}
              rx={2.5}
              className={cn(
                "fill-muted stroke-muted-foreground",
                lit.has(p.cable) && "stroke-foreground"
              )}
            />
            <text
              x={p.x}
              y={p.y + 3.5}
              textAnchor="middle"
              className="num fill-foreground text-[10px]"
            >
              {p.label}
            </text>
          </g>
        ))}
      </svg>
    </div>
  )
}
