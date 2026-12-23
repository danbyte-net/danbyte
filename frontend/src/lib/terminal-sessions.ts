import { useSyncExternalStore } from "react"

import type { ConnectHost } from "@/lib/connect-host"

// The browser terminals of this tab: what the top bar lists. A terminal lives
// here and not in the page that opened it, so it stays while the person moves
// on. The part that draws it (lib/terminal-client.ts) loads only when there is
// one.

export interface TerminalInfo {
  host: ConnectHost
  /** What the login is called, and the account on the machine. */
  login: string
  username: string
  /** Where the machine belongs. The session keeps to it whatever tenant or
   * site the pages show. */
  tenant: { id: string; name: string }
  site: string
  /** Milliseconds. */
  started: number
}

export interface TerminalSession extends TerminalInfo {
  id: string
  /** `lost`: the connection broke and is being picked up again. */
  phase: "open" | "lost" | "ended"
  /** New output came while it was away. */
  unread: boolean
  /** Why it ended. */
  message: string
  /** Why it ends soon, and when (milliseconds). */
  warning: { why: "idle" | "life"; at: number } | null
}

/** What acts on one: lib/terminal-client.ts. */
export interface TerminalHandle {
  end: () => void
  dispose: () => void
}

interface State {
  sessions: readonly TerminalSession[]
  /** The one on the screen. */
  shown: string | null
}
const NONE: State = { sessions: [], shown: null }
let state = NONE
const handles = new Map<string, TerminalHandle>()
const listeners = new Set<() => void>()

function set(next: State): void {
  if (next.sessions.some(isOpen) !== state.sessions.some(isOpen)) guard(next)
  state = next
  listeners.forEach((l) => l())
}

export const isOpen = (s: TerminalSession) => s.phase !== "ended"

export function useTerminals(): State {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l)
      return () => {
        listeners.delete(l)
      }
    },
    () => state,
    () => NONE
  )
}

export function terminals(): State {
  return state
}

export function addTerminal(
  session: TerminalSession,
  handle: TerminalHandle,
  show: boolean
): void {
  handles.set(session.id, handle)
  set({
    sessions: [...state.sessions, session],
    shown: show ? session.id : state.shown,
  })
}

export function changeTerminal(
  id: string,
  change: Partial<TerminalSession>
): void {
  const now = state.sessions.find((s) => s.id === id)
  if (
    !now ||
    Object.entries(change).every(
      ([k, v]) => now[k as keyof TerminalSession] === v
    )
  )
    return
  set({
    ...state,
    sessions: state.sessions.map((s) =>
      s.id === id ? { ...s, ...change } : s
    ),
  })
}

export function showTerminal(id: string | null): void {
  set({
    sessions: state.sessions.map((s) =>
      s.id === id && s.unread ? { ...s, unread: false } : s
    ),
    shown: id,
  })
}

/** End it on the machine and take it off the list. */
export function closeTerminal(id: string): void {
  handles.get(id)?.end()
  forget(id)
}

export function closeAllTerminals(): void {
  for (const s of state.sessions) closeTerminal(s.id)
}

let owner: number | null = null
/** Whose they are. Somebody else signed in in this tab: what they showed goes. */
export function terminalsAreOf(person: number): void {
  if (owner !== null && owner !== person) closeAllTerminals()
  owner = person
}

/** Off the list, with what it showed. */
export function forget(id: string): void {
  try {
    handles.get(id)?.dispose()
  } catch {
    // A screen that can't clean up must not stay listed, nor stop the rest.
  }
  handles.delete(id)
  keepSaved((saved) => saved.filter((s) => s.id !== id))
  set({
    sessions: state.sessions.filter((s) => s.id !== id),
    shown: state.shown === id ? null : state.shown,
  })
}

// ── After a reload ──────────────────────────────────────────────────────────

/** What a reloaded page needs to pick a session up again. In this tab's own
 * storage: another tab doesn't see it, and the server also wants the same
 * person in the same signed-in browser. */
export interface SavedTerminal extends TerminalInfo {
  id: string
  token: string
  person: number
  keep: number
  boot: string
}
const KEY = "danbyte-terminals"

export function savedTerminals(): SavedTerminal[] {
  try {
    const found: unknown = JSON.parse(sessionStorage.getItem(KEY) ?? "[]")
    return Array.isArray(found) ? (found as SavedTerminal[]) : []
  } catch {
    return []
  }
}

export function keepSaved(
  change: (saved: SavedTerminal[]) => SavedTerminal[]
): void {
  try {
    const next = change(savedTerminals())
    if (next.length) sessionStorage.setItem(KEY, JSON.stringify(next))
    else sessionStorage.removeItem(KEY)
  } catch {
    // Storage switched off: sessions end with the page.
  }
}

// ── Leaving the page ────────────────────────────────────────────────────────

/** The browser asks before it closes a tab with open sessions. */
function ask(e: BeforeUnloadEvent): void {
  e.preventDefault()
}
/** Before Danbyte loads itself anew - another tenant, an update: nothing is
 * lost when every open session waits on the server, so nobody is asked. */
export function reloadsWithTerminals(): void {
  const kept = new Set(savedTerminals().map((s) => s.id))
  if (state.sessions.every((s) => !isOpen(s) || kept.has(s.id)))
    window.removeEventListener("beforeunload", ask)
}
function guard(next: State): void {
  if (typeof window === "undefined") return
  if (next.sessions.some(isOpen)) window.addEventListener("beforeunload", ask)
  else window.removeEventListener("beforeunload", ask)
}
