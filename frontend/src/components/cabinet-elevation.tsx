import {
  createContext,
  Fragment,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react"
import type { KeyboardEvent, PointerEvent, ReactNode, RefObject } from "react"

import type {
  CabinetDuct,
  CabinetHole,
  CabinetSizes,
  DinProfile,
} from "@/lib/api"
import {
  HOLE_NOTCH_PX,
  ductTextAt,
  ductWalls,
  plateView,
} from "@/lib/cabinet-drawing"
import { PROFILE_LABELS, band, clampToPlate, fmtMm } from "@/lib/din-geometry"
import {
  HOLE_SIDES,
  ductRect,
  holeRect,
  holeSize,
  sideSize,
} from "@/lib/plate-parts"
import { cn } from "@/lib/utils"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// A cabinet's mounting plate drawn to scale (#277): one SVG whose user units
// are millimetres from the plate's top-left corner, so anything placed on the
// plate - a rail's band here, the devices on the rails later - is a plain
// rectangle in the same numbers the API stores. Lines stay one pixel at any
// size (non-scaling strokes), and text is sized in pixels by measuring how
// large the drawing came out.

/** A rail as the elevation draws it. */
export interface ElevationRail {
  /** Stable key: the rail's id, or the editor's row key. */
  key: string
  label: string
  profile: DinProfile
  x_mm: number
  y_mm: number
  length_mm: number
  /** Drawn in the error colour: a rail the editor says will not save. */
  invalid?: boolean
  /** Drawn faint: a rail the device being placed does not mount on. */
  dimmed?: boolean
}

/** A wiring duct and a cable hole as the elevation draws them. */
export type ElevationDuct = Omit<CabinetDuct, "id"> & {
  key: string
  invalid?: boolean
}
export type ElevationHole = Omit<CabinetHole, "id"> & {
  key: string
  invalid?: boolean
}

export interface CabinetElevationProps {
  /** The mounting plate, in mm. */
  width: number
  height: number
  /** The box, drawn centred around the plate when both sides are known. */
  outerWidth?: number | null
  outerHeight?: number | null
  rails: ElevationRail[]
  ducts?: ElevationDuct[]
  holes?: ElevationHole[]
  /** Written on a plate that carries no rails. */
  emptyText?: string
  /** The rail picked in the editor, drawn in the selection colour. */
  selected?: string | null
  onSelect?: (key: string | null) => void
  /** Makes the rails draggable, in whole millimetres, and nudgeable with the
   * arrow keys (1 mm, 10 with Shift). Called with the rail's new left end
   * and centreline, kept on the plate. */
  onMove?: (key: string, at: { x_mm: number; y_mm: number }) => void
  /** The same for the ducts: the new top-left corner, and how near an edge
   * may pull it to, in mm - nothing for the arrow keys. */
  onMoveDuct?: (key: string, x: number, y: number, snap: number) => void
  /** And for the holes: how far it was moved on the drawing, in mm. */
  onMoveHole?: (key: string, dx: number, dy: number) => void
  /** Write each rail's label at its left end. Off when the devices drawn
   * over the rails write the labels where the rails still show. */
  railLabels?: boolean
  /** Write each duct's label in it; as the rails' when left out. */
  ductLabels?: boolean
  /** Drawn over the rails, in plate millimetres - the devices on them.
   * `usePlatePx()` sizes text and gaps in screen pixels inside it. */
  children?: ReactNode
  /** Draw at this many screen pixels per millimetre, in a frame that
   * scrolls, instead of filling the column - the cabinet page's zoom. */
  pxPerMm?: number
  className?: string
}

// The frame is the exported drawing's too (lib/cabinet-drawing.ts).
export { plateView }

/** Screen pixels as plate millimetres, at the size the plate is drawn. */
const PlatePx = createContext<(n: number) => number>((n) => n)

/** For what is drawn over the plate: `px(10)` is ten screen pixels, in the
 * plate's millimetres, so text keeps its size however large the plate is. */
export function usePlatePx(): (n: number) => number {
  return useContext(PlatePx)
}

/** Screen pixels a press travels before it drags, so a click never nudges. */
const DRAG_SLOP_PX = 3
/** A dragged duct goes against an edge this near on screen. */
const SNAP_PX = 6
/** Until the drawing is measured, take it to be about this wide. */
const ASSUMED_WIDTH_PX = 480

const TONE = {
  plain: "fill-muted-foreground/20 stroke-muted-foreground/60",
  selected: "fill-primary/20 stroke-primary",
  invalid: "fill-destructive/15 stroke-destructive",
  dimmed: "fill-muted-foreground/[0.06] stroke-muted-foreground/25",
} as const

const DUCT_TONE = {
  plain: "fill-muted stroke-muted-foreground/60",
  selected: "fill-primary/20 stroke-primary",
  invalid: "fill-destructive/15 stroke-destructive",
} as const

const HOLE_TONE = {
  plain: "fill-foreground/70 stroke-foreground/70",
  selected: "fill-primary stroke-primary",
  invalid: "fill-destructive stroke-destructive",
} as const

const toneOf = (p: { invalid?: boolean }, selected: boolean) =>
  p.invalid ? "invalid" : selected ? "selected" : "plain"

const NUDGE: Partial<Record<string, [number, number]>> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
}

