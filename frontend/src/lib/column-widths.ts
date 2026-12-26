// Column widths in DataTable: which columns hold a set width, which one takes
// the free space, and the drag that changes one.
//
// The table keeps its automatic layout. A column with a width holds it on its
// header cell (`data-sized` and `--cw`, styles.css); its body cells ask for no
// room of their own, so the header alone decides. That is what makes a drag
// cheap: it changes one element, however many rows there are.

import { UNPINNABLE } from "@/lib/column-pins"
import { rowsNearScreen } from "@/lib/rows-near-screen"

/** The narrowest and widest a column can be set to (px). The server refuses
 * anything outside (auth_api/column_prefs.py). */
export const MIN_COLUMN_WIDTH = 48
export const MAX_COLUMN_WIDTH = 2000
/** What one press of an arrow key adds or takes. */
export const COLUMN_WIDTH_STEP = 10

export type ColumnWidths = Record<string, number>

export function clampWidth(px: number): number {
  return Math.round(Math.min(MAX_COLUMN_WIDTH, Math.max(MIN_COLUMN_WIDTH, px)))
}

/** The row tick and the row actions always fit what they hold. */
export const canResize = (id: string) => !UNPINNABLE.has(id)

/** The column that takes the free space instead of the usual one, or null
 * when nothing changes: the flex column, else every automatic column, still
 * takes it. `shown` is every column on show, in order. */
export function stretchColumn(
  shown: readonly string[],
  widths: ColumnWidths,
  flexColumn?: string
): string | null {
  const data = shown.filter(canResize)
  if (!data.some((id) => id in widths)) return null
  const auto = data.filter((id) => !(id in widths))
  // Every column has a width: the last one grows past its own, or the row
  // actions would.
  if (!auto.length) return data[data.length - 1]
  if (flexColumn && flexColumn in widths && data.includes(flexColumn))
    return auto[auto.length - 1]
  return null
}

/** The rules that let the body cells of these columns (0-based places) be
 * narrower than what they hold. `table` selects the table. Printing keeps the
 * automatic widths. */
export function cutCellsCss(table: string, places: readonly number[]): string {
  if (!places.length) return ""
  // A row that is one wide cell (a group's name, "No results.") is left alone.
  const cell = `${table}>tbody>tr>td:not([colspan]):is(${places
    .map((i) => `:nth-child(${i + 1})`)
    .join(",")})`
  return `@media screen{
${cell}{width:auto;max-width:0;overflow:hidden;text-overflow:ellipsis}
${cell}>:is(div,span,p):not([data-slot=badge]){max-width:100%;overflow:hidden;text-overflow:ellipsis}
${cell}>.whitespace-normal{white-space:nowrap}
${cell}>.flex-wrap{flex-wrap:nowrap}
${cell}>:is(.flex,.inline-flex)>:is(a,span,div){min-width:0;text-overflow:ellipsis}
${cell}>:is(.flex,.inline-flex)>:is(a,span):not([data-slot=badge]){overflow:hidden}
}`
}

export interface WidthDrag {
  /** The pointer moved this far (px) from where the drag began. */
  move: (dx: number) => void
  /** Take the drag's own styles away; the width it ended at. */
  end: () => number
}

/** Rows laid out above and below the screen while a width is dragged. */
const NEAR_ROWS = 40

/** On a long page most of the work of a drag is rows nobody sees: they are
 * left out until it ends, with room kept for them so nothing scrolls. */
function farRowsCss(table: string, body: HTMLTableSectionElement | null) {
  const near = rowsNearScreen(body)
  if (!body || !near) return ""
  const first = Math.max(0, near[0] - NEAR_ROWS)
  const last = Math.min(body.rows.length - 1, near[1] + NEAR_ROWS)
  const box = body.getBoundingClientRect()
  const above = body.rows[first].getBoundingClientRect().top - box.top
  const below = box.bottom - body.rows[last].getBoundingClientRect().bottom
  const row = `${table}>tbody`
  return `${row}>tr:is(:nth-child(-n+${first}),:nth-child(n+${last + 2})){display:none}
${row}::before,${row}::after{content:"";display:table-row}
${row}::before{height:${above}px}
${row}::after{height:${below}px}`
}

