/** Px between two cards, across and down. */
export const CARD_GAP = 16

/** A layout this much shorter is worth reading the cards out of order for. */
const WORTH = 24
/** Beyond this many arrangements, take the simple one. */
const MANY = 60_000

/** How many columns there is room for: a card stays between a form's width
 * and about 1000 px. `three`: the width a third column starts at. */
export function columnsFor(width: number, three = 1700): number {
  return width >= three ? 3 : width >= 760 ? 2 : 1
}

/**
 * Which column each card goes to, so that the columns end at about the same
 * height and no column stops half a screen before the next. Cards keep their
 * order within a column. A card of no height draws nothing and takes no room.
 */
export function placeCards(heights: number[], columns: number): number[] {
  const add = (at: number, h: number) => (h > 0 ? at + h + CARD_GAP : at)

  // In reading order, each to the column that is shortest so far.
  const ends = new Array<number>(columns).fill(0)
  const simple = heights.map((h) => {
    const c = ends.indexOf(Math.min(...ends))
    ends[c] = add(ends[c], h)
    return c
  })
  const tallest = Math.max(0, ...ends)
  if (columns < 2 || columns ** heights.length > MANY) return simple

  let best = simple
  let bestEnd = tallest - WORTH
  const at = new Array<number>(columns).fill(0)
  const pick: number[] = []
  const walk = (i: number) => {
    if (i === heights.length) {
      const end = Math.max(...at)
      if (end < bestEnd) {
        bestEnd = end
        best = [...pick]
      }
      return
    }
    for (let c = 0; c < columns; c++) {
      const was = at[c]
      const now = add(was, heights[i])
      if (now < bestEnd) {
        at[c] = now
        pick.push(c)
        walk(i + 1)
        pick.pop()
        at[c] = was
      }
      // The columns still empty are all alike: try one of them.
      if (was === 0) break
    }
  }
  walk(0)
  return best
}

/** The cards laid out in at most `room` columns. A third one is used only when
 * there is enough to fill it: a few cards of unlike height leave less empty in
 * two. */
export function arrangeCards(
  heights: number[],
  room: number
): { count: number; columns: number[] } {
  const cards = heights.filter((h) => h > 0).length
  const count = Math.max(1, Math.min(room, cards))
  const columns = placeCards(heights, count)
  if (count > 2) {
    const ends = new Array<number>(count).fill(0)
    columns.forEach((c, i) => (ends[c] += heights[i]))
    if (Math.min(...ends) < Math.max(...ends) * 0.7)
      return arrangeCards(heights, count - 1)
  }
  return { count, columns }
}
