import type { ReactNode } from "react"

import type { PictureRow } from "@/components/cable-lay/picture-tip"
import { cn } from "@/lib/utils"

// The small pictures behind the (i)s of the lane editor: a tray from its end
// (floor at y 42, sides at x 6 and 82), or a run from above.

type Kind = "power" | "copper" | "fiber"
type Dot = readonly [x: number, y: number, r: number]

const FILL: Record<Kind, string> = {
  power: "fill-zinc-500 dark:fill-zinc-400",
  copper: "fill-sky-500",
  fiber: "fill-amber-400",
}

function Picture({ children }: { children: ReactNode }) {
  return (
    <svg
      viewBox="0 0 88 50"
      width={88}
      height={50}
      aria-hidden
      className="shrink-0"
    >
      {children}
    </svg>
  )
}

const Dots = ({
  at,
  kind,
  className,
}: {
  at: readonly Dot[]
  kind: Kind
  className?: string
}) => (
  <g className={cn(FILL[kind], className)}>
    {at.map(([cx, cy, r]) => (
      <circle key={`${cx} ${cy}`} cx={cx} cy={cy} r={r} />
    ))}
  </g>
)

/** The tray's floor and sides, with the borders between its lanes. */
const Tray = ({ borders = [] }: { borders?: readonly number[] }) => (
  <g className="stroke-muted-foreground" fill="none" strokeLinecap="round">
    <path d="M6 10V42H82V10" strokeWidth={2} strokeLinejoin="round" />
    {borders.map((x) => (
      <path key={x} d={`M${x} 14V42`} strokeWidth={1.5} />
    ))}
  </g>
)

/** `n` cables beside each other on the floor, from `x` on. */
const row = (x: number, n: number, r: number, level = 0): Dot[] =>
  Array.from({ length: n }, (_, i) => [
    x + r + i * 2 * r,
    41 - r - level * 2 * r,
    r,
  ])

/** Seven cables tied round: one in the middle, six about it. */
const tied = (x: number, r: number): Dot[] => [
  [x, 41 - 3 * r, r],
  ...Array.from({ length: 6 }, (_, i): Dot => {
    const a = (i * Math.PI) / 3
    return [x + 2 * r * Math.cos(a), 41 - 3 * r + 2 * r * Math.sin(a), r]
  }),
]

const Strap = ({ x, r }: { x: number; r: number }) => (
  <circle
    cx={x}
    cy={41 - 3 * r}
    r={3 * r}
    fill="none"
    strokeWidth={1.25}
    className="stroke-foreground"
  />
)

const PILE: readonly Dot[] = [
  [22, 37, 3.5],
  [30, 38, 3.5],
  [38, 36.5, 3.5],
  [46, 38, 3.5],
  [54, 37, 3.5],
  [62, 38, 3.5],
  [27, 31.5, 3.5],
  [35, 30, 3.5],
  [43, 31.5, 3.5],
  [51, 30.5, 3.5],
  [58, 32, 3.5],
  [40, 24.5, 3.5],
  [47.5, 25, 3.5],
]

const ARROW = "fill-none stroke-foreground"

export const START_ROWS: readonly PictureRow[] = [
  {
    label: "Tray types",
    text: "The lanes of a type you set up before.",
    picture: (
      <Picture>
        <Tray borders={[31, 64]} />
      </Picture>
    ),
  },
  {
    label: "Power and data",
    text: "Two lanes: power by itself, all the rest in round bundles.",
    picture: (
      <Picture>
        <Dots at={row(8, 3, 3.5)} kind="power" />
        <Dots at={[...tied(44, 2.5), ...tied(64, 2.5)]} kind="copper" />
        <Tray borders={[31]} />
      </Picture>
    ),
  },
  {
    label: "Power, copper, fiber",
    text: "Three lanes, one for each kind of cable.",
    picture: (
      <Picture>
        <Dots at={row(8, 2, 3.5)} kind="power" />
        <Dots at={tied(44, 2.5)} kind="copper" />
        <Dots at={[...row(67, 3, 2), [71, 36, 2]]} kind="fiber" />
        <Tray borders={[27, 64]} />
      </Picture>
    ),
  },
  {
    label: "Lanes of another run…",
    text: "The same lanes as a run you set up before, without its cables.",
    picture: (
      <Picture>
        <g fill="none" strokeWidth={1.5} className="stroke-muted-foreground">
          <path d="M4 16V36H34V16M14 20V36M24 20V36" />
          <path d="M54 16V36H84V16M64 20V36M74 20V36" />
        </g>
        <path d="M39 28H49M46 25L49 28L46 31" className={ARROW} />
      </Picture>
    ),
  },
  {
    label: "Add lane",
    text: "Cuts the widest lane in two.",
    picture: (
      <Picture>
        <rect
          x={44}
          y={11}
          width={37}
          height={30}
          className="fill-primary/20"
        />
        <Dots at={row(8, 4, 3.5)} kind="copper" />
        <Tray borders={[44]} />
        <path
          d="M62.5 21V31M57.5 26H67.5"
          strokeWidth={1.5}
          className={ARROW}
        />
      </Picture>
    ),
  },
]

