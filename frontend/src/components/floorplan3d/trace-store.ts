import { useSyncExternalStore } from "react"

import type { TracePart } from "./trace-path"

/**
 * One 3D view's traced cable, shared between the layers that know its
 * geometry and the one that draws it (trace-highlight):
 *
 * - `cables`: the cables the trace is made of - the picked one, then every
 *   cable of its end-to-end path through panels once that is known. The
 *   room's cable layer and each rack's ways read it and `put` their
 *   stretch of each (in the trace's frame) instead of drawing it.
 * - the camera: the cards outside the canvas ask for Fit or a hop
 *   (`fit`, `step`); the highlight answers and reports its hops back.
 *
 * Nothing here changes per frame.
 */
export class TraceStore {
  private listeners = new Set<() => void>()
  private version = 0
  private tracedIds: ReadonlySet<string> = EMPTY
  private partMap = new Map<string, TracePart>()
  private partList: readonly TracePart[] = []
  private navHandler: TraceNav | null = null
  private view: TraceView = NO_VIEW

  subscribe = (fn: () => void) => {
    this.listeners.add(fn)
    return () => {
      this.listeners.delete(fn)
    }
  }

  getVersion = () => this.version

  private bump() {
    this.version++
    this.listeners.forEach((fn) => fn())
  }

  /** The cables being traced (empty: no trace). */
  get cables(): ReadonlySet<string> {
    return this.tracedIds
  }

  setCables(ids: Iterable<string>) {
    const next = new Set(ids)
    if (
      next.size === this.tracedIds.size &&
      [...next].every((id) => this.tracedIds.has(id))
    )
      return
    this.tracedIds = next
    this.bump()
  }

  /** Every layer's stretches; a new array only when one changed. */
  get parts(): readonly TracePart[] {
    return this.partList
  }

  /** A layer's stretch of a traced cable; the same key replaces it. */
  put(part: TracePart) {
    const was = this.partMap.get(part.key)
    if (was && samePart(was, part)) return
    this.partMap.set(part.key, part)
    this.partList = [...this.partMap.values()]
    this.bump()
  }

  drop(key: string) {
    if (!this.partMap.delete(key)) return
    this.partList = [...this.partMap.values()]
    this.bump()
  }

  // ── camera ────────────────────────────────────────────────────────────

  /** The highlight takes the cards' requests (null when it unmounts). */
  setNav(nav: TraceNav | null) {
    this.navHandler = nav
  }

  fit() {
    this.navHandler?.fit()
  }

  /** The next (+1) or previous (-1) hop. */
  step(dir: 1 | -1) {
    this.navHandler?.step(dir)
  }

  /** What the cards show: whether anything of the trace is drawn, its
   * hops the camera can step through and the one it is at (-1). */
  get state(): TraceView {
    return this.view
  }

  report(next: TraceView) {
    const v = this.view
    if (
      next.drawn === v.drawn &&
      next.hops === v.hops &&
      next.at === v.at &&
      next.label === v.label
    )
      return
    this.view = next
    this.bump()
  }
}

export interface TraceView {
  drawn: boolean
  hops: number
  at: number
  /** The hop the camera is at, as `device · ports` ("" at none). */
  label: string
}

const NO_VIEW: TraceView = { drawn: false, hops: 0, at: -1, label: "" }

export interface TraceNav {
  fit: () => void
  step: (dir: 1 | -1) => void
}

const EMPTY: ReadonlySet<string> = new Set()

function samePart(a: TracePart, b: TracePart): boolean {
  if (
    a.cableId !== b.cableId ||
    a.radius !== b.radius ||
    a.rank !== b.rank ||
    a.aLabel !== b.aLabel ||
    a.bLabel !== b.bLabel ||
    a.points.length !== b.points.length
  )
    return false
  return a.points.every(
    (p, i) =>
      p[0] === b.points[i][0] &&
      p[1] === b.points[i][1] &&
      p[2] === b.points[i][2]
  )
}

const noSubscribe = () => () => {}
const noCables = () => EMPTY
const noParts = () => NO_PARTS
const noView = () => NO_VIEW
const NO_PARTS: readonly TracePart[] = []

/** The traced cables, re-rendering only when they change. */
export function useTracedCables(
  store: TraceStore | null | undefined
): ReadonlySet<string> {
  const get = store ? () => store.cables : noCables
  return useSyncExternalStore(store?.subscribe ?? noSubscribe, get, noCables)
}

/** The layers' stretches, re-rendering only when one changes. */
export function useTraceParts(
  store: TraceStore | null | undefined
): readonly TracePart[] {
  const get = store ? () => store.parts : noParts
  return useSyncExternalStore(store?.subscribe ?? noSubscribe, get, noParts)
}

/** What the cards show, re-rendering only when it changes. */
export function useTraceView(store: TraceStore | null | undefined): TraceView {
  const get = store ? () => store.state : noView
  return useSyncExternalStore(store?.subscribe ?? noSubscribe, get, noView)
}