/** Something on the plate that can be dragged and nudged. */
interface Movable {
  key: string
  x: number
  y: number
  move: (x: number, y: number, snap: number) => void
}

interface Drag {
  key: string
  pointerId: number
  /** Where the press landed, on screen and on the plate. */
  client: { x: number; y: number }
  at: { x: number; y: number }
  /** Where the part was when it was picked up. */
  from: { x: number; y: number }
  moved: boolean
}

export function CabinetElevation({
  width,
  height,
  outerWidth,
  outerHeight,
  rails,
  ducts = [],
  holes = [],
  emptyText,
  selected,
  onSelect,
  onMove,
  onMoveDuct,
  onMoveHole,
  railLabels = true,
  ductLabels = railLabels,
  children,
  pxPerMm,
  className,
}: CabinetElevationProps) {
  const svgRef = useRef<SVGSVGElement>(null)
  const drag = useRef<Drag | null>(null)

  const view = plateView(width, height, outerWidth, outerHeight)
  const box = view.box
  const drawn = useDrawnScale(svgRef, view.w, view.h)
  const scale = pxPerMm ?? (drawn || ASSUMED_WIDTH_PX / view.w)
  /** Screen pixels as plate millimetres. */
  const px = (n: number) => n / scale
  const sizes: CabinetSizes = {
    inner_width_mm: width,
    inner_height_mm: height,
    outer_width_mm: outerWidth ?? null,
    outer_height_mm: outerHeight ?? null,
    outer_depth_mm: null,
  }

  const startDrag = (m: Movable, e: PointerEvent<SVGGElement>) => {
    onSelect?.(m.key)
    if (e.button !== 0) return
    const at = toPlateMm(svgRef.current, e)
    if (!at) return
    e.currentTarget.setPointerCapture(e.pointerId)
    drag.current = {
      key: m.key,
      pointerId: e.pointerId,
      client: { x: e.clientX, y: e.clientY },
      at,
      from: { x: m.x, y: m.y },
      moved: false,
    }
  }

  const continueDrag = (m: Movable, e: PointerEvent<SVGGElement>) => {
    const d = drag.current
    if (!d || d.key !== m.key || d.pointerId !== e.pointerId) return
    const travel = Math.hypot(e.clientX - d.client.x, e.clientY - d.client.y)
    if (!d.moved && travel < DRAG_SLOP_PX) return
    d.moved = true
    const at = toPlateMm(svgRef.current, e)
    if (!at) return
    // Snap where the part lands to whole millimetres.
    m.move(
      Math.round(d.from.x + at.x - d.at.x),
      Math.round(d.from.y + at.y - d.at.y),
      px(SNAP_PX)
    )
  }

  const endDrag = (e: PointerEvent<SVGGElement>) => {
    if (drag.current?.pointerId === e.pointerId) drag.current = null
  }

  const nudge = (m: Movable, e: KeyboardEvent<SVGGElement>) => {
    const step = NUDGE[e.key]
    if (!step) return
    e.preventDefault()
    const by = e.shiftKey ? 10 : 1
    m.move(m.x + step[0] * by, m.y + step[1] * by, 0)
  }

  /** What makes a part's group a button that drags and nudges. */
  const handles = (m: Movable | null, name: string) =>
    m
      ? {
          tabIndex: 0,
          role: "button",
          "aria-label": name,
          className:
            "cursor-grab touch-none outline-none active:cursor-grabbing",
          onPointerDown: (e: PointerEvent<SVGGElement>) => startDrag(m, e),
          onPointerMove: (e: PointerEvent<SVGGElement>) => continueDrag(m, e),
          onPointerUp: endDrag,
          onPointerCancel: endDrag,
          onLostPointerCapture: endDrag,
          onFocus: () => onSelect?.(m.key),
          onKeyDown: (e: KeyboardEvent<SVGGElement>) => nudge(m, e),
        }
      : { className: "outline-none" }

  const interactive = !!onMove
  const railHandle = (r: ElevationRail): Movable | null =>
    onMove
      ? {
          key: r.key,
          x: r.x_mm,
          y: r.y_mm,
          move: (x, y) => {
            const next = clampToPlate(r, x, y, width, height)
            if (next.x_mm !== r.x_mm || next.y_mm !== r.y_mm)
              onMove(r.key, next)
          },
        }
      : null

  const drawnDucts = ducts.map((d) => {
    const at = ductRect(d)
    const isSelected = selected === d.key
    const upright = d.orientation === "vertical"
    const text = ductTextAt(d, px)
    return (
      <PlatePart
        key={d.key}
        follow={!!onMoveDuct}
        tip={<DuctNumbers duct={d} />}
      >
        <g
          data-duct={d.label}
          data-selected={isSelected || undefined}
          data-invalid={d.invalid || undefined}
          {...handles(
            onMoveDuct
              ? {
                  key: d.key,
                  x: d.x_mm,
                  y: d.y_mm,
                  move: (x, y, snap) => onMoveDuct(d.key, x, y, snap),
                }
              : null,
            `Duct ${d.label}`
          )}
        >
          <rect
            x={at.x}
            y={at.y}
            width={at.w}
            height={at.h}
            className={DUCT_TONE[toneOf(d, isSelected)]}
            strokeWidth={isSelected ? 2 : 1}
            vectorEffect="non-scaling-stroke"
          />
          <path
            d={ductWalls(d)}
            className="pointer-events-none fill-none stroke-muted-foreground/50"
            strokeWidth={1}
            vectorEffect="non-scaling-stroke"
          />
          {ductLabels && text && (
            <text
              x={text.x}
              y={text.y}
              transform={upright ? `rotate(90 ${text.x} ${text.y})` : undefined}
              dominantBaseline="central"
              fontSize={px(10)}
              className="pointer-events-none fill-muted-foreground"
            >
              {d.label}
            </text>
          )}
        </g>
      </PlatePart>
    )
  })

  const drawnHoles = holes.map((h) => {
    const at = holeRect(h, sizes, px(HOLE_NOTCH_PX))
    const isSelected = selected === h.key
    const tone = HOLE_TONE[toneOf(h, isSelected)]
    const rear = h.side === "rear"
    const look = {
      className: tone,
      fillOpacity: rear ? 0.15 : undefined,
      strokeWidth: isSelected ? 2 : 1,
      strokeDasharray: rear ? "4 3" : undefined,
      vectorEffect: "non-scaling-stroke" as const,
    }
    return (
      <PlatePart
        key={h.key}
        follow={!!onMoveHole}
        tip={<HoleNumbers hole={h} sizes={sizes} />}
      >
        <g
          data-hole={h.label}
          data-selected={isSelected || undefined}
          data-invalid={h.invalid || undefined}
          {...handles(
            onMoveHole
              ? {
                  key: h.key,
                  x: at.x,
                  y: at.y,
                  move: (x, y) =>
                    onMoveHole(
                      h.key,
                      Math.round(x - at.x),
                      Math.round(y - at.y)
                    ),
                }
              : null,
            `Hole ${h.label}`
          )}
        >
          {at.round ? (
            <circle
              cx={at.x + at.w / 2}
              cy={at.y + at.h / 2}
              r={at.w / 2}
              {...look}
            />
          ) : (
            <rect x={at.x} y={at.y} width={at.w} height={at.h} {...look} />
          )}
        </g>
      </PlatePart>
    )
  })

  return (
    <svg
      ref={svgRef}
      viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
      className={cn(
        "block select-none",
        !pxPerMm && "h-auto max-h-[28rem] w-full",
        className
      )}
      style={
        pxPerMm
          ? { width: view.w * pxPerMm, height: view.h * pxPerMm }
          : undefined
      }
      // Devices drawn over the plate are links; an img would hide them.
      role={interactive || onMoveDuct || children ? "group" : "img"}
      aria-label={`Plate ${fmtMm(width)}×${fmtMm(height)} mm, ${rails.length} rail${rails.length === 1 ? "" : "s"}`}
    >
      {box && (
        <rect
          data-part="box"
          x={-(box.w - width) / 2}
          y={-(box.h - height) / 2}
          width={box.w}
          height={box.h}
          rx={px(6)}
          className="fill-muted/60 stroke-border"
          strokeWidth={1}
          vectorEffect="non-scaling-stroke"
        />
      )}
      <rect
        data-part="plate"
        x={0}
        y={0}
        width={width}
        height={height}
        rx={px(3)}
        className="fill-background stroke-border"
        strokeWidth={1}
        vectorEffect="non-scaling-stroke"
        onPointerDown={() => onSelect?.(null)}
      />
      {rails.length === 0 && emptyText && (
        <text
          x={width / 2}
          y={height / 2}
          textAnchor="middle"
          dominantBaseline="central"
          fontSize={px(12)}
          className="pointer-events-none fill-muted-foreground"
        >
          {emptyText}
        </text>
      )}
      {rails.map((r) => {
        const [top, bottom] = band(r)
        const isSelected = selected === r.key
        const tone = r.invalid
          ? "invalid"
          : isSelected
            ? "selected"
            : r.dimmed
              ? "dimmed"
              : "plain"
        const { className: grab, ...on } = handles(
          railHandle(r),
          `Rail ${r.label}`
        )
        return (
          // The tip follows a rail the arrow keys move.
          <PlatePart
            key={r.key}
            follow={interactive}
            tip={<RailNumbers rail={r} />}
          >
            <g
              data-rail={r.label}
              data-selected={isSelected || undefined}
              data-invalid={r.invalid || undefined}
              data-dimmed={r.dimmed || undefined}
              className={grab}
              {...on}
            >
              <rect
                x={r.x_mm}
                y={top}
                width={r.length_mm}
                height={bottom - top}
                rx={px(2)}
                className={TONE[tone]}
                strokeWidth={isSelected ? 2 : 1}
                vectorEffect="non-scaling-stroke"
              />
              {railLabels && (
                <text
                  x={r.x_mm + px(6)}
                  y={r.y_mm}
                  dominantBaseline="central"
                  fontSize={px(11)}
                  className={cn(
                    "pointer-events-none font-medium",
                    r.dimmed ? "fill-muted-foreground/60" : "fill-foreground"
                  )}
                >
                  {r.label}
                </text>
              )}
            </g>
          </PlatePart>
        )
      })}
      {drawnDucts}
      {drawnHoles}
      <PlatePx.Provider value={px}>{children}</PlatePx.Provider>
    </svg>
  )
}

