// The bar of a detail page whose tabs sit in groups (#586): what stands on it,
// and what still fits. The drawing is components/grouped-tabs.tsx.

/** The group with the paperwork of an object, always the last one: Contacts,
 * Documents, Planning, Journal, Change log. */
export const RECORDS = "Records"

export interface GroupableTab {
  value: string
  label: React.ReactNode
  /** The group whose menu holds this tab. None = a plain tab on the bar. */
  group?: string
}

export type BarEntry<T extends GroupableTab> =
  | { kind: "tab"; key: string; tab: T; pinned: boolean }
  | { kind: "group"; key: string; name: string; tabs: T[] }

/** The tab a group is named after (Components), if there is one. Such a group
 * reads as that tab with a few more behind it: its name opens that tab. */
export function mainTab<T extends GroupableTab>(
  group: string,
  tabs: readonly T[]
): T | undefined {
  return tabs.find((t) => t.group === group && t.label === group)
}

/**
 * The bar, left to right: the plain tabs and the groups in the order the page
 * lists them, with the person's pinned tabs right before the first group that
 * is only a menu. A pinned tab leaves its group, and a group of one is that
 * tab itself.
 */
export function buildBar<T extends GroupableTab>(
  tabs: readonly T[],
  pins: readonly string[]
): BarEntry<T>[] {
  const pinned = pins
    .map((value) => tabs.find((t) => t.value === value && t.group))
    .filter((t): t is T => !!t)
  const bar: BarEntry<T>[] = []
  const seen = new Set<string>()
  let pinsAt = -1
  for (const tab of tabs) {
    if (!tab.group) {
      bar.push({ kind: "tab", key: tab.value, tab, pinned: false })
      continue
    }
    if (pinsAt < 0 && !mainTab(tab.group, tabs)) pinsAt = bar.length
    if (seen.has(tab.group)) continue
    seen.add(tab.group)
    const members = tabs.filter(
      (t) => t.group === tab.group && !pinned.includes(t)
    )
    if (members.length > 1)
      bar.push({
        kind: "group",
        key: `group:${tab.group}`,
        name: tab.group,
        tabs: members,
      })
    else if (members.length === 1)
      bar.push({
        kind: "tab",
        key: members[0].value,
        tab: members[0],
        pinned: false,
      })
  }
  if (pinned.length)
    bar.splice(
      pinsAt < 0 ? bar.length : pinsAt,
      0,
      ...pinned.map((tab) => ({
        kind: "tab" as const,
        key: tab.value,
        tab,
        pinned: true,
      }))
    )
  return bar
}

export function entryHolds<T extends GroupableTab>(
  entry: BarEntry<T>,
  value: string
): boolean {
  return entry.kind === "tab"
    ? entry.tab.value === value
    : entry.tabs.some((t) => t.value === value)
}

/**
 * Which entries don't fit and go in the More menu, by index. The bar fills
 * from the left and everything after the first entry without room goes, except
 * the one with the open tab: that always stays.
 */
export function overflowing(
  widths: readonly number[],
  active: number,
  room: number,
  moreWidth: number,
  gap: number
): number[] {
  const total = widths.reduce((sum, w) => sum + w + gap, -gap)
  // No room at all is a bar that isn't drawn yet, not one that is full.
  if (room <= 0 || total <= room) return []
  let left = room - moreWidth - (active >= 0 ? widths[active] + gap : 0)
  let full = false
  const out: number[] = []
  widths.forEach((w, i) => {
    if (i === active) return
    if (!full && w + gap <= left) left -= w + gap
    else {
      full = true
      out.push(i)
    }
  })
  return out
}

export interface Point {
  x: number
  y: number
}

/** Whether the pointer, having left a button at `from`, is on its way into
 * the menu below it: inside the triangle between that point and the menu's
 * two top corners. */
export function headingInto(
  from: Point,
  at: Point,
  menu: { left: number; right: number; top: number }
): boolean {
  if (at.y <= from.y || menu.top <= from.y) return false
  const way = (at.y - from.y) / (menu.top - from.y)
  return (
    at.x >= from.x + (menu.left - from.x) * way &&
    at.x <= from.x + (menu.right - from.x) * way
  )
}
