/** The first and last row on screen, by their place in the body; null on a
 * page short enough to draw whole. */
export function rowsNearScreen(
  body: HTMLTableSectionElement | null
): [number, number] | null {
  const rows = body?.rows
  if (!rows || rows.length <= 200) return null
  // The first row for which `past` holds; rows only go down the page.
  const find = (past: (r: DOMRect) => boolean) => {
    let lo = 0
    let hi = rows.length
    while (lo < hi) {
      const mid = (lo + hi) >> 1
      if (past(rows[mid].getBoundingClientRect())) hi = mid
      else lo = mid + 1
    }
    return lo
  }
  return [find((r) => r.bottom > 0), find((r) => r.top > window.innerHeight)]
}
