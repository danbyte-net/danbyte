// The personal sidebar layout (#285): which sections and entries a user has
// hidden, and the order they put sections (and entries within a section) in.
//
// Stored server-side as the `sidebar` user preference (auth_api.sidebar_prefs).
// Only ids are saved, never a snapshot of the menu: the layout is merged over
// the menu the app ships, so a page added in a later release appears for
// everyone - in its shipped position, shown - instead of staying hidden.
// Hiding is a menu convenience only; routes and permissions are unaffected.

import { currentUrl } from "@/lib/moved-pages"

export interface SidebarLayout {
  v: 1
  /** Section ids in the user's order. */
  order: string[]
  /** Hidden section ids and entry ids (entry id = its URL). */
  hidden: string[]
  /** Section id → entry ids in the user's order. */
  items: Record<string, string[]>
  /** What the user keeps at the bottom (#589), in their order: section ids and
   * single entry ids. Absent, like `main`, in a layout saved before there was
   * a bottom: what ships there is there. */
  bottom?: string[]
  /** What ships at the bottom and the user moved up among the rest. */
  main?: string[]
}

export const EMPTY_LAYOUT: SidebarLayout = {
  v: 1,
  order: [],
  hidden: [],
  items: {},
}

/** Ids, each once. A page that moved since has the address it has now. */
const strings = (v: unknown): string[] =>
  Array.isArray(v)
    ? [
        ...new Set(
          v.filter((x): x is string => typeof x === "string").map(currentUrl)
        ),
      ]
    : []

/** A stored value as a layout, or null when there is none (or it is not one
 * this client understands - the menu then shows as shipped). */
export function parseLayout(raw: unknown): SidebarLayout | null {
  if (!raw || typeof raw !== "object") return null
  const r = raw as Record<string, unknown>
  if (r.v !== 1) return null
  const items: Record<string, string[]> = {}
  if (r.items && typeof r.items === "object" && !Array.isArray(r.items)) {
    for (const [k, v] of Object.entries(r.items)) items[k] = strings(v)
  }
  const out: SidebarLayout = {
    v: 1,
    order: strings(r.order),
    hidden: strings(r.hidden),
    items,
  }
  const bottom = strings(r.bottom)
  const main = strings(r.main)
  if (bottom.length) out.bottom = bottom
  if (main.length) out.main = main
  return out
}

/**
 * The shipped ids in the saved order. Ids the saved order does not know
 * (pages added since it was saved) keep their shipped place: each lands right
 * after the shipped id before it, or first when nothing precedes it. Saved
 * ids that no longer exist are dropped.
 */
export function mergeOrder(shipped: string[], saved: string[]): string[] {
  const known = new Set(shipped)
  const out = saved.filter((id, i) => known.has(id) && saved.indexOf(id) === i)
  const placed = new Set(out)
  shipped.forEach((id, i) => {
    if (placed.has(id)) return
    let at = 0
    for (let j = i - 1; j >= 0; j--) {
      const k = out.indexOf(shipped[j])
      if (k >= 0) {
        at = k + 1
        break
      }
    }
    out.splice(at, 0, id)
    placed.add(id)
  })
  return out
}

export interface LayoutItem {
  id: string
  /** Ships at the bottom, as a row of its own. */
  bottom?: boolean
}
export interface LayoutCluster<TItem extends LayoutItem = LayoutItem> {
  label?: string
  items: TItem[]
}
export interface LayoutSection<TItem extends LayoutItem = LayoutItem> {
  id: string
  /** Ships at the bottom. */
  bottom?: boolean
  clusters: LayoutCluster<TItem>[]
}

/** Sections and entries in the layout's order, hidden ones included - what
 * the Preferences editor lists. Entries reorder inside their cluster only, so
 * a sub-heading never ends up over another cluster's pages. */
export function orderSections<
  TItem extends LayoutItem,
  TSection extends LayoutSection<TItem>,