/** A part of the plate with its numbers on hover; the tip `follow`s one the
 * arrow keys move. */
function PlatePart({
  tip,
  follow,
  children,
}: {
  tip: ReactNode
  follow: boolean
  children: ReactNode
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent
        variant="panel"
        side="top"
        updatePositionStrategy={follow ? "always" : "optimized"}
      >
        {tip}
      </TooltipContent>
    </Tooltip>
  )
}

/** A part's name, its kind, and its numbers. */
function PartNumbers({
  label,
  kind,
  rows,
}: {
  label: string
  kind: string
  rows: [string, string][]
}) {
  return (
    <div className="grid gap-1">
      <div className="flex items-baseline gap-2 font-medium">
        {label}
        <span className="font-normal text-muted-foreground">{kind}</span>
      </div>
      <dl className="grid grid-cols-[auto_auto] gap-x-4 gap-y-0.5">
        {rows.map(([name, value]) => (
          <Fragment key={name}>
            <dt className="text-muted-foreground">{name}</dt>
            <dd className="num text-right">{value}</dd>
          </Fragment>
        ))}
      </dl>
    </div>
  )
}

const inMm = (v: number) => `${fmtMm(v)} mm`

function RailNumbers({ rail }: { rail: ElevationRail }) {
  return (
    <PartNumbers
      label={rail.label}
      kind={PROFILE_LABELS[rail.profile]}
      rows={[
        ["Left end", inMm(rail.x_mm)],
        ["Centreline", inMm(rail.y_mm)],
        ["Length", inMm(rail.length_mm)],
      ]}
    />
  )
}

