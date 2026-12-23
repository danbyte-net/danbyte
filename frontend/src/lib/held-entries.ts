// Catalog entries an object holds although its site may not use them: one that
// is local to another site (docs/access/site-separation.md). A site's editor
// can't list such an entry, so no picker has it among its options. The
// object's own answer names it (`local_elsewhere`, api/local_use.py), and the
// picker shows that name instead of an empty field.

export interface HeldEntry {
  id: string
  name: string
  /** Null when the reader may not view that site. */
  site: string | null
}

const held = new Map<string, HeldEntry>()

/** Called for every answer of the API. */
export function noteHeldEntries(answer: unknown) {
  if (!answer || typeof answer !== "object") return
  const found = (answer as { local_elsewhere?: Record<string, HeldEntry> })
    .local_elsewhere
  if (found) for (const e of Object.values(found)) held.set(e.id, e)
}

export function heldEntry(id: string | null): HeldEntry | undefined {
  return id ? held.get(id) : undefined
}

export const localTo = (site: string | null) =>
  `Local to ${site ?? "another site"}`
