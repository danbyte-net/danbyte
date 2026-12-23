import {
  Bell,
  CalendarClock,
  Columns3,
  Database,
  Gauge,
  GitPullRequest,
  KeyRound,
  Mail,
  Network,
  Plug,
  Server,
  Shield,
  SlidersHorizontal,
  UserCog,
} from "lucide-react"
import type { LucideIcon } from "lucide-react"

import { cardAnchor } from "./card-anchor"
import catalog from "./settings-catalog.json"

/**
 * Every settings page and card, declared once (#51).
 *
 * The data lives in `settings-catalog.json` because two languages read it:
 * this module builds the sidebar, the hub grid and the search box, and
 * `agents/settings_catalog.py` answers "where do I change X" for the
 * assistant. A TypeScript literal would have meant a second copy in Python
 * and a slow drift between them.
 *
 * Only the icons stay here - they are React components, which JSON cannot
 * hold, and nothing outside the UI needs them.
 *
 * Grouped by **subject**, not by admin tier. Which tier a setting belongs to
 * is a property of the setting, shown as a scope switch on the page itself -
 * it was never a good way to find anything, and it is what made "Email"
 * appear three times.
 */

/** Who may edit a group of settings. A page lists every scope it can serve. */
export type SettingsScope = "user" | "site" | "tenant" | "deployment"

export type SettingsGroupKey = string

export interface SettingsGroup {
  key: SettingsGroupKey
  label: string
}

export interface SettingsPage {
  /** Stable id - also the key its icon is looked up under. */
  key: string
  label: string
  /** One line, shown under the label on the hub tile. */
  description: string
  to: string
  /** None for Preferences: a page of its own, not in this menu. */
  group?: SettingsGroupKey
  /** The levels its cards have, together: who holds one sees the page. */
  scopes: SettingsScope[]
  /** Extra words search should match, beyond label and description. */
  keywords: string[]
  icon: LucideIcon
}

/**
 * One entry per card, so search finds the *setting* rather than the page it
 * sits on: someone looking for "session timeout" should not have to guess
 * that it lives under Security.
 *
 * `label` has to match the card's own `title` exactly - that is what derives
 * the anchor a result links to, and `settings-catalog.test.ts` fails the
 * build if a label here no longer exists in the page it claims.
 */
export interface SettingsCardEntry {
  /** Stable id, unique across the catalog. */
  key: string
  /** The card's title, verbatim. */
  label: string
  description: string
  /** Catalog key of the page it lives on. */
  page: string
  /** The tab it is under, on a page that has tabs. */
  tab?: string
  /** The levels it can be set at, widest first. */
  scopes: SettingsScope[]
  /** Whom it is for, where that is not who may change it: the layout presets
   * are a tenant's, and an administrator of all tenants makes them. */
  level?: SettingsScope
  /** Only a superuser may change it. */
  who?: "superuser"
  /** What the docs say about it, beyond the list of settings
   * (`docs/reference/app-settings.md`), which has every card. */
  docs?: string
  /** Words people use for it that are not on the card. */
  keywords: string[]
  /** Its fields, by their labels. */
  fields?: string[]
  /** A page of its own behind the settings page. */
  to?: string
  /** Addresses it had, which still lead to it. */
  was?: string[]
}

/** What people look for in Settings and is in the menu instead. */
export interface SettingsElsewhere {
  key: string
  label: string
  description: string
  /** Its page, and the tab there. */
  to?: string
  tab?: string
  /** Or the window it is, from the user menu. */
  opens?: "whats-new" | "getting-started"
  keywords: string[]
  /** "admin", "nobody" in particular, or the object type one must be allowed
   * to view. */
  needs: string | string[]
  /** Addresses it had as a settings card. */
  was?: string[]
}

/** The levels a person holds (`useSettingsScopes`). */
export interface HeldScopes {
  user: boolean
  site: boolean
  tenant: boolean
  deployment: boolean
  superuser?: boolean
}

/** Page key → its icon, on the overview. */
const ICONS: Record<string, LucideIcon> = {
  general: SlidersHorizontal,
  email: Mail,
  tables: Columns3,
  devices: Server,
  "sign-in": KeyRound,
  security: Shield,
  people: UserCog,
  changes: GitPullRequest,
  monitoring: Gauge,
  lifecycle: CalendarClock,
  integrations: Plug,
  network: Network,
  updates: Bell,
  backups: Database,
  preferences: UserCog,
}

