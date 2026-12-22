import { useEffect, useState } from "react"

import { api, ApiError, setVersion, versionOf } from "@/lib/api"
import { workingSet } from "@/lib/change-set"
import type {
  ChangeAuthor,
  EditConflictBody,
  EditConflictField,
} from "@/lib/api"

/**
 * Saving over somebody else's change (#579).
 *
 * `patchVersioned` sends the version the form was filled from. When the object
 * changed since, the server answers 412 and says which fields differ, so the
 * two edits can be put together:
 *
 * - what a machine wrote, and what this form doesn't send, is kept in silence;
 * - somebody else's change to other fields is kept after a word about it;
 * - only a field both changed has to be chosen.
 *
 * The dialog lives in one host at the root (`EditConflictHost`) and meets this
 * file through the small store below, like the plan details do.
 */

/** The save ended without writing, and the person already knows: no toast,
 *  no `onSaved`. */
export class SaveStopped extends Error {
  constructor(message = "Not saved") {
    super(message)
    this.name = "SaveStopped"
  }
}

type Payload = Record<string, unknown>

/** One value both changed: the field, and for custom fields the key in it. */
export interface Clash {
  id: string
  field: string
  key?: string
  label: string
  yours: string
  theirs: string
  theirsValue?: unknown
}

export interface MergePlan {
  /** Yours on top of theirs, with every clash decided for yours. */
  payload: Payload
  clashes: Clash[]
  /** Somebody else's changes this form would have put back. */
  theirs: EditConflictField[]
  /** What this form changes. */
  yours: EditConflictField[]
  /** Whether there is anything to tell. */
  ask: boolean
}

export function planMerge(payload: Payload, body: EditConflictBody): MergePlan {
  const merged = { ...payload }
  const clashes: Clash[] = []
  const theirs: EditConflictField[] = []
  const yours: EditConflictField[] = []
  for (const f of body.fields) {
    if (!f.sent) continue
    if (f.changed !== "theirs") yours.push(f)
    if (f.changed === "yours") continue
    if (f.changed === "theirs") {
      // Left out, so the save doesn't put the old value back.
      delete merged[f.field]
    } else if (f.merged !== undefined) {
      merged[f.field] = f.merged
    }
    // A machine's value never asks: a person's own typing stands.
    if (f.automatic) continue
    if (f.changed === "theirs" || f.merged !== undefined) theirs.push(f)
    if (f.changed !== "both") continue
    if (f.merged === undefined)
      clashes.push({
        id: f.field,
        field: f.field,
        label: f.label,
        yours: f.yours ?? "",
        theirs: f.theirs ?? "",
      })
    for (const i of f.items ?? [])
      clashes.push({
        id: `${f.field}.${i.key}`,
        field: f.field,
        key: i.key,
        label: i.label,
        yours: i.yours,
        theirs: i.theirs,
        theirsValue: i.theirs_value,
      })
  }
  return {
    payload: merged,
    clashes,
    theirs,
    yours,
    ask: clashes.length > 0 || (theirs.length > 0 && yours.length > 0),
  }
}

/** `plan.payload` with the clashes in `takeTheirs` decided the other way. */
export function withChoices(plan: MergePlan, takeTheirs: Set<string>): Payload {
  const out = { ...plan.payload }
  for (const c of plan.clashes) {
    if (!takeTheirs.has(c.id)) continue
    if (c.key === undefined) {
      delete out[c.field]
      continue
    }
    const map = { ...(out[c.field] as Payload) }
    if (c.theirsValue === null || c.theirsValue === undefined) delete map[c.key]
    else map[c.key] = c.theirsValue
    out[c.field] = map
  }
  return out
}

/** "Anna Holm", "You" (another tab), "Another user", or "Someone". */
export function authorName(by: ChangeAuthor | null | undefined): string {
  if (!by) return "Someone"
  if (by.hidden) return "Another user"
  return by.you ? "You" : by.name
}

// ── the dialog's store ──────────────────────────────────────────────────

export type ConflictAnswer =
  { do: "save"; payload: Payload } | { do: "reload" } | { do: "cancel" }

export interface PendingConflict {
  body: EditConflictBody
  plan: MergePlan
  resolve: (a: ConflictAnswer) => void
}

