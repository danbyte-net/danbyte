/**
 * Cables lying side by side in sections, seen from the end: what the view,
 * the list and the drag of `components/cable-lay` work on. A section is a
 * lane of a cable tray, or an opening of a cable manager. Lengths are mm,
 * from the left side and up from the floor.
 */

/** A bundle as it is drawn: its strap. */
export interface LaidRing {
  number: number
  id: string | null
  name: string
  x: number
  y: number
  r: number
}

export interface Section {
  id: string
  name: string
  x: number
  width: number
  /** Percent of its area. */
  full: number
  tooFull: boolean
  /** Its cables lie in round bundles. */
  bundled: boolean
  /** A metal divider on its left side. */
  divider: boolean
  cables: readonly { id: string; x: number; y: number; r: number }[]
  rings: readonly LaidRing[]
}

/** What the view and the list show of a cable. */
export interface CableFace {
  id: string
  label: string
  color: string
  /** The reader may not view it: drawn, never named or moved. */
  hidden: boolean
}

/** Where cables are dropped. */
export interface CableTarget {
  section: string
  /** A bundle by its number, a new one, or none: the section has none. */
  bundle: number | "new" | null
}

/** Where a whole bundle is dropped: in front of another, `null` last. */
export interface BundleTarget {
  section: string
  before: number | null
}

/** How far past the strap of a bundle still counts as on it (mm). */
const NEAR_MM = 2

export function sectionAt(
  sections: readonly Section[],
  x: number
): Section | undefined {
  return sections.find((s) => x < s.x + s.width) ?? sections.at(-1)
}

export function cableTarget(
  sections: readonly Section[],
  x: number,
  y: number
): CableTarget | null {
  const s = sectionAt(sections, x)
  if (!s) return null
  if (!s.bundled) return { section: s.id, bundle: null }
  const ring = s.rings
    .map((r) => ({ r, d: Math.hypot(r.x - x, r.y - y) - r.r }))
    .filter((h) => h.d <= NEAR_MM)
    .sort((a, b) => a.d - b.d)[0]
  return { section: s.id, bundle: ring ? ring.r.number : "new" }
}

/** Null where a bundle would stay where it is. */
export function bundleTarget(
  sections: readonly Section[],
  from: { section: string; bundle: number },
  x: number,
  y: number
): BundleTarget | null {
  const s = sectionAt(sections, x)
  if (!s) return null
  if (s.id !== from.section) return { section: s.id, before: null }
  // The bundle the pointer is nearest to, along its row.
  const near = [...s.rings].sort(
    (a, b) =>
      Math.max(0, Math.abs(a.y - y) - a.r) -
        Math.max(0, Math.abs(b.y - y) - b.r) ||
      Math.abs(a.x - x) - Math.abs(b.x - x)
  )[0] as LaidRing | undefined
  if (!near || near.number === from.bundle) return null
  const next = s.rings[s.rings.indexOf(near) + 1] as LaidRing | undefined
  const before = x < near.x ? near.number : (next?.number ?? null)
  const after = s.rings[s.rings.findIndex((r) => r.number === from.bundle) + 1]
  if (
    before === from.bundle ||
    before === ((after as LaidRing | undefined)?.number ?? null)
  )
    return null
  return { section: s.id, before }
}

/** A bundle's name, or its number. */
export const bundleName = (b: { number: number; name: string }) =>
  b.name || `Bundle ${b.number}`