const LAY: Record<"side" | "round" | "loose", ReactNode> = {
  side: (
    <Picture>
      <Dots at={[...row(8, 9, 3.5), ...row(8, 5, 3.5, 1)]} kind="copper" />
      <Tray />
    </Picture>
  ),
  round: (
    <Picture>
      <Dots at={[...tied(20, 3), ...tied(42, 3)]} kind="copper" />
      <Strap x={20} r={3} />
      <Strap x={42} r={3} />
      <Tray />
    </Picture>
  ),
  loose: (
    <Picture>
      <Dots at={PILE} kind="copper" />
      <Tray />
    </Picture>
  ),
}

export const LAY_ROWS: readonly PictureRow[] = [
  {
    label: "Side by side",
    text: "Flat on the floor of the tray, in layers.",
    picture: LAY.side,
  },
  {
    label: "Round bundles",
    text: "Tied together. Cables per bundle sets how many.",
    picture: LAY.round,
  },
  { label: "Loose", text: "In a pile, not tied.", picture: LAY.loose },
]

/** A run of three trays with a branch off the middle one; the tray in view
 * is the middle one. */
function Run({ lit }: { lit: "run" | "onward" | "tray" }) {
  const on = (yes: boolean) =>
    yes ? "stroke-primary" : "stroke-zinc-300 dark:stroke-zinc-600"
  return (
    <Picture>
      <g fill="none" strokeWidth={6} strokeLinecap="round">
        <path d="M8 32H24" className={on(lit === "run")} />
        <path d="M64 32H80" className={on(lit !== "tray")} />
        <path d="M64 22V10" className={on(lit !== "tray")} />
        <path d="M34 32H54" className={on(true)} />
      </g>
      <path
        d="M31 27L39 32L31 37Z"
        strokeWidth={1.5}
        strokeLinejoin="round"
        className="fill-foreground stroke-popover"
      />
    </Picture>
  )
}

export const SCOPE_ROWS: readonly PictureRow[] = [
  {
    label: "Whole run",
    text: "All trays that join, with their branches.",
    picture: <Run lit="run" />,
  },
  {
    label: "From here on",
    text: "The tray you look at and those after it.",
    picture: <Run lit="onward" />,
  },
  {
    label: "Only this tray",
    text: "The other trays stay as they are.",
    picture: <Run lit="tray" />,
  },
]

export const TAKES_ROWS: readonly PictureRow[] = [
  {
    label: "By kind",
    text: "Each kind goes to one lane. Tick Fiber here and all fiber moves here.",
    picture: (
      <Picture>
        <Dots at={row(8, 4, 3)} kind="copper" />
        <Dots at={row(47, 4, 3)} kind="fiber" />
        <Tray borders={[44]} />
        <path
          d="M62 8V24M58.5 20.5L62 24L65.5 20.5"
          strokeWidth={1.5}
          className={ARROW}
        />
      </Picture>
    ),
  },
  {
    label: "By tag",
    text: "Cables with the tag go here, whatever their kind.",
    picture: (
      <Picture>
        <Dots at={row(8, 3, 3)} kind="copper" />
        <Dots at={row(47, 2, 3)} kind="copper" />
        <Dots at={row(59, 2, 3)} kind="fiber" />
        <Tray borders={[44]} />
        <path
          d="M54 12H65L70 17L65 22H54Z"
          strokeWidth={1.5}
          strokeLinejoin="round"
          className={ARROW}
        />
      </Picture>
    ),
  },
]

