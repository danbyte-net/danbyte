import type { ReactNode } from "react"

import type { PictureRow } from "@/components/cable-lay/picture-tip"

// The small pictures behind the (i)s of the cable manager editor: a manager
// from its front, its fingers at the top, cables as lines.

function Picture({ children }: { children: ReactNode }) {
  return (
    <svg
      viewBox="0 0 88 50"
      width={88}
      height={50}
      aria-hidden
      className="shrink-0"
    >
      <g
        fill="none"
        strokeWidth={1.5}
        strokeLinecap="round"
        className="stroke-muted-foreground"
      >
        <path d="M10 20V42H78V20" strokeLinejoin="round" />
        {[27, 44, 61].map((x) => (
          <path key={x} d={`M${x} 20V29`} />
        ))}
      </g>
      {children}
    </svg>
  )
}

const CABLE = "fill-none stroke-sky-500"
const ARROW = "fill-none stroke-foreground"

export const ARRANGE_ROWS: readonly PictureRow[] = [
  {
    label: "Opening",
    text: "Drag a cable to another opening. The ones it can use light up.",
    picture: (
      <Picture>
        <path d="M18.5 4V36H78" strokeWidth={2.5} className={CABLE} />
        <path
          d="M24 12H51M47 9L51 12L47 15"
          strokeWidth={1.5}
          className={ARROW}
        />
      </Picture>
    ),
  },
  {
    label: "Way out",
    text: "Pull a cable a little to the left or the right, or drag it onto a brush to lead it to the rear. Its route changes with it.",
    picture: (
      <Picture>
        <path d="M44 4V35H78" strokeWidth={2.5} className={CABLE} />
        <path
          d="M36 35H14M18 32L14 35L18 38"
          strokeWidth={1.5}
          className={ARROW}
        />
      </Picture>
    ),
  },
  {
    label: "Bundle",
    text: "Cables that leave together have a strap. Pull the strap to the other side to move them all. Choose cables and use Move to… to put them in another bundle.",
    picture: (
      <svg
        viewBox="0 0 88 50"
        width={88}
        height={50}
        aria-hidden
        className="shrink-0"
      >
        <g className="fill-sky-500">
          {[
            [44, 25],
            [52, 25],
            [36, 25],
            [48, 18],
            [40, 18],
            [48, 32],
            [40, 32],
          ].map(([x, y]) => (
            <circle key={`${x} ${y}`} cx={x} cy={y} r={3.8} />
          ))}
        </g>
        <circle cx={44} cy={25} r={13} strokeWidth={1.5} className={ARROW} />
      </svg>
    ),
  },
]
