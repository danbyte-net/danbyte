import { useMemo, useState } from "react"

import { useContentWidth } from "@/lib/use-content-width"
import { cn } from "@/lib/utils"

import type { RunTray } from "./lane-edit"

const HEIGHT = 104
const PAD = 12
/** A short run is not blown up past this (px per cell). */
const MOST = 22

/** The run, small and in its real shape: press a tray to see it from its
 * end. An arrow at its start points the way one looks. */
export function LaneRun({
  trays,
  current,
  full,
  lit,
  reached,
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
  onPick: (tray: string) => void
}) {
  const [box, setBox] = useState<HTMLDivElement | null>(null)
  const room = useContentWidth(box) || 600
  const [over, setOver] = useState<string | null>(null)
  const { place, at } = useMemo(() => {
    const all = trays.flatMap((t) => t.points)
    const xs = all.map((p) => p[0])
    const ys = all.map((p) => p[1])
    const [x0, x1] = [Math.min(...xs), Math.max(...xs)]
    const [y0, y1] = [Math.min(...ys), Math.max(...ys)]
    const k = Math.min(
      MOST,
      (room - 2 * PAD) / Math.max(x1 - x0, 1e-6),
      (HEIGHT - 2 * PAD) / Math.max(y1 - y0, 1e-6)
    )
    const point = ([x, y]: [number, number]): [number, number] => [
      PAD + (x - x0) * k,
      (HEIGHT - (y1 - y0) * k) / 2 + (y - y0) * k,
    ]
    return {
      place: point,
      at: new Map(trays.map((t) => [t.id, t.points.map(point)])),
    }
  }, [trays, room])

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
    <div ref={setBox} className="relative min-w-0">
      <svg
        width={room}
        height={HEIGHT}
        role="group"
        aria-label="Trays of this run"
        className="block w-full"
        onPointerLeave={() => setOver(null)}
      >
        {order.map((t) => {
          const pts = (at.get(t.id) ?? []).map((p) => p.join(",")).join(" ")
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
              onClick={() => onPick(t.id)}
              onKeyDown={(e) => {
                if (e.key !== "Enter" && e.key !== " ") return
                e.preventDefault()
                onPick(t.id)
              }}
            >
              <polyline {...line} stroke="transparent" strokeWidth={18} />
              <polyline
                {...line}
                data-line
                strokeWidth={t.id === current ? 9 : 6}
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
                  strokeWidth={4}
                  className="stroke-amber-500"
                />
              )}
              {lit.has(t.id) && (
                <polyline
                  {...line}
                  strokeWidth={2.5}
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
      {named && (
        <span className="pointer-events-none absolute top-0 left-0 rounded-sm bg-popover px-1 text-xs whitespace-nowrap text-muted-foreground">
          {named.name || "Tray"}
          {full.has(named.id) && ", too full"}
        </span>
      )}
    </div>
  )
}