let pending: PendingConflict | null = null
const listeners = new Set<() => void>()

function set(next: PendingConflict | null) {
  pending = next
  listeners.forEach((l) => l())
}

export function subscribeConflict(l: () => void) {
  listeners.add(l)
  return () => {
    listeners.delete(l)
  }
}

export function pendingConflict(): PendingConflict | null {
  return pending
}

export function settleConflict(a: ConflictAnswer) {
  const p = pending
  set(null)
  p?.resolve(a)
}

function ask(body: EditConflictBody, plan: MergePlan): Promise<ConflictAnswer> {
  pending?.resolve({ do: "cancel" })
  return new Promise((resolve) => set({ body, plan, resolve }))
}

// ── reload ──────────────────────────────────────────────────────────────

let reloader: ((id: string) => void) | null = null
/** Registered by the app root: drops what is cached for the object and mounts
 *  the page again, so its form starts from what is stored now. */
export function setObjectReloader(fn: ((id: string) => void) | null) {
  reloader = fn
}
export function reloadObject(id: string) {
  reloader?.(id)
}

// ── the write ───────────────────────────────────────────────────────────

export function conflictOf(err: unknown): EditConflictBody | null {
  if (!(err instanceof ApiError) || err.status !== 412) return null
  const body = err.body as { code?: string } | null
  return body?.code === "edit_conflict" ? (body as EditConflictBody) : null
}

/**
 * PATCH `path`, warning before it writes over a change made since `base` was
 * read. `base` is the object the form was filled from; without one that has a
 * version (a list row) the write goes through as it is.
 */
export async function patchVersioned<T>(
  path: string,
  payload: unknown,
  base?: unknown
): Promise<T> {
  // Into a change set (#582): nothing live is written over, and the merge
  // compares with what is live by then.
  if (workingSet())
    return api<T>(path, { method: "PATCH", body: JSON.stringify(payload) })
  let body = payload
  let version = versionOf(base)
  let merged = false
  for (;;) {
    try {
      const saved = await api<T>(path, {
        method: "PATCH",
        body: JSON.stringify(body),
        ...(version ? { headers: { "If-Match": version } } : {}),
      })
      // A form that stays open goes on from its own save. Not after a merge:
      // it doesn't show what the other person changed.
      if (!merged) setVersion(base, versionOf(saved))
      return saved
    } catch (err) {
      const conflict = conflictOf(err)
      if (!conflict || !isPayload(body)) throw err
      const plan = planMerge(body, conflict)
      version = conflict.version
      merged = true
      body = plan.payload
      if (!plan.ask && conflict.comparable) continue
      const answer = await ask(conflict, plan)
      if (answer.do === "reload") {
        reloadObject(String(conflict.current.id ?? ""))
        throw new SaveStopped()
      }
      if (answer.do === "cancel") throw new SaveStopped()
      body = answer.payload
    }
  }
}

function isPayload(v: unknown): v is Payload {
  return typeof v === "object" && v !== null && !Array.isArray(v)
}

// ── what the form was filled from ───────────────────────────────────────

/**
 * Finds out the version of a list row a dialog edits: lists carry none, so the
 * object is read once when the dialog opens. Until that answers, and when it
 * can't, the save goes through as before.
 */
export function useRowVersion(
  endpoint: string,
  row: { id?: string | number } | null | undefined
): void {
  useEffect(() => {
    if (!row?.id || versionOf(row)) return
    let stale = false
    api<object>(`${endpoint}${row.id}/`)
      .then((full) => {
        if (!stale && !versionOf(row)) setVersion(row, versionOf(full))
      })
      .catch(() => {})
    return () => {
      stale = true
    }
  }, [endpoint, row])
}

/**
 * The object a form was filled from, for a form that fills itself once, when
 * it mounts: a later refetch changes the prop but not what is on screen. Pass
 * the endpoint when it may be a list row.
 */
export function useOpened<
  T extends { id?: string | number } | null | undefined,
>(object: T, endpoint = ""): T {
  const [opened] = useState(object)
  useRowVersion(endpoint, endpoint ? opened : null)
  return opened
}