>(sections: TSection[], layout: SidebarLayout | null): TSection[] {
  if (!layout) return sections
  const byId = new Map(sections.map((s) => [s.id, s]))
  return mergeOrder(
    sections.map((s) => s.id),
    layout.order
  ).map((id) => {
    const section = byId.get(id)!
    const saved = layout.items[id] as string[] | undefined
    if (!saved?.length) return section
    return {
      ...section,
      clusters: section.clusters.map((c) => {
        const byItem = new Map(c.items.map((i) => [i.id, i]))
        return {
          ...c,
          items: mergeOrder(
            c.items.map((i) => i.id),
            saved
          ).map((iid) => byItem.get(iid)!),
        }
      }),
    }
  })
}

/** One row of the bottom: a whole section, or a single page. */
export type BottomRow<
  TItem extends LayoutItem = LayoutItem,
  TSection extends LayoutSection<TItem> = LayoutSection<TItem>,
> =
  | { kind: "section"; id: string; section: TSection }
  | { kind: "page"; id: string; item: TItem; from: TSection }

export interface PlacedSidebar<
  TItem extends LayoutItem = LayoutItem,
  TSection extends LayoutSection<TItem> = LayoutSection<TItem>,
> {
  /** The part that scrolls. */
  main: TSection[]
  /** What stays at the bottom, above the signed-in user. */
  bottom: BottomRow<TItem, TSection>[]
}

/** Where a section or an entry is: the user's word, else where it ships. */
function atBottom(
  layout: SidebarLayout | null,
  x: { id: string; bottom?: boolean }
): boolean {
  if (layout?.bottom?.includes(x.id)) return true
  return !!x.bottom && !layout?.main?.includes(x.id)
}

/**
 * The menu in its two parts, hidden rows included - what the Preferences
 * editor lists. A page kept at the bottom on its own leaves its section; one
 * whose section is at the bottom anyway can still have its own row there.
 */
export function placeSections<
  TItem extends LayoutItem,
  TSection extends LayoutSection<TItem>,
>(
  sections: TSection[],
  layout: SidebarLayout | null
): PlacedSidebar<TItem, TSection> {
  const main: TSection[] = []
  const rows: BottomRow<TItem, TSection>[] = []
  const pages: BottomRow<TItem, TSection>[] = []
  for (const s of orderSections<TItem, TSection>(sections, layout)) {
    const rest: TSection = {
      ...s,
      clusters: s.clusters
        .map((c) => ({
          ...c,
          items: c.items.filter((i) => !atBottom(layout, i)),
        }))
        .filter((c) => c.items.length > 0),
    }
    for (const item of s.clusters.flatMap((c) => c.items))
      if (atBottom(layout, item))
        pages.push({ kind: "page", id: item.id, item, from: s })
    if (rest.clusters.length === 0) continue
    if (atBottom(layout, s))
      rows.push({ kind: "section", id: s.id, section: rest })
    else main.push(rest)
  }
  const all = [...rows, ...pages]
  const byId = new Map(all.map((r) => [r.id, r]))
  return {
    main,
    bottom: mergeOrder(
      all.map((r) => r.id),
      layout?.bottom ?? []
    ).map((id) => byId.get(id)!),
  }
}

/** The menu to render, in its two parts: ordered, with everything hidden
 * dropped. A page with its own row at the bottom answers to its own switch,
 * not to its section's. */
export function placeSidebar<
  TItem extends LayoutItem,
  TSection extends LayoutSection<TItem>,
>(
  sections: TSection[],
  layout: SidebarLayout | null
): PlacedSidebar<TItem, TSection> {
  const placed = placeSections<TItem, TSection>(sections, layout)
  const shown = (s: TSection[]) =>
    dropHidden<TItem, TSection>(s, layout?.hidden ?? [])
  const hidden = new Set(layout?.hidden)
  return {
    main: shown(placed.main),
    bottom: placed.bottom.flatMap((r): BottomRow<TItem, TSection>[] =>
      r.kind === "page"
        ? hidden.has(r.id)
          ? []
          : [r]
        : shown([r.section]).map((section) => ({ ...r, section }))
    ),
  }
}

