import { useEffect, useMemo, useRef, useState } from "react"
import { Maximize, ZoomIn, ZoomOut } from "lucide-react"

import { BarIconButton } from "@/components/map-toolbar"
import { useContentWidth } from "@/lib/use-content-width"
import { cn } from "@/lib/utils"

import type { RunTray } from "./lane-edit"
import {
  ZOOM_STEP,
  closest,
  fitScale,
  runBox,
  runHeight,
  whole,
  within,
  zoomed,
} from "./run-view"
import type { RunView } from "./run-view"

/** A run of more trays than this can be zoomed. */
const FEW = 4
/** A press that moves further than this (px) moves the map. */
const MOVED = 4

/** Opaque over the trays, and flat. */
const SOLID = "shadow-none dark:bg-background"

/** The view one left, for the next tray of the same run: a press on a tray
 * may open another page. */
let left: { run: string; view: RunView } | null = null

/** The run in its real shape: press a tray to see it from its end. An arrow
 * at its start points the way one looks. */
export function LaneRun({
  trays,
  current,
  full,
  lit,
  reached,
  most = 180,
  onPick,
}: {
  trays: readonly RunTray[]
  current: string
  /** The trays with a lane that is too full. */
  full: ReadonlySet<string>
  /** The trays the cable pointed at runs through. */
  lit: ReadonlySet<string>
  /** The trays a change goes to. */
  reached: ReadonlySet<string>
  /** As high as the map may get (px). */
  most?: number
  onPick: (tray: string) => void
}) {
  const [el, setEl] = useState<HTMLDivElement | null>(null)
  const room = useContentWidth(el) || 600
  const [over, setOver] = useState<string | null>(null)
  const box = useMemo(() => runBox(trays), [trays])
  const height = runHeight(box, room, most)
  const fit = fitScale(box, room, height)
  const key = trays
    .map((t) => t.id)
    .sort()
    .join()
  const [kept, setKept] = useState(() => (left?.run === key ? left : null))
  const view = kept?.run === key ? within(kept.view, box, fit) : whole(box)
  const look = (to: RunView) => {
    left = { run: key, view: to }
    setKept(left)
  }
  const zooms = trays.length > FEW
  const scale = fit * view.zoom
  const place = ([x, y]: [number, number]): [number, number] => [
    room / 2 + (x - view.middle[0]) * scale,
    height / 2 + (y - view.middle[1]) * scale,
  ]
  // Thinner where the trays lie close together.
  const thick = Math.max(2.5, Math.min(6, scale * 0.35))

  // The page scrolls on when there is nothing more to zoom out.
  const wheel = useRef<(e: WheelEvent) => void>(() => {})
  wheel.current = (e) => {
    if (!zooms || !e.deltaY || e.ctrlKey) return
    if (e.deltaY > 0 ? view.zoom <= 1 : closest(view, fit)) return
    e.preventDefault()
    const at = (e.currentTarget as Element).getBoundingClientRect()
    look(
      zoomed(view, Math.pow(1.0015, -e.deltaY), box, fit, [
        e.clientX - at.left - room / 2,
        e.clientY - at.top - height / 2,
      ])
    )
  }
  const svg = useRef<SVGSVGElement>(null)
  useEffect(() => {
    const map = svg.current
    const on = (e: WheelEvent) => wheel.current(e)
    map?.addEventListener("wheel", on, { passive: false })
    return () => map?.removeEventListener("wheel", on)
  }, [])

  const press = useRef<{ x: number; y: number; from: RunView } | null>(null)
  const dragged = useRef(false)

  const order = [...trays].sort(
    (a, b) => Number(a.id === current) - Number(b.id === current)
  )
  const now = trays.find((t) => t.id === current)
  const arrow = (() => {
    const pts = now
      ? now.reversed
        ? [...now.points].reverse()
        : now.points
      : []
    if (pts.length < 2) return null
    const [a, b] = [place(pts[0]), place(pts[1])]
    const turn = (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI
    return `translate(${a[0]} ${a[1]}) rotate(${turn})`
  })()
  const named = trays.find((t) => t.id === over)

  return (
    <div ref={setEl} className="relative min-w-0">
      <svg
        ref={svg}
        width={room}
        height={height}
        role="group"
        aria-label="Trays of this run"
        className={cn(
          "block w-full",
          view.zoom > 1 && "cursor-grab touch-none active:cursor-grabbing"
        )}
        onPointerLeave={() => setOver(null)}
        onPointerDown={(e) => {
          dragged.current = false
          press.current =
            e.button === 0 && view.zoom > 1
              ? { x: e.clientX, y: e.clientY, from: view }
              : null
        }}
        onPointerMove={(e) => {
          const p = press.current
          if (!p) return
          const [dx, dy] = [e.clientX - p.x, e.clientY - p.y]
          if (!dragged.current) {
            if (Math.hypot(dx, dy) < MOVED) return
            dragged.current = true
            e.currentTarget.setPointerCapture(e.pointerId)
          }
          const { zoom, middle } = p.from
          look(
            within(
              {
                zoom,
                middle: [middle[0] - dx / scale, middle[1] - dy / scale],
              },
              box,
              fit
            )
          )
        }}
        onPointerUp={() => (press.current = null)}
        onPointerCancel={() => (press.current = null)}
      >
        {order.map((t) => {
          const pts = t.points.map((p) => place(p).join(",")).join(" ")
          const line = {
            points: pts,
            fill: "none",
            strokeLinejoin: "round",
            strokeLinecap: "round",
          } as const
          return (
            <g
              key={t.id}
              role="button"
              tabIndex={0}
              data-run-tray={t.id}
              data-reached={reached.has(t.id) || undefined}
              aria-pressed={t.id === current}
              aria-label={`${t.name || "Tray"}${full.has(t.id) ? ", too full" : ""}`}
              className="cursor-pointer outline-none [&:focus-visible>[data-line]]:stroke-ring"
              onPointerEnter={() => setOver(t.id)}
              onClick={() => {
                if (!dragged.current) onPick(t.id)
              }}
              onKeyDown={(e) => {
                if (e.key !== "Enter" && e.key !== " ") return
                e.preventDefault()
                onPick(t.id)
              }}
            >
              <polyline
                {...line}
                stroke="transparent"
                strokeWidth={Math.max(9, 3 * thick)}
              />
              <polyline
                {...line}
                data-line
                strokeWidth={t.id === current ? thick * 1.5 : thick}
                className={cn(
                  t.id === current
                    ? "stroke-primary"
                    : full.has(t.id)
                      ? "stroke-amber-500"
                      : over === t.id
                        ? "stroke-muted-foreground"
                        : reached.has(t.id)
                          ? "stroke-primary/55"
                          : "stroke-zinc-300 dark:stroke-zinc-600"
                )}
              />
              {t.id === current && full.has(t.id) && (
                <polyline
                  {...line}
                  strokeWidth={thick * 0.65}
                  className="stroke-amber-500"
                />
              )}
              {lit.has(t.id) && (
                <polyline
                  {...line}
                  strokeWidth={thick * 0.4}
                  className="stroke-foreground"
                />
              )}
            </g>
          )
        })}
        {arrow && (
          <path
            d="M-4 -7L6 0L-4 7Z"
            transform={arrow}
            strokeWidth={2}
            strokeLinejoin="round"
            className="pointer-events-none fill-foreground stroke-background"
          />
        )}
      </svg>
      {zooms && (
        <div
          role="group"
          aria-label="Map controls"
          className="absolute top-0 right-0 flex gap-1"
        >
          <BarIconButton
            label="Zoom in"
            className={SOLID}
            disabled={closest(view, fit)}
            onClick={() => look(zoomed(view, ZOOM_STEP, box, fit))}
          >
            <ZoomIn />
          </BarIconButton>
          <BarIconButton
            label="Zoom out"
            className={SOLID}
            disabled={view.zoom <= 1}
            onClick={() => look(zoomed(view, 1 / ZOOM_STEP, box, fit))}
          >
            <ZoomOut />
          </BarIconButton>
          <BarIconButton
            label="Fit view"
            className={SOLID}
            disabled={view.zoom <= 1}
            onClick={() => look(whole(box))}
          >
            <Maximize />
          </BarIconButton>
        </div>
      )}
      {named && (
        <span className="pointer-events-none absolute top-0 left-0 rounded-sm bg-popover px-1 text-xs whitespace-nowrap text-muted-foreground">
          {named.name || "Tray"}
          {full.has(named.id) && ", too full"}
        </span>
      )}
    </div>
  )
}
