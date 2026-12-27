import { reloadsWithTerminals } from "@/lib/terminal-sessions"
import { lazy } from "react"
import type { ComponentType } from "react"

const KEY = "danbyte:last-chunk-reload"

/** Reload once to pick up a new build after a deploy replaced the hashed
 *  chunk files. A second failure within 10 s is left to the error boundary,
 *  so a chunk that is really missing can't loop. Returns true when a reload
 *  was started. */
export function reloadForNewBuild(): boolean {
  if (typeof window === "undefined") return false
  const now = Date.now()
  let last = 0
  try {
    last = Number(sessionStorage.getItem(KEY) || 0)
  } catch {
    // Storage blocked: fall through and reload once anyway.
  }
  if (now - last < 10_000) return false
  try {
    sessionStorage.setItem(KEY, String(now))
  } catch {
    // ignore
  }
  reloadsWithTerminals()
  window.location.reload()
  return true
}

/** True for the browser's "this chunk no longer exists" import failure. */
export function isStaleChunkError(err: unknown): boolean {
  const msg = err instanceof Error ? err.message : String(err)
  return /dynamically imported module|Importing a module script failed|error loading dynamically imported module/i.test(
    msg
  )
}

/** A dynamic import with the same recovery as `lazyChunk`, for a module
 *  that is not a component (the Site map's vector basemap): a stale chunk
 *  reloads the page once and the promise then never settles. */
export function importChunk<M>(factory: () => Promise<M>): Promise<M> {
  return factory().catch((err: unknown) => {
    if (isStaleChunkError(err) && reloadForNewBuild()) {
      return new Promise<M>(() => {})
    }
    throw err
  })
}

/** `React.lazy` that recovers from a chunk deleted by a redeploy: the first
 *  stale-chunk failure reloads the page instead of showing an error. */
export function lazyChunk<T extends ComponentType<any>>( // eslint-disable-line @typescript-eslint/no-explicit-any
  factory: () => Promise<{ default: T }>
) {
  // Keeps Suspense waiting while the page reloads.
  return lazy(() => importChunk(factory))
}

const TRIES = "danbyte:stale-build-reloads"

/** Whether to reload by itself once more: three times in five minutes. After
 *  that something is really missing, and the error is shown. */
export function mayReloadAgain(now = Date.now()): boolean {
  try {
    const at = JSON.parse(sessionStorage.getItem(TRIES) ?? "[]") as number[]
    const recent = at.filter((t) => now - t < 5 * 60_000)
    return recent.length < 3
  } catch {
    return false
  }
}

function countReload(now = Date.now()) {
  try {
    const at = JSON.parse(sessionStorage.getItem(TRIES) ?? "[]") as number[]
    sessionStorage.setItem(TRIES, JSON.stringify([...at, now].slice(-3)))
  } catch {
    // mayReloadAgain() says no without storage.
  }
}

/** Whether the server has a whole build: its page answers, and every script
 *  the page names is there. While an update runs, one of the two is not. */
export async function buildIsWhole(href: string): Promise<boolean> {
  try {
    const page = await fetch(href, { cache: "no-store" })
    if (!page.ok) return false
    const scripts = new Set(
      (await page.text()).match(/\/assets\/[\w.$-]+\.js/g) ?? []
    )
    if (scripts.size === 0) return false
    const there = await Promise.all(
      [...scripts].map((s) =>
        fetch(s, { method: "HEAD", cache: "no-store" }).then((r) => r.ok)
      )
    )
    return there.every(Boolean)
  } catch {
    return false
  }
}

/** Reload as soon as the new build is whole. Returns what stops the wait. */
export function reloadWhenReady(every = 3_000): () => void {
  let stopped = false
  let timer = 0
  const look = async () => {
    const ready = await buildIsWhole(window.location.href)
    if (stopped) return
    if (ready) {
      countReload()
      reloadsWithTerminals()
      window.location.reload()
      return
    }
    timer = window.setTimeout(() => void look(), every)
  }
  timer = window.setTimeout(() => void look(), 1_000)
  return () => {
    stopped = true
    window.clearTimeout(timer)
  }
}
