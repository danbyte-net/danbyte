// Working in a change set (#582, lib/change-set.ts). Every write names the set
// in a header, and the server then keeps it there instead of saving it live, or
// refuses it. The id goes with each request, never into the session: another
// tab of the same person may show live data. Reads name it only where the set
// has something to add - a form's options and an object it makes.
//
// Its own module, without imports, so lib/api.ts can read it.

export const CHANGE_SET_HEADER = "X-Danbyte-Change-Set"
/** A request that names a set here is answered with its changes in place
 * (planning/viewing.py). The answer says so in the same header. */
export const VIEW_HEADER = "X-Danbyte-View"

/** Where a collected write went, in the 202 answer's `change_set`. */
export interface CollectedIn {
  id: string
  name: string
  /** Null when the write took a change out of the set again. */
  change: string | null
  /** The state the set lost by this change: it was waiting for approval, or
   * had it. Null when it had neither. */
  withdrawn: "submitted" | "approved" | null
  /** The ids that exist only in the set, each with the change making it. */
  new: Record<string, string>
}

interface Working {
  id: string
  /** Whether a path names an object only the set has. */
  makes: (path: string) => boolean
  collected: (where: CollectedIn) => void
  /** The set takes no more changes, or is not this tenant's. */
  gone: (message: string) => void
}

let working: Working | null = null

export function setWorking(next: Working | null): void {
  working = next
}

/** The set the pages show, and what an answer said about that. */
interface Viewing {
  id: string
  name: string
  /** Part of the page was answered with live data. */
  partLive: () => void
  /** Whether the answers are of the set as it is, or as last reviewed. */
  current: (yes: boolean) => void
}
let viewing: Viewing | null = null

export function setViewing(next: Viewing | null): void {
  viewing = next
}

/** The set a request is to be answered with, or null. A form reads its lists
 * by the other header, which also says what in them is new. */
export function viewFor(path: string, isMutation: boolean): string | null {
  if (!viewing || !path.startsWith("/api/")) return null
  if (!isMutation && working && readsForForm(path)) return null
  return viewing.id
}

export function noteView(said: string | null | undefined): void {
  if (!viewing || !said) return
  if (said === "live") viewing.partLive()
  else if (said.startsWith(viewing.id))
    viewing.current(!said.endsWith("reviewed"))
}

export const NOT_A_FILE =
  "Files are made from live data only. Show live data first, then export."

/** Before a request that answers with a file. A file does not say that what it
 * holds is not live. */
export function assertLiveFile(): void {
  if (viewing) throw new Error(NOT_A_FILE)
}

/** The name of a file the browser makes out of the page: a map's picture, a
 * table's rows. Every `a.download` goes through it, so a file with a change
 * set in it says so. */
export function savedName(name: string): string {
  if (!viewing) return name
  const set = viewing.name
    .replace(/[^\p{L}\p{N}]+/gu, "-")
    .replace(/^-|-$/g, "")
  return `not-live-${set}-${name}`
}

function readsForForm(path: string): boolean {
  return /[?&]picker=1(&|$)/.test(path) || isFormPage(window.location.pathname)
}

/** A page that is one form: `/racks/new`, `/racks/<id>/edit`. Its lists are
 * options, so there they hold the set's new objects too. */
export function isFormPage(pathname: string): boolean {
  return /\/(new|edit)\/?$/.test(pathname)
}

/** A link that ends in a form: also the bulk edit of the ticked rows. */
export function opensForm(to: string): boolean {
  return isFormPage(to) || /\/bulk(-edit)?$/.test(to)
}

/** The set a request must name, or null. */
export function changeSetFor(path: string, isMutation: boolean): string | null {
  if (!working || !path.startsWith("/api/")) return null
  return isMutation || readsForForm(path) || (!viewing && working.makes(path))
    ? working.id
    : null
}

export function noteAnswer(status: number, body: unknown): void {
  if (!working) return
  const b = body as {
    change_set?: CollectedIn
    code?: string
    detail?: string
  } | null
  if (status === 202 && b?.change_set?.id) working.collected(b.change_set)
  if (status === 409 && b?.code === "change_set_not_open")
    working.gone(b.detail ?? "This change set takes no more changes.")
}
