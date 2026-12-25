/**
 * What this browser keeps of somebody's work: names, notes and texts of
 * records. It belongs to one person in one tenant, so every such key in
 * localStorage ends with both, and what a tab holds in sessionStorage goes when
 * somebody else or another tenant comes. Plain view settings - a width, a
 * theme, what is folded - need none of this.
 *
 * docs/architecture/hardening.md#browser-storage has the list.
 */

/** Which person and tenant, as a key ends; null when either is unknown. */
export function whoseKey(user?: number, tenant?: string): string | null {
  return user && tenant ? `:${user}:${tenant}` : null
}

let person: number | undefined
let whose: string | null = null

/** Read what `key` holds for them; null when nothing, or nobody is known. */
export function readKept<T>(key: string, of = whose): T | null {
  if (!of) return null
  try {
    return JSON.parse(localStorage.getItem(key + of) ?? "null") as T | null
  } catch {
    return null
  }
}

/** Keep `value` for them; null forgets it. */
export function writeKept(key: string, value: unknown, of = whose): void {
  if (!of) return
  try {
    if (value === null) localStorage.removeItem(key + of)
    else localStorage.setItem(key + of, JSON.stringify(value))
  } catch {
    // Storage full or blocked. An older copy must not pass for the new one.
    try {
      localStorage.removeItem(key + of)
    } catch {
      /* nothing is kept */
    }
  }
}

// ── The tab ─────────────────────────────────────────────────────────────────

const TAB_KEY = "danbyte-tab-of"
/** Keys, and starts of keys, in sessionStorage that hold somebody's work. The
 * terminals see to their own (lib/terminal-sessions.ts). */
const OF_THE_TAB = [
  "danbyte-change-set",
  "danbyte.blueprintDraft",
  "danbyte.formDraft:",
]
const clears = new Set<() => void>()

/** Be told when the tab's work goes, to drop the copy in memory. */
export function onTabCleared(fn: () => void): void {
  clears.add(fn)
}

/** Somebody signs out: what this tab holds goes, and the next one is new. */
export function signedOut(): void {
  clearTab()
  person = undefined
  whose = null
}

function clearTab(): void {
  try {
    for (const key of Object.keys(sessionStorage))
      if (OF_THE_TAB.some((k) => key.startsWith(k)))
        sessionStorage.removeItem(key)
  } catch {
    /* storage blocked: only the memory below */
  }
  clears.forEach((fn) => fn())
}

/**
 * Who works in this tab, each time the server says so.
 *
 * The tenant counts from the load of the page, as the page itself does: when
 * another tab switches, this one still shows the old tenant's data and must not
 * keep it under the new one. Switching here loads the page anew.
 */
export function keptFor(user?: number, tenant?: string): void {
  const now = whoseKey(user, tenant)
  if (!now || user === person) return
  person = user
  whose = now
  dropShared()
  try {
    const before = sessionStorage.getItem(TAB_KEY)
    if (before && before !== now) clearTab()
    sessionStorage.setItem(TAB_KEY, now)
  } catch {
    /* storage blocked: the tab holds nothing */
  }
}

// ── Before 0.22 ─────────────────────────────────────────────────────────────

/** Keys that everybody at this browser shared. Nothing in them says whose they
 * are, so they go. */
const SHARED = [
  "danbyte-search-recent-queries",
  "danbyte-search-recent-hits",
  "danbyte-dashboard-widgets",
  "site-map:hidden",
  "app-map:hidden",
  "site-map:groups",
  "topology:groups",
  "topology:routing:folds",
]
const SHARED_START = "danbyte.connect.username."
const REPORT_START = "object-report:"

function dropShared(): void {
  try {
    for (const key of Object.keys(localStorage)) {
      if (SHARED.includes(key)) localStorage.removeItem(key)
      else if (key.startsWith(SHARED_START) && !/:\d+:/.test(key))
        localStorage.removeItem(key)
      else if (key.startsWith(REPORT_START)) dropFields(key, ["coverProject"])
      else if (key === "danbyte-topology-display")
        dropFields(key, ["roleOrder", "roleBonds", "roleDistance"])
    }
  } catch {
    /* storage blocked: nothing was kept */
  }
}

/** The settings stay for everybody; the names among them go. */
function dropFields(key: string, fields: string[]): void {
  try {
    const all = JSON.parse(localStorage.getItem(key) ?? "null") as Record<
      string,
      unknown
    > | null
    if (!all || !fields.some((f) => f in all)) return
    const rest = Object.entries(all).filter(([k]) => !fields.includes(k))
    localStorage.setItem(key, JSON.stringify(Object.fromEntries(rest)))
  } catch {
    localStorage.removeItem(key)
  }
}