/** The menu as one list, without a bottom: ordered, with everything hidden
 * dropped. What was put at the bottom is in its usual place. */
export function listSidebar<
  TItem extends LayoutItem,
  TSection extends LayoutSection<TItem>,
>(sections: TSection[], layout: SidebarLayout | null): TSection[] {
  return dropHidden<TItem, TSection>(
    orderSections<TItem, TSection>(sections, layout),
    layout?.hidden ?? []
  )
}

function dropHidden<
  TItem extends LayoutItem,
  TSection extends LayoutSection<TItem>,
>(sections: TSection[], ids: string[]): TSection[] {
  if (ids.length === 0) return sections
  const hidden = new Set(ids)
  return sections
    .filter((s) => !hidden.has(s.id))
    .map((s) => ({
      ...s,
      clusters: s.clusters
        .map((c) => ({ ...c, items: c.items.filter((i) => !hidden.has(i.id)) }))
        .filter((c) => c.items.length > 0),
    }))
    .filter((s) => s.clusters.length > 0)
}

/** The layout with `id` shown or hidden. Ids not on the current menu (a page
 * the user cannot see right now) are kept as they were. */
export function setHidden(
  layout: SidebarLayout | null,
  id: string,
  hide: boolean
): SidebarLayout {
  const base = layout ?? EMPTY_LAYOUT
  const rest = base.hidden.filter((h) => h !== id)
  return { ...base, hidden: hide ? [...rest, id] : rest }
}

/** The layout with sections in `order`. */
export function setSectionOrder(
  layout: SidebarLayout | null,
  order: string[]
): SidebarLayout {
  return { ...(layout ?? EMPTY_LAYOUT), order }
}

/** The layout with one section's entries in `order`. */
export function setItemOrder(
  layout: SidebarLayout | null,
  sectionId: string,
  order: string[]
): SidebarLayout {
  const base = layout ?? EMPTY_LAYOUT
  return { ...base, items: { ...base.items, [sectionId]: order } }
}

/**
 * The layout with `row` at the bottom - before `before`, else last - given the
 * ids `shown` there now. Ids kept there that this menu does not have (another
 * tenant's plugin, a page the user cannot see right now) stay kept.
 */
export function moveToBottom(
  layout: SidebarLayout | null,
  shown: string[],
  row: string,
  before?: string
): SidebarLayout {
  const base = layout ?? EMPTY_LAYOUT
  const ids = shown.filter((id) => id !== row)
  const at = before ? ids.indexOf(before) : -1
  ids.splice(at < 0 ? ids.length : at, 0, row)
  return withBottom(
    base,
    ids,
    (base.main ?? []).filter((id) => id !== row)
  )
}

/** The layout with the bottom in the order of `ids`. */
export function setBottomOrder(
  layout: SidebarLayout | null,
  ids: string[]
): SidebarLayout {
  const base = layout ?? EMPTY_LAYOUT
  return withBottom(base, ids, base.main ?? [])
}

/** The layout with `row` back among the rest: a section on its own, a page in
 * its section. */
export function moveToMain(
  layout: SidebarLayout | null,
  shown: string[],
  row: string
): SidebarLayout {
  const base = layout ?? EMPTY_LAYOUT
  return withBottom(
    { ...base, bottom: (base.bottom ?? []).filter((id) => id !== row) },
    shown.filter((id) => id !== row),
    [...(base.main ?? []).filter((id) => id !== row), row]
  )
}

function withBottom(
  base: SidebarLayout,
  ids: string[],
  main: string[]
): SidebarLayout {
  const unseen = (base.bottom ?? []).filter((id) => !ids.includes(id))
  return { ...base, bottom: [...ids, ...unseen], main }
}
