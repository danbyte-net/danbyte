import { useCallback, useMemo, useReducer } from "react"

/** How many steps can be undone. */
const MOST = 100

interface History<T> {
  past: T[]
  now: T
  future: T[]
  /** The gesture the last step belongs to: more of it is the same step. */
  step: string | null
}

type Act<T> =
  | { kind: "set"; to: (now: T) => T; step: string | null }
  | { kind: "undo" }
  | { kind: "redo" }
  | { kind: "load"; value: T }

function reduce<T>(h: History<T>, act: Act<T>): History<T> {
  if (act.kind === "load")
    return { past: [], now: act.value, future: [], step: null }
  if (act.kind === "undo") {
    if (!h.past.length) return h
    return {
      past: h.past.slice(0, -1),
      now: h.past[h.past.length - 1],
      future: [h.now, ...h.future],
      step: null,
    }
  }
  if (act.kind === "redo") {
    if (!h.future.length) return h
    return {
      past: [...h.past, h.now],
      now: h.future[0],
      future: h.future.slice(1),
      step: null,
    }
  }
  const next = act.to(h.now)
  if (next === h.now) return h
  const same = act.step !== null && act.step === h.step
  return {
    past: same ? h.past : [...h.past, h.now].slice(-MOST),
    now: next,
    future: [],
    step: act.step,
  }
}

/** A draft with undo and redo. Edits are functions from one draft to the
 * next; one that answers the same draft is no step. Edits with the same
 * `step`, one after the other, are undone together (a drag). */
export function useEditHistory<T>(start: T) {
  const [h, send] = useReducer(reduce<T>, {
    past: [],
    now: start,
    future: [],
    step: null,
  })
  const edit = useCallback(
    (to: (now: T) => T, step: string | null = null) =>
      send({ kind: "set", to, step }),
    []
  )
  const undo = useCallback(() => send({ kind: "undo" }), [])
  const redo = useCallback(() => send({ kind: "redo" }), [])
  const load = useCallback((value: T) => send({ kind: "load", value }), [])
  return useMemo(
    () => ({
      draft: h.now,
      canUndo: h.past.length > 0,
      canRedo: h.future.length > 0,
      edit,
      undo,
      redo,
      load,
    }),
    [h, edit, undo, redo, load]
  )
}