export const SETTINGS_GROUPS: SettingsGroup[] = catalog.groups

export const SETTINGS_PAGES: SettingsPage[] = catalog.pages.map((page) => ({
  ...(page as Omit<SettingsPage, "icon">),
  icon: ICONS[page.key] ?? SlidersHorizontal,
}))

export const SETTINGS_CARDS = catalog.cards as SettingsCardEntry[]

export const SETTINGS_ELSEWHERE = catalog.elsewhere as SettingsElsewhere[]

/** The pages of the Settings menu for somebody who holds these levels. */
export function visiblePages(held: HeldScopes): SettingsPage[] {
  return SETTINGS_PAGES.filter(
    (p) =>
      p.group &&
      SETTINGS_CARDS.some((c) => c.page === p.key && seesCard(c, held))
  )
}

/** The pages of each group that survive the gate, in catalog order. */
export function groupedPages(pages: SettingsPage[]) {
  return SETTINGS_GROUPS.map((group) => ({
    ...group,
    pages: pages.filter((p) => p.group === group.key),
  })).filter((g) => g.pages.length > 0)
}

/** Where *Settings* goes: the general page of the widest level held. A site's
 * own IT lands on Email, the one page a site has; everybody else on their
 * preferences. */
export function settingsDoor(held: HeldScopes): SettingsPage {
  const key =
    held.deployment || held.tenant
      ? "general"
      : held.site
        ? "email"
        : "preferences"
  return SETTINGS_PAGES.find((p) => p.key === key)!
}

/** The page a card lives on. */
export function pageOf(card: SettingsCardEntry): SettingsPage | undefined {
  return SETTINGS_PAGES.find((p) => p.key === card.page)
}

/** Whether somebody who holds these levels may change a card. */
export const seesCard = (card: SettingsCardEntry, held: HeldScopes) =>
  levelsOf(card, held).length > 0

/** The tab of a page that a card is under, by the anchor links name it with. */
export function tabOfCard(page: string, hash: string): string | undefined {
  return SETTINGS_CARDS.find(
    (c) => c.page === page && cardAnchor(c.label) === hash
  )?.tab
}

/** The levels a card is shown at to somebody who holds these. */
function levelsOf(card: SettingsCardEntry, held: HeldScopes): SettingsScope[] {
  if (card.who === "superuser" && !held.superuser) return []
  return card.scopes.filter((s) => held[s])
}

export interface SettingsTarget {
  to: string
  hash?: string
  search?: { scope?: SettingsScope; tab?: string }
}

const targetOf = (
  card: SettingsCardEntry,
  page: SettingsPage,
  level?: SettingsScope
): SettingsTarget =>
  card.to
    ? { to: card.to }
    : {
        to: page.to,
        hash: cardAnchor(card.label),
        ...(level ? { search: { scope: level } } : {}),
      }

/**
 * The link to a card, by its key: `<Link {...toSetting("lifecycle.eol")}>`.
 * By the key and not by its address, so a card that moves takes every link
 * along. A card opens on the level that counts; `level` asks for another.
 */
export function toSetting(key: string, level?: SettingsScope): SettingsTarget {
  const card = SETTINGS_CARDS.find((c) => c.key === key)
  const page = card && pageOf(card)
  if (!card || !page) throw new Error(`No setting ${key}`)
  return targetOf(card, page, level)
}

/** Where the card is that an address of before led to. */
export function movedTo(
  pathname: string,
  hash: string
): SettingsTarget | undefined {
  const address = `${pathname}#${hash}`
  const card = SETTINGS_CARDS.find((c) => c.was?.includes(address))
  const page = card && pageOf(card)
  if (page) return targetOf(card, page)
  const left = SETTINGS_ELSEWHERE.find((e) => e.was?.includes(address))
  return left?.to ? elsewhereTarget(left.to, left.tab) : undefined
}

/** The window an old address of a card stands for. */
export function opensAt(
  pathname: string,
  hash: string
): SettingsElsewhere["opens"] {
  return SETTINGS_ELSEWHERE.find((e) => e.was?.includes(`${pathname}#${hash}`))
    ?.opens
}

const elsewhereTarget = (to: string, tab?: string): SettingsTarget => ({
  to,
  ...(tab ? { search: { tab } } : {}),
})

/* ── search ──────────────────────────────────────────────────────────────
 *
 * `agents/settings_catalog.py` ranks by the same rules for the assistant;
 * change both.
 */