export const MOVE_ROWS: readonly PictureRow[] = [
  {
    label: "Move by hand",
    text: "Drag a cable in the tray, or tick cables in the list and choose a lane or bundle. They stay there and say By hand.",
    picture: (
      <Picture>
        <Dots at={row(8, 4, 3.5)} kind="copper" />
        <Dots at={[[57, 37.5, 3.5]]} kind="copper" />
        <Tray borders={[44]} />
        <path
          d="M32.5 29C36 6 54 6 57 29M53 26L57 30L60.5 25.5"
          strokeWidth={1.5}
          className={ARROW}
        />
      </Picture>
    ),
  },
  {
    label: "Automatic",
    text: "Back to the lane that takes its kind or tag.",
    picture: (
      <Picture>
        <Dots at={row(8, 5, 3.5)} kind="copper" />
        <Tray borders={[44]} />
        <path
          d="M57 29C54 6 40 6 39.5 29M36 25.5L39.5 30L43 26"
          strokeWidth={1.5}
          className={ARROW}
        />
      </Picture>
    ),
  },
]

/** A rack in a room from the side, with a tray at one of the levels. */
function Room({ at }: { at: "overhead" | "underfloor" | "floor" }) {
  const y = { overhead: 9, underfloor: 42, floor: 31 }[at]
  return (
    <Picture>
      <g className="stroke-muted-foreground" fill="none" strokeWidth={1.5}>
        <path d="M4 3H84M4 47H84" />
        <path d="M4 36H84" strokeDasharray="5 2" />
        <rect x={10} y={16} width={16} height={20} rx={1} />
        <path d="M10 21H26M10 26H26M10 31H26" strokeWidth={1} />
      </g>
      <path
        d={`M34 ${y}H80`}
        strokeWidth={5}
        strokeLinecap="round"
        className="stroke-primary"
      />
    </Picture>
  )
}

export const LEVEL_ROWS: readonly PictureRow[] = [
  {
    label: "Overhead",
    text: "Above the racks, under the ceiling.",
    picture: <Room at="overhead" />,
  },
  {
    label: "Underfloor",
    text: "Under the raised floor.",
    picture: <Room at="underfloor" />,
  },
  {
    label: "Floor level",
    text: "On the floor itself.",
    picture: <Room at="floor" />,
  },
]

export const LANES_ROWS: readonly PictureRow[] = [
  {
    label: "With lanes",
    text: "A tray of this type gets these lanes, and so does the run it is in.",
    picture: (
      <Picture>
        <Dots at={row(8, 3, 3.5)} kind="power" />
        <Dots at={[...tied(44, 2.5), ...tied(64, 2.5)]} kind="copper" />
        <Tray borders={[31]} />
      </Picture>
    ),
  },
  {
    label: "Without",
    text: "The run keeps the lanes it has.",
    picture: (
      <Picture>
        <Tray />
      </Picture>
    ),
  },
]

/** Two sites, each with a new tray; a filled one gets this type. */
function Sites({ one, two }: { one: boolean; two: boolean }) {
  const on = (yes: boolean) =>
    yes ? "stroke-primary" : "stroke-zinc-300 dark:stroke-zinc-600"
  return (
    <Picture>
      <g
        className="stroke-muted-foreground"
        fill="none"
        strokeWidth={1.5}
        strokeLinejoin="round"
      >
        <path d="M6 44V16L22 7L38 16V44Z" />
        <path d="M50 44V16L66 7L82 16V44Z" />
      </g>
      <g strokeWidth={6} strokeLinecap="round">
        <path d="M14 30H30" className={on(one)} />
        <path d="M58 30H74" className={on(two)} />
      </g>
    </Picture>
  )
}

export const DEFAULT_ROWS: readonly PictureRow[] = [
  {
    label: "For all sites",
    text: "A new tray gets this type, at each site without a default of its own.",
    picture: <Sites one two />,
  },
  {
    label: "For one site",
    text: "Only new trays at that site get it.",
    picture: <Sites one two={false} />,
  },
]
