// Local vs global catalog entries under enhanced site separation
// (docs/access/site-separation.md#local-vs-global-catalog-entries). Pure
// helpers the pickers and forms share; the server enforces the same rules.

export interface Scoped {
  owning_site?: { id: string; name: string } | null
}

/** The entries an object at `siteId` may use: global ones and that site's
 * own. With no site (or separation off) every entry is offered; the server
 * still refuses one the caller may not use. */
export function usableAt<T extends Scoped>(
  rows: readonly T[],
  siteId: string | null | undefined,
  separation: boolean
): T[] {
  if (!separation || !siteId) return [...rows]
  return rows.filter((r) => !r.owning_site || r.owning_site.id === siteId)
}

/** The entries another catalog entry may name - a profile's parent and
 * platform, a label template's targets: a global entry names only global
 * ones (`scope` null), a local one also its own site's. */
export function usableByScope<T extends Scoped>(
  rows: readonly T[],
  scope: string | null,
  separation: boolean
): T[] {
  if (!separation) return [...rows]
  return rows.filter((r) => !r.owning_site || r.owning_site.id === scope)
}

/** The picker heading an entry sits under - "Global" or "Local - <site>" -
 * once local entries are among the options, so the two read apart at a
 * glance. Undefined (no headings) when every option is global. */
export function scopeGroups<T extends Scoped>(
  rows: readonly T[]
): (row: T) => string | undefined {
  const anyLocal = rows.some((r) => !!r.owning_site)
  return (row) =>
    !anyLocal
      ? undefined
      : row.owning_site
        ? `Local - ${row.owning_site.name}`
        : "Global"
}

/** What to say at a picker whose value the object's site may not use: after the
 * site was changed, or picked last. Nothing for a value the object already had
 * at the same site: that one may stay. */
export function localConflict<T extends Scoped & { id: string; name: string }>(
  rows: readonly T[],
  value: string | null,
  site: { id: string | null; name?: string; was?: string | null },
  separation: boolean,
  held?: string | null
): string | undefined {
  if (!separation || !value || !site.id) return undefined
  if (value === held && site.id === site.was) return undefined
  const row = rows.find((r) => r.id === value)
  if (!row?.owning_site || row.owning_site.id === site.id) return undefined
  return `${row.name} is local to ${row.owning_site.name}. Pick another${
    site.name ? ` for ${site.name}` : ""
  }.`
}

/** Picker options for a scoped catalog: usable at `siteId`, local ones
 * grouped apart from the global ones, the site's own first. `value` stays
 * listed when the site may not use it, so the field never reads as empty. */
export function scopedOptions<T extends Scoped & { id: string; name: string }>(
  rows: readonly T[],
  siteId: string | null | undefined,
  separation: boolean,
  extra: (row: T) => Record<string, unknown> = () => ({}),
  value?: string | null
) {
  const usable = usableAt(rows, siteId, separation)
  const group = scopeGroups(usable)
  const local = usable.filter((r) => r.owning_site)
  const global = usable.filter((r) => !r.owning_site)
  const options = [...local, ...global].map((r) => ({
    value: r.id,
    label: r.name,
    group: group(r),
    ...extra(r),
  }))
  const other = value
    ? rows.find((r) => r.id === value && !usable.includes(r))
    : undefined
  return other?.owning_site
    ? [
        ...options,
        {
          value: other.id,
          label: other.name,
          group: undefined,
          note: `Local to ${other.owning_site.name}`,
        },
      ]
    : options
}

/** `owning_site_id` for an entry created from a form at `siteId`: a
 * site-limited user's quick-add lands local to that site; head office's
 * lands global. Empty when separation is off. */
export function quickAddScope(
  siteId: string | null | undefined,
  separation: boolean,
  editableSites: "all" | string[]
): Record<string, string> {
  if (!separation || !siteId || editableSites === "all") return {}
  return editableSites.includes(siteId) ? { owning_site_id: siteId } : {}
}

/** The scope a new entry starts with: a site editor's own site (the first
 * when they have several), head office's "Global" (null). */
export function defaultScope(
  separation: boolean,
  editableSites: "all" | string[]
): string | null {
  if (!separation || editableSites === "all") return null
  return editableSites[0] ?? null
}
