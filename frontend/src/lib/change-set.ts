import { useSyncExternalStore } from "react"

import { isFormPage, setWorking } from "@/lib/change-set-request"
import type { CollectedIn } from "@/lib/change-set-request"
import { OBJECT_DETAIL_ROUTES } from "@/lib/object-routes"

/**
 * The change set this tab is working in (#582), or none.
 *
 * It belongs to the TAB: sessionStorage, not localStorage and not the server
 * session, because another tab of the same person may be showing live data.
 * While one is set, every write names it (lib/change-set-request.ts) and the
 * server keeps the write in the set or refuses it - no page can write live by
 * not knowing about change sets. The line under the top bar says so.
 */

export interface WorkingSet {
  id: string
  name: string
}

const KEY = "danbyte-change-set"
const UUID = /[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}/gi

let current: WorkingSet | null = null
/** Ids the set makes → the change that makes them. */
let made = new Map<string, string>()
/** The object types a set takes; null until the server said. */
let types: ReadonlySet<string> | null = null
/** Per type it doesn't take, the server's reason. */
let refused: Readonly<Record<string, string>> = {}
let lastCollected = 0
/** The change a form just added, until the app has moved on to it. */
let landing: string | null = null
const listeners = new Set<() => void>()

/** What to do when something happens to the set, given by the line. */
interface Events {
  collected: (where: CollectedIn) => void
  gone: (message: string) => void
}
let events: Events | null = null
export function onChangeSetEvents(next: Events | null): void {
  events = next
}

function emit(): void {
  setWorking(
    current && {
      id: current.id,
      makes: (path) =>
        [...path.matchAll(UUID)].some((m) => made.has(m[0].toLowerCase())),
      collected: (where) => {
        lastCollected = Date.now()
        // Known right away: the form is about to open the new object's page.
        for (const [id, change] of Object.entries(where.new))
          made.set(id, change)
        if (Object.keys(where.new).length && isFormPage(location.pathname))
          landing = where.change
        events?.collected(where)
      },
      gone: (message) => events?.gone(message),
    }
  )
  listeners.forEach((l) => l())
}

/** Work in `set` from now on, or live again. */
export function workIn(set: WorkingSet | null): void {
  current = set
  made = new Map()
  try {
    if (set) sessionStorage.setItem(KEY, JSON.stringify(set))
    else sessionStorage.removeItem(KEY)
  } catch {
    // Storage switched off: the choice lasts until a reload.
  }
  emit()
}

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => {
    listeners.delete(l)
  }
}
const nothing = () => null

/** The set this tab works in, or null. */
export function useWorkingSet(): WorkingSet | null {
  return useSyncExternalStore(subscribe, () => current, nothing)
}

/** The same, outside a component. */
export function workingSet(): WorkingSet | null {
  return current
}

export function useCollectable(): ReadonlySet<string> | null {
  return useSyncExternalStore(subscribe, () => types, nothing)
}

export function setCollectable(
  labels: string[],
  reasons: Record<string, string> = {}
): void {
  types = new Set(labels)
  refused = reasons
  listeners.forEach((l) => l())
}

/** The change making the object `id`, which then exists only in the set. */
export function madeBy(id: string): string | undefined {
  return made.get(id.toLowerCase())
}

/** The change to show instead of the page a form goes to after creating
 * something: that page, a list say, shows live data and not the new object. */
export function landingChange(): string | null {
  return landing && justCollected() ? landing : null
}
export function landed(): void {
  landing = null
}

/** What the server says the set `id` makes. */
export function setMade(id: string, ids: Record<string, string>): void {
  if (current?.id !== id) return
  made = new Map(Object.entries(ids))
  listeners.forEach((l) => l())
}

/** The id of the toast that says a write went into the set. */
export const CHANGE_SET_TOAST = "change-set"

/** A write went into the set a moment ago: a page's "Device created" would be
 * a lie now (components/ui/sonner.tsx leaves it out). */