/** Words that say nothing in "where do I change the logo". */
const NOISE = new Set(
  (
    "the a an is are do does how where what can set change turn for of to in " +
    "on my our we i it this that and with settings setting danbyte not"
  ).split(" ")
)

const split = (text: string) =>
  text
    .toLowerCase()
    .split(/[^\p{L}\p{N}]+/u)
    .filter(Boolean)

function words(query: string): string[] {
  const all = split(query)
  const telling = all.filter((w) => !NOISE.has(w))
  return telling.length ? telling : all
}

interface Findable {
  label: string
  description: string
  keywords: readonly string[]
  fields?: readonly string[]
}

/** Every whole word of the catalog. */
let vocabulary: Set<string> | null = null
function known(word: string): boolean {
  vocabulary ??= new Set(
    [...SETTINGS_CARDS, ...SETTINGS_PAGES, ...SETTINGS_ELSEWHERE].flatMap((e) =>
      [e.label, ...e.keywords].flatMap(split)
    )
  )
  return vocabulary.has(word)
}

/** A word being typed finds the longer one ("cert", certificate). One that is
 * whole already does not ("logo", logout), its own forms apart. */
function begins(word: string, typed: string): boolean {
  if (!word.startsWith(typed)) return false
  return !known(typed) || /^(s|es|ed|ing)$/.test(word.slice(typed.length))
}

/** How well a query fits; 0 is not at all. Every word has to be in the entry,
 * and one in its name counts for more than one behind it. */
export function scoreOf(entry: Findable, query: string): number {
  const parts = words(query)
  if (!parts.length) return 0
  const behind = [...entry.keywords, ...(entry.fields ?? [])]
  const levels: [string[], number][] = [
    [split(entry.label), 30],
    [behind.flatMap(split), 12],
    [split(entry.description), 4],
  ]
  let score = 0
  for (const part of parts) {
    let best = 0
    for (const [has, worth] of levels) {
      if (has.includes(part)) best = Math.max(best, worth + 6)
      else if (has.some((w) => begins(w, part))) best = Math.max(best, worth)
    }
    if (!best) return 0
    score += best
  }
  score /= parts.length
  const asked = parts.join(" ")
  const same = (text: string) => words(text).join(" ") === asked
  if (same(entry.label)) score += 60
  else if (behind.some(same)) score += 24
  return score
}

export interface SettingsHit {
  key: string
  label: string
  description: string
  /** The page a card is on; for a page, what it is about. */
  where: string
  /** Where it is; absent for a window. */
  target?: SettingsTarget
  opens?: SettingsElsewhere["opens"]
}

/**
 * What a query finds, best first: cards, pages, and what lives in the menu
 * instead. Needs two characters: one letter matches most of the catalog.
 *
 * `views` says whether an object type may be viewed, for the menu entries.
 */
export function searchSettings(
  held: HeldScopes,
  query: string,
  views: (objectType: string) => boolean = () => false
): SettingsHit[] {
  if (query.trim().length < 2) return []
  const found: { score: number; hit: SettingsHit }[] = []
  for (const card of SETTINGS_CARDS) {
    const page = pageOf(card)
    const levels = levelsOf(card, held)
    if (!page || !levels.length) continue
    const score = scoreOf(card, query)
    if (score)
      found.push({
        // A card is a closer answer than the page it is on.
        score: score + 2,
        hit: {
          key: card.key,
          label: card.label,
          description: card.description,
          where: page.label,
          target: targetOf(card, page),
        },
      })
  }
  for (const page of SETTINGS_PAGES) {
    if (!page.scopes.some((s) => held[s])) continue
    const score = scoreOf(page, query)
    if (score)
      found.push({
        score,
        hit: {
          key: page.key,
          label: page.label,
          description: page.description,
          where: page.description,
          target: { to: page.to },
        },
      })
  }
  for (const e of SETTINGS_ELSEWHERE) {
    const may = [e.needs]
      .flat()
      .every((n) => n === "nobody" || (n === "admin" ? held.tenant : views(n)))
    if (!may) continue
    const score = scoreOf(e, query)
    if (score)
      found.push({
        score,
        hit: {
          key: e.key,
          label: e.label,
          description: e.description,
          where: e.description,
          target: e.to ? elsewhereTarget(e.to, e.tab) : undefined,
          opens: e.opens,
        },
      })
  }
  return found.sort((a, b) => b.score - a.score).map((f) => f.hit)
}
