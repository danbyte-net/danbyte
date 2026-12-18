/**
 * What's new: the payload of `GET /api/whats-new/` and the rules the dialog
 * applies on top of it. The server decides what is pending; the client only
 * decides whether to open it by itself now.
 */

export interface WhatsNewItem {
  title: string
  body: string
  /** An app path for "Show me". */
  to: string | null
  /** A docs path, e.g. `features/whats-new/`. */
  docs: string | null
  /** A served path under /whats-new/<version>/. */
  image: string | null
  audience: "all" | "admin"
}

export interface WhatsNewRelease {
  version: string
  date: string
  title: string
  /** The release's page on the release repo; null when offline. */
  release_url: string | null
  items: WhatsNewItem[]
}

export interface WhatsNewState {
  /** The running release (a dev build counts as the release it leads to). */
  current: string
  seen: string | null
  /** Releases newer than `seen`, newest first. */
  pending: WhatsNewRelease[]
  /** Every shipped release up to the running one, newest first. */
  history: WhatsNewRelease[]
  muted: boolean
  enabled: boolean
  /** Deployment admins only: post-upgrade steps still to do. */
  pending_upgrade_notes?: number
}

export const WHATS_NEW_KEY = ["whats-new"] as const

const OPEN_EVENT = "danbyte:open-whats-new"

/** Open the What's new dialog from anywhere: the pending releases, or the
 * latest one when nothing is pending. */
export function openWhatsNew() {
  window.dispatchEvent(new Event(OPEN_EVENT))
}

export function onOpenWhatsNew(handler: () => void): () => void {
  window.addEventListener(OPEN_EVENT, handler)
  return () => window.removeEventListener(OPEN_EVENT, handler)
}

/** `0.21.0-dev3` → `[0, 21, 0]`: the release a build counts as. */
export function releaseParts(version: string): number[] {
  const core = version.trim().replace(/^v/i, "").split(/[-+]/)[0]
  const out: number[] = []
  for (const part of core.split(".")) {
    const n = Number(part)
    if (!Number.isInteger(n) || n < 0) break
    out.push(n)
  }
  return out
}

/** -1, 0 or 1, comparing releases numerically; pre-release suffixes are
 * ignored, so a 0.21.0-devN build equals 0.21.0. */
export function compareReleases(a: string, b: string): number {
  const pa = releaseParts(a)
  const pb = releaseParts(b)
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const d = (pa[i] ?? 0) - (pb[i] ?? 0)
    if (d) return d < 0 ? -1 : 1
  }
  return 0
}

/** Should the dialog open by itself right now? */
export function shouldAutoOpen(
  state: WhatsNewState | undefined,
  blockers: { setupActive: boolean; modalOpen: boolean; dismissed: boolean }
): boolean {
  if (!state || blockers.dismissed) return false
  if (blockers.setupActive || blockers.modalOpen) return false
  return state.enabled && !state.muted && state.pending.length > 0
}

/** What the dialog shows: the pending releases, else the latest shipped one
 * (opened from the menu with nothing new). */
export function releasesToShow(
  state: WhatsNewState | undefined
): WhatsNewRelease[] {
  if (!state) return []
  if (state.pending.length) return state.pending
  return state.history.slice(0, 1)
}

/** Another modal is open: a Radix dialog or alert dialog in the document. */
export function anotherModalOpen(doc: Document = document): boolean {
  return !!doc.querySelector(
    '[role="dialog"][data-state="open"], [role="alertdialog"][data-state="open"]'
  )
}