/** Start changing the width of the column under `th`, a leaf header cell. The
 * drag styles the page directly and renders nothing; the caller saves the
 * width `end` returns.
 *
 * One other column gives or takes the room, after this one if there is any,
 * so that the edge stays under the pointer. The rest are held as they are.
 * Afterwards the free space goes where it always goes. */
export function startWidthDrag(th: HTMLElement): WidthDrag {
  const table = th.closest("table")!
  const heads = [...th.parentElement!.children] as HTMLElement[]
  const at = heads.indexOf(th)
  const start = th.getBoundingClientRect().width
  const giver = (among: HTMLElement[]) => {
    const auto = among.filter(
      (h) => canResize(h.dataset.col ?? "") && h.dataset.sized !== ""
    )
    return auto.find((h) => h.classList.contains("w-full")) ?? auto.at(-1)
  }
  const gives = giver(heads.slice(at + 1)) ?? giver(heads.slice(0, at))
  const held = heads
    .filter((h) => h !== th && h !== gives && h.dataset.sized !== "")
    .map((h) => ({ h, width: h.getBoundingClientRect().width }))

  // What each header cell had, to put back at the end.
  const before = [th, ...held.map((x) => x.h)].map((h) => ({
    h,
    sized: h.dataset.sized,
    cw: h.style.getPropertyValue("--cw"),
  }))

  const style = document.createElement("style")
  const pinStyle = document.createElement("style")
  const own = "table[data-width-drag]"
  const heldCells = held
    .map(({ h }) => `:nth-child(${heads.indexOf(h) + 1})`)
    .join(",")
  style.textContent = [
    farRowsCss(own, table.tBodies.item(0)),
    cutCellsCss(own, [at]),
    heldCells &&
      `${own}>tbody>tr>td:not([colspan]):is(${heldCells}){width:auto}`,
  ].join("\n")
  table.setAttribute("data-width-drag", "")
  document.head.append(style, pinStyle)

  const hold = (h: HTMLElement, width: number, sized = "") => {
    h.style.setProperty("--cw", `${width}px`)
    h.dataset.sized = sized
  }
  held.forEach(({ h, width }) => hold(h, width))
  // Nothing else can take the free space: it stays with this one.
  hold(th, start, gives ? "" : "fill")

  // Pinned columns after a pinned one stick further along as it grows.
  const pinsAfter = th.hasAttribute("data-pinned")
    ? heads.flatMap((h, i) =>
        i > at && h.hasAttribute("data-pinned")
          ? [{ place: i + 1, left: parseFloat(h.style.left) || 0 }]
          : []
      )
    : []

  let width = start
  let frame = 0
  const paint = () => {
    frame = 0
    th.style.setProperty("--cw", `${width}px`)
    if (pinsAfter.length)
      pinStyle.textContent = pinsAfter
        .map(
          (p) =>
            `${own}>*>tr>:not([colspan]):nth-child(${p.place}){left:${p.left + width - start}px!important}`
        )
        .join("")
  }
  return {
    move(dx) {
      width = clampWidth(start + dx)
      if (!frame) frame = requestAnimationFrame(paint)
    },
    end() {
      if (frame) cancelAnimationFrame(frame)
      for (const { h, sized, cw } of before) {
        if (sized === undefined) delete h.dataset.sized
        else h.dataset.sized = sized
        if (cw) h.style.setProperty("--cw", cw)
        else h.style.removeProperty("--cw")
      }
      table.removeAttribute("data-width-drag")
      style.remove()
      pinStyle.remove()
      return clampWidth(width)
    },
  }
}
