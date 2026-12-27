import { useSyncExternalStore } from "react"

import { isFormPage, setViewing, setWorking } from "@/lib/change-set-request"
import type { CollectedIn } from "@/lib/change-set-request"
import { onTabCleared } from "@/lib/kept-here"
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
const LIVE_KEY = "danbyte-change-set-live"
const LOOK_KEY = "danbyte-change-set-looking"
const UUID = /[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}/gi

let current: WorkingSet | null = null
/** Working in a set, the pages show it; or live data, when asked to. */
let showLive = false
/** A set the pages show to somebody who isn't working in it. */
let lookingAt: WorkingSet | null = null

/** What the pages show, and what is known about the page that is open. */
export interface View extends WorkingSet {
  /** Only looking: nothing can be saved. */
  readOnly: boolean
}
let view: View | null = null
export interface ViewState {
  /** Some of the page is live data, whatever the view. */
  partLive: boolean
  /** The set as it was last reviewed: it changed since. */
  behind: boolean
}
const FRESH: ViewState = { partLive: false, behind: false }
let viewState = FRESH
/** Per object id, what the set does to it. */
let does: ReadonlyMap<string, SetMark> = new Map()
export type SetMark = "new" | "changed" | "deleted"
/** Ids the set makes → the change that makes them. */
let made = new Map<string, string>()
/** The object types a set takes; null until the server said. */
let types: ReadonlySet<string> | null = null
/** Per type it doesn't take, the server's reason. */
let refused: Readonly<Record<string, string>> = {}
/** What the server says of each write (planning/change_set_writes.py). */
export interface WriteRules {
  /** Each list endpoint and the type behind it. */
  lists: Record<string, string>
  /** Those that also collect a create of many. */
  many: string[]
  /** Bulk deletes that are not the list's own, and refused. */
  apart: string[]
  /** Patterns of writes that are the person's own, or only ask. */
  free: string[]
  at_once: string
}
let rules: (Omit<WriteRules, "free"> & { free: RegExp[] }) | null = null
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

function note(next: Partial<ViewState>): void {
  const to = { ...viewState, ...next }
  if (to.partLive === viewState.partLive && to.behind === viewState.behind)
    return
  viewState = to
  listeners.forEach((l) => l())
}

function emit(): void {
  const shown = lookingAt ?? (showLive ? null : current)
  if (shown?.id !== view?.id || !!lookingAt !== !!view?.readOnly) {
    view = shown && { ...shown, readOnly: !!lookingAt }
    viewState = FRESH
    if (!view) does = new Map()
  }
  setViewing(
    view && {
      id: view.id,
      name: view.name,
      partLive: () => note({ partLive: true }),
      current: (yes) => note({ behind: !yes }),
    }
  )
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
  does = new Map()
  showLive = false
  lookingAt = null
  try {
    sessionStorage.removeItem(LIVE_KEY)
    sessionStorage.removeItem(LOOK_KEY)
    if (set) sessionStorage.setItem(KEY, JSON.stringify(set))
    else sessionStorage.removeItem(KEY)
  } catch {
    // Storage switched off: the choice lasts until a reload.
  }
  emit()
}

/** Working in a set: show live data, or the set. */
export function showLiveData(live: boolean): void {
  showLive = live
  remember(LIVE_KEY, live ? "1" : null)
  emit()
}

/** Show the pages with `set` in them without working in it, or stop. */
export function lookAt(set: WorkingSet | null): void {
  lookingAt = set
  remember(LOOK_KEY, set && JSON.stringify(set))
  emit()
}

function remember(key: string, value: string | null): void {
  try {
    if (value === null) sessionStorage.removeItem(key)
    else sessionStorage.setItem(key, value)
  } catch {
    // Until a reload.
  }
}

/** Another page: what the last one could not show says nothing about it. */
export function newPage(): void {
  note({ partLive: false })
}

/** The set the pages show, or null: live data. */
export function useView(): View | null {
  return useSyncExternalStore(subscribe, () => view, nothing)
}
export function useViewState(): ViewState {
  return useSyncExternalStore(
    subscribe,
    () => viewState,
    () => FRESH
  )
}

type MarkOf = (id: unknown) => SetMark | undefined
let lastMarks: { of: ReadonlyMap<string, SetMark>; fn: MarkOf } | null = null
/** One function per state of the set, so a list can depend on it. */
function markOf(of: ReadonlyMap<string, SetMark>): MarkOf {
  if (lastMarks?.of !== of)
    lastMarks = {
      of,
      fn: (id) => (typeof id === "string" ? of.get(id) : undefined),
    }
  return lastMarks.fn
}