function DuctNumbers({ duct: d }: { duct: ElevationDuct }) {
  return (
    <PartNumbers
      label={d.label}
      kind="Wiring duct"
      rows={[
        ["Left", inMm(d.x_mm)],
        ["Top", inMm(d.y_mm)],
        ["Length", inMm(d.length_mm)],
        ["Width × depth", `${fmtMm(d.width_mm)} × ${inMm(d.depth_mm)}`],
        ["Walls", d.slotted ? "Slotted" : "Solid"],
        ["Lid", d.lid ? "Yes" : "No"],
      ]}
    />
  )
}

function HoleNumbers({
  hole: h,
  sizes,
}: {
  hole: ElevationHole
  sizes: CabinetSizes
}) {
  const upright = h.side === "left" || h.side === "right"
  const side = HOLE_SIDES.find((s) => s.value === h.side)?.label ?? h.side
  return (
    <PartNumbers
      label={h.label}
      kind={`Cable hole, ${side.toLowerCase()}`}
      rows={[
        [
          upright ? "From the top" : "From the left",
          `${fmtMm(h.along_mm)} of ${inMm(sideSize(h.side, sizes)[0])}`,
        ],
        [
          h.side === "rear" ? "From the top" : "From the back",
          inMm(h.across_mm),
        ],
        ["Size", holeSize(h)],
      ]}
    />
  )
}

/** A pointer's position in plate millimetres; null without a layout (a
 * detached node, a test DOM). */
export function toPlateMm(
  svg: SVGSVGElement | null,
  e: { clientX: number; clientY: number }
): { x: number; y: number } | null {
  try {
    const m = svg?.getScreenCTM()
    if (!m) return null
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse())
    return { x: p.x, y: p.y }
  } catch {
    return null
  }
}

/** Screen pixels per millimetre as drawn. The SVG keeps its aspect, so the
 * tighter of its width and height sets the scale. 0 until measured. */
function useDrawnScale(
  ref: RefObject<SVGSVGElement | null>,
  viewW: number,
  viewH: number
): number {
  const [scale, setScale] = useState(0)
  useEffect(() => {
    const el = ref.current
    if (!el || typeof ResizeObserver === "undefined") return
    const measure = () => {
      const r = el.getBoundingClientRect()
      if (r.width > 0 && r.height > 0)
        setScale(Math.min(r.width / viewW, r.height / viewH))
    }
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [ref, viewW, viewH])
  return scale
}
