import type { MenuStyle } from "@/lib/menu-look"

const ROW = 11
/** The sections of the menu: how long each word is. */
const SECTIONS = [26, 34, 22, 30, 24, 32, 20]
/** The section that is open, and the pages in it. */
const OPEN = 2
const PAGES = [24, 30, 20]

/** One row of a menu: its icon, and its name as a bar. */
function Entry({
  x,
  y,
  w,
  on,
}: {
  x: number
  y: number
  w: number
  on?: boolean
}) {
  return (
    <g className={on ? "fill-foreground" : "fill-muted-foreground/45"}>
      <rect x={x} y={y} width={4} height={4} rx={1} />
      <rect x={x + 7} y={y + 0.75} width={w} height={2.5} rx={1.25} />
    </g>
  )
}

/** The pages of the open section, the first one being the page shown. */
function Pages({ x, y }: { x: number; y: number }) {
  return PAGES.map((w, i) => (
    <g key={w}>
      {i === 0 && (
        <>
          <rect
            x={x - 4}
            y={y - 3.5}
            width={44}
            height={9.5}
            rx={2}
            className="fill-muted"
          />
          <rect
            x={x - 4}
            y={y - 1.5}
            width={1.5}
            height={5.5}
            className="fill-primary"
          />
        </>
      )}
      <rect
        x={x}
        y={y + i * ROW}
        width={w}
        height={2.5}
        rx={1.25}
        className={i === 0 ? "fill-foreground" : "fill-muted-foreground/45"}
      />
    </g>
  ))
}

/** A small drawing of Danbyte with this menu: the standard one opens a section
 * in the list, the side panel shows its pages in a column of their own. */
export function MenuPicture({ style }: { style: MenuStyle }) {
  const side = style === "side"
  const edge = side ? 104 : 60
  return (
    <svg
      viewBox="0 0 240 124"
      aria-hidden
      className="block w-full rounded-md border border-border bg-background"
    >
      <rect width={edge} height={124} className="fill-card" />
      <path
        d={`M${edge} 0V124${side ? "M52 0V124" : ""}`}
        className="stroke-border"
        fill="none"
      />
      {/* The tenant at the top, the person at the bottom. */}
      <rect x={8} y={8} width={8} height={8} rx={2} className="fill-primary" />
      <rect
        x={20}
        y={10.75}
        width={22}
        height={2.5}
        rx={1.25}
        className="fill-foreground"
      />
      <circle cx={11} cy={114} r={3} className="fill-muted-foreground/45" />
      <rect
        x={18}
        y={112.75}
        width={20}
        height={2.5}
        rx={1.25}
        className="fill-muted-foreground/45"
      />

      {side && (
        <rect
          x={4}
          y={26 + OPEN * ROW - 3}
          width={44}
          height={10}
          rx={2}
          className="fill-muted"
        />
      )}
      {SECTIONS.slice(0, side ? 7 : 4).map((w, i) => (
        <Entry
          key={w}
          x={8}
          y={26 + (i + (!side && i > OPEN ? PAGES.length : 0)) * ROW}
          w={Math.min(w, 32)}
          on={i === OPEN}
        />
      ))}
      {side ? (
        <>
          <rect
            x={60}
            y={10.75}
            width={20}
            height={2.5}
            rx={1.25}
            className="fill-foreground"
          />
          <Pages x={62} y={27} />
        </>
      ) : (
        <Pages x={18} y={27 + (OPEN + 1) * ROW} />
      )}

      {/* The page: its title and a table. */}
      <rect
        x={edge + 10}
        y={10}
        width={36}
        height={4}
        rx={2}
        className="fill-foreground"
      />
      <rect
        x={edge + 10}
        y={25.5}
        width={240 - edge - 20}
        height={88}
        rx={3}
        className="fill-card stroke-border"
      />
      {[0, 1, 2, 3, 4, 5].map((i) => (
        <g
          key={i}
          className={
            i ? "fill-muted-foreground/30" : "fill-muted-foreground/60"
          }
        >
          {i > 0 && (
            <path
              d={`M${edge + 10} ${25.5 + i * 14.6}H230`}
              className="stroke-border"
            />
          )}
          <rect
            x={edge + 17}
            y={31.5 + i * 14.6}
            width={side ? 26 : 38}
            height={2.5}
            rx={1.25}
          />
          <rect
            x={edge + (side ? 56 : 72)}
            y={31.5 + i * 14.6}
            width={side ? 20 : 30}
            height={2.5}
            rx={1.25}
          />
          <rect
            x={edge + (side ? 90 : 126)}
            y={31.5 + i * 14.6}
            width={side ? 24 : 32}
            height={2.5}
            rx={1.25}
          />
        </g>
      ))}
    </svg>
  )
}