/** What the set the pages show does to the object `id`; undefined for most,
 * and on live pages for all. The one mark everywhere: `data-set-mark`. */
export function useSetMarks(): (id: unknown) => SetMark | undefined {
  const marks = useSyncExternalStore(
    subscribe,
    () => does,
    () => does
  )
  return markOf(marks)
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
  reasons: Record<string, string> = {},
  writes?: WriteRules
): void {
  types = new Set(labels)
  refused = reasons
  rules = writes
    ? { ...writes, free: writes.free.map((f) => new RegExp(f)) }
    : null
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
export function setMade(
  id: string,
  ids: Record<string, string>,
  edited: Record<string, string> = {},
  deleted: string[] = []
): void {
  if (view?.id === id)
    does = new Map<string, SetMark>([
      ...Object.keys(edited).map((i): [string, SetMark] => [i, "changed"]),
      ...Object.keys(ids).map((i): [string, SetMark] => [i, "new"]),
      ...deleted.map((i): [string, SetMark] => [i, "deleted"]),
    ])
  if (current?.id === id) made = new Map(Object.entries(ids))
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
  /^\/(settings(?!\/preferences)|users|groups|permissions|jobs|scripts|plugins|agent-access|monitoring-engines|setup)(\/|$)/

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
  // The work on a problem is the team's own, and saved right away in any set.
  if (PROBLEM.test(pathname)) return true
  if (NEVER.test(pathname) || /\/bulk(-edit)?$/.test(pathname)) return false
  const label = typeOfPage(pathname)
  return label ? takes.has(label) : !FORM.test(pathname)
}

const PROBLEM = /^\/monitoring\/problems\/[0-9a-f-]{36}\/?$/i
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

/** Only looking at a set: nothing on any page saves. */
const LOOKING = "You’re only looking at a change set"

const REASON = "This can’t go into a change set yet"

/** Why a type can't go into the set this tab works in, or null: it can, or
 * the tab is live, or the server has not said yet. */
export function whyOutside(label: string): string | null {
  if (view?.readOnly) return LOOKING
  if (!current || !types || types.has(label)) return null
  return refused[label] ?? REASON
}

/** Why a write can't go into the set this tab works in, or null. `write` is
 * the request, its ids left open: "POST /api/devices/{}/sync-from-type/". */
export function whyWrite(write: string): string | null {
  if (
    view?.readOnly &&
    !/ \/api\/(change-sets|me|auth|prefs|bookmark)/.test(write)
  )
    return LOOKING
  if (!current || !types || !rules) return null
  return refusedWrite(write, types, refused, rules)
}

/** The server's decision, from its own rules. */
export function refusedWrite(
  write: string,
  takes: ReadonlySet<string>,
  reasons: Readonly<Record<string, string>>,
  r: Omit<WriteRules, "free"> & { free: RegExp[] }
): string | null {
  const [method, asked] = write.split(" ")
  const path = asked.split("?")[0].replaceAll("{}", NO_ID)
  if (r.free.some((f) => f.test(path))) return null
  // Lists nest: the longest prefix is the one.
  let base = ""
  for (let end = path.length; !base && end > 0;) {
    end = path.lastIndexOf("/", end - 1)
    if (path.slice(0, end + 1) in r.lists) base = path.slice(0, end + 1)
  }
  if (!base) return r.at_once
  const label = r.lists[base]
  if (!takes.has(label)) return reasons[label] ?? r.at_once
  const rest = path.slice(base.length)
  const ok =
    method === "POST"
      ? rest === "" ||
        (rest === "bulk-delete/" && !r.apart.includes(path)) ||
        (rest === "bulk-create/" && r.many.includes(base))
      : /^[^/]+\/$/.test(rest)
  return ok ? null : r.at_once
}
const NO_ID = "00000000-0000-0000-0000-000000000000"

/** The same for what a page saves. */
export function whyPageOutside(pathname: string): string | null {
  if (view?.readOnly && !pathname.startsWith("/change-sets/")) return LOOKING
  if (!current || !types || pageCollects(pathname, types)) return null
  if (/\/bulk(-edit)?$/.test(pathname))
    return "Bulk edits can’t go into a change set yet"
  const label = typeOfPage(pathname)
  return (label && whyOutside(label)) ?? REASON
}

onTabCleared(() => workIn(null))

if (typeof window !== "undefined") {
  try {
    current = JSON.parse(
      sessionStorage.getItem(KEY) ?? "null"
    ) as WorkingSet | null
    showLive = sessionStorage.getItem(LIVE_KEY) === "1"
    lookingAt = JSON.parse(
      sessionStorage.getItem(LOOK_KEY) ?? "null"
    ) as WorkingSet | null
  } catch {
    current = null
  }
  emit()
}
