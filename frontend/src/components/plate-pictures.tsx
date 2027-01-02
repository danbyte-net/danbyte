import type { ReactNode } from "react"

import type { CabinetDuct, CabinetHole, CabinetHoleSide } from "@/lib/api"

// The plate editor's small pictures: which way a duct runs, and which side of
// the cabinet a hole is in and what its two distances measure.

// size-auto: a menu row makes any other svg an icon's size.
const Picture = ({ children }: { children: ReactNode }) => (
  <svg
    viewBox="0 0 88 50"
    width={88}
    height={50}
    className="size-auto shrink-0 rounded-md border border-border bg-muted/40"
    aria-hidden
  >
    {children}
  </svg>
)

const MEASURE = "stroke-sky-500"

/** The plate with a device rail, and a duct across it or down its edge. */
function DuctPicture({ way }: { way: CabinetDuct["orientation"] }) {
  const flat = way === "horizontal"
  return (
    <Picture>
      <rect
        x={24}
        y={5}
        width={40}
        height={40}
        className="fill-background stroke-muted-foreground/60"
      />
      <rect
        x={flat ? 26 : 35}
        y={31}
        width={flat ? 36 : 27}
        height={4}
        className="fill-muted-foreground/40"
      />
      <rect
        x={flat ? 24 : 26}
        y={flat ? 14 : 5}
        width={flat ? 40 : 6}
        height={flat ? 6 : 40}
        className="fill-sky-500/30 stroke-sky-500"
      />
    </Picture>
  )
}

export const DUCT_PICTURES: Record<CabinetDuct["orientation"], ReactNode> = {
  horizontal: <DuctPicture way="horizontal" />,
  vertical: <DuctPicture way="vertical" />,
}

// A cabinet seen from the front, from a little above and to the right.
const FRONT = "M22 15H50V45H22Z"
const TOP = "M22 15L34 5H62L50 15Z"
const RIGHT = "M50 15L62 5V35L50 45Z"
const HIDDEN = "M34 5V35H62M34 35L22 45"

/** Each side: its outline in the picture, and a hole in it. */
const SIDES: Record<CabinetHoleSide, { face: string; hole: string }> = {
  top: { face: TOP, hole: "M39 10a4 2 0 1 0 8 0a4 2 0 1 0 -8 0" },
  bottom: {
    face: "M22 45L34 35H62L50 45Z",
    hole: "M39 40a4 2 0 1 0 8 0a4 2 0 1 0 -8 0",
  },
  left: {
    face: "M22 15L34 5V35L22 45Z",
    hole: "M26 25a2 4 0 1 0 4 0a2 4 0 1 0 -4 0",
  },
  right: { face: RIGHT, hole: "M54 25a2 4 0 1 0 4 0a2 4 0 1 0 -4 0" },
  rear: {
    face: "M34 5H62V35H34Z",
    hole: "M45 20a3.5 3.5 0 1 0 7 0a3.5 3.5 0 1 0 -7 0",
  },
}

function SidePicture({ side }: { side: CabinetHoleSide }) {
  const { face, hole } = SIDES[side]
  return (
    <Picture>
      <path
        d={`${FRONT}${TOP}${RIGHT}`}
        className="fill-none stroke-muted-foreground/60"
      />
      <path
        d={HIDDEN}
        strokeDasharray="2 2"
        className="fill-none stroke-muted-foreground/50"
      />
      <path d={face} className="fill-sky-500/25 stroke-sky-500" />
      <path d={hole} className="fill-foreground" />
    </Picture>
  )
}

export const SIDE_PICTURES: Record<CabinetHoleSide, ReactNode> = {
  top: <SidePicture side="top" />,
  bottom: <SidePicture side="bottom" />,
  left: <SidePicture side="left" />,
  right: <SidePicture side="right" />,
  rear: <SidePicture side="rear" />,
}

export const SHAPE_PICTURES: Record<CabinetHole["shape"], ReactNode> = {
  round: (
    <Picture>
      <circle cx={44} cy={25} r={11} className="fill-foreground" />
    </Picture>
  ),
  rectangular: (
    <Picture>
      <rect x={24} y={15} width={40} height={20} className="fill-foreground" />
    </Picture>
  ),
}

/** One side laid flat, with the hole's two distances. `corner` names the
 * edges they start from. */
function DistancePicture({
  upright,
  rear,
}: {
  upright?: boolean
  rear?: boolean
}) {
  const [w, h] = upright ? [26, 42] : rear ? [40, 42] : [60, 30]
  const x = (88 - w) / 2
  const y = (50 - h) / 2
  const cx = x + w * (upright ? 0.55 : 0.6)
  const cy = y + h * 0.6
  return (
    <Picture>
      <rect
        x={x}
        y={y}
        width={w}
        height={h}
        className="fill-background stroke-muted-foreground/60"
      />
      <circle cx={cx} cy={cy} r={4} className="fill-foreground" />
      <path
        d={`M${x} ${cy}H${cx}M${cx} ${y}V${cy}`}
        fill="none"
        strokeWidth={1.5}
        className={MEASURE}
      />
    </Picture>
  )
}

/** What a hole's two distances measure, for behind an (i). */
export const DISTANCE_PICTURES = [
  {
    label: "Top and bottom",
    text: "Along from the left, across from the back.",
    picture: <DistancePicture />,
  },
  {
    label: "Left and right",
    text: "Along from the top, across from the back.",
    picture: <DistancePicture upright />,
  },
  {
    label: "Rear",
    text: "Along from the left, across from the top.",
    picture: <DistancePicture rear />,
  },
]