export function justCollected(): boolean {
  return !!current && Date.now() - lastCollected < 3000
}

// ── What a page can add ─────────────────────────────────────────────────────

/** Pages that only save what a change set never takes. */
const NEVER =
  /^\/(settings|users|groups|permissions|jobs|scripts|plugins)(\/|$)/

const TYPE_OF_PAGE = new Map([
  ...Object.entries(OBJECT_DETAIL_ROUTES).map(
    ([label, to]): [string, string] => [to.replace("/$id", ""), label]
  ),
  // Lists whose objects have no page of their own.
  ["/bgp-instances", "routing.bgpinstance"],
  ["/ospf-instances", "routing.ospfinstance"],
  ["/isis-instances", "routing.isisinstance"],
  ["/eigrp-instances", "routing.eigrpinstance"],
  ["/vteps", "routing.vtep"],
  ["/device-dependencies", "api.devicedependency"],
  ["/port-reservations", "api.portreservation"],
  ["/label-templates", "api.labeltemplate"],
  ["/dhcp-scopes", "integrations.dhcpscope"],
  ["/dhcp-reservations", "integrations.dhcpreservation"],
  ["/dns-records", "integrations.dnsrecord"],
  ["/certificate-issuers", "monitoring.issuer"],
  ["/watched-endpoints", "monitoring.watchedendpoint"],
  ["/deliveries", "deliveries.delivery"],
])

/** Whole parts of the app about one kind of thing. Whether a set takes it,
 * and why not, is the server's answer for that type. */
const PARTS: [RegExp, string][] = [
  [/^\/(monitoring|alerts|alert-rules|silences)(\/|$)/, "monitoring.alertrule"],
  [/^\/prtg(\/|$)/, "prtg.prtgpolicy"],
  [/^\/zabbix(\/|$)/, "zabbix.zabbixprovisionrule"],
  [/^\/oxidized(\/|$)/, "oxidized.oxidizednodelink"],
  [/^\/discovery(\/|$)/, "discovery.inventoryprofile"],
  [/^\/vulnerabilities(\/|$)/, "vulnerabilities.vulnerabilityexception"],
  [/^\/floorplans(\/|$)/, "api.floorplan"],
]

/** Whether what `pathname` saves can go into a change set. A page that isn't
 * about one kind of object - the dashboard, the topology - answers true: the
 * server still refuses what it can't take. */
export function pageCollects(
  pathname: string,
  takes: ReadonlySet<string>
): boolean {
  if (NEVER.test(pathname) || pathname.endsWith("/bulk-edit")) return false
  const label = typeOfPage(pathname)
  return label ? takes.has(label) : !FORM.test(pathname)
}

const FORM = /^(\/.+?)(?:\/new|\/[^/]+\/edit)$/

function typeOfPage(pathname: string): string | undefined {
  const form = FORM.exec(pathname)
  const page = form
    ? form[1]
    : pathname.replace(/\/[0-9a-f-]{36}\/?$/i, "").replace(/\/$/, "")
  return (
    TYPE_OF_PAGE.get(page) ?? PARTS.find(([part]) => part.test(pathname))?.[1]
  )
}

const REASON = "This can’t go into a change set yet"

/** Why a type can't go into the set this tab works in, or null: it can, or
 * the tab is live, or the server has not said yet. */
export function whyOutside(label: string): string | null {
  if (!current || !types || types.has(label)) return null
  return refused[label] ?? REASON
}

/** The same for what a page saves. */
export function whyPageOutside(pathname: string): string | null {
  if (!current || !types || pageCollects(pathname, types)) return null
  const label = typeOfPage(pathname)
  return (label && whyOutside(label)) ?? REASON
}

if (typeof window !== "undefined") {
  try {
    current = JSON.parse(
      sessionStorage.getItem(KEY) ?? "null"
    ) as WorkingSet | null
  } catch {
    current = null
  }
  emit()
}
