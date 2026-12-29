import { useEffect, useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"

import { idHash, placeLoops } from "./cable-loops"
import type { KeptLoops, LoopInput, LoopPoints, LoopStore } from "./cable-loops"
import { LOOP_SEGMENTS } from "./loop-mesh"
import type { LoopTube } from "./loop-mesh"
import { askForLoops, holdLoopWorker } from "./loop-queue"
import type { SettleBounds } from "./loop-solve"
import type { SceneCord } from "./way-geometry"
import type { SceneRack } from "./world"

/**
 * A rack's cords as loops, worked out in the worker (loop-queue) and kept
 * by the view (LoopStore). Until it answers, the rack's own view shows them
 * as they are placed; a room (`wait`) shows none, and goes on drawing the
 * cables its own way.
 */

/** A cord to hang: its ends, and how it is drawn. */
export interface RackCord {
  input: LoopInput
  tube: Omit<LoopTube, "points">
}

/** A room waits until the ports stop arriving (ms). */
const QUIET_MS = 150

const r = (v: number) => Math.round(v * 1e5)

/** One cord as a text that changes only when it is drawn differently. */
function signature({ input: c, tube: t }: RackCord): string {
  return [
    c.id,
    ...[...c.a.p, ...c.a.dir, ...c.b.p, ...c.b.dir].map(r),
    r(t.radius),
    r(t.bend),
    c.roomM == null ? "" : r(c.roomM),
    t.color,
    t.cord.label,
    ...t.apart.map(r),
    ...t.cord.ends.map((e) => `${e.device}/${e.port}`),
  ].join(",")
}

export function useSettledLoops(
  rackId: string,
  cords: readonly RackCord[],
  { side, door }: SettleBounds,
  store: LoopStore | null,
  wait = false
): readonly LoopTube[] {
  const signs = useMemo(
    () => new Map(cords.map((c) => [c.input.id, signature(c)])),
    [cords]
  )
  const now = `${signs.size}:${idHash([...signs.values()].join("|"))}:${side}:${door}`
  // The same cords again (a refetch) are the same loops.
  const [view, setView] = useState({ key: now, cords, signs })
  if (view.key !== now) setView({ key: now, cords, signs })
  const { key } = view
  const [answer, setAnswer] = useState<KeptLoops | null>(null)
  const kept =
    answer?.key === key ? answer : (store?.recall(rackId, key) ?? null)
  const done = kept != null
  useEffect(holdLoopWorker, [])
  useEffect(() => {
    if (done) return
    if (!view.cords.length) {
      // Out of sight: the store remembers it, until the rack is far.
      setAnswer(null)
      return
    }
    const inputs = view.cords.map((c) => c.input)
    let stop = () => {}
    const ask = () => {
      stop = askForLoops(inputs, { side, door }, (got) => {
        const next: KeptLoops = {
          key,
          signs: view.signs,
          points: got ?? placeLoops(inputs, LOOP_SEGMENTS),
        }
        store?.keep(rackId, next)
        setAnswer(next)
      })
    }
    const timer = wait ? window.setTimeout(ask, QUIET_MS) : 0
    if (!wait) ask()
    return () => {
      window.clearTimeout(timer)
      stop()
    }
  }, [view, key, done, side, door, store, rackId, wait])
  const placed = useMemo(
    () =>
      wait || done
        ? null
        : placeLoops(
            view.cords.map((c) => c.input),
            LOOP_SEGMENTS
          ),
    [view, wait, done]
  )
  return useMemo(() => {
    const last = kept ?? answer
    return view.cords.flatMap(({ input: { id }, tube }) => {
      // Until the new ones have settled, the others stay where they were.
      const points: LoopPoints | undefined =
        last?.signs.get(id) === view.signs.get(id)
          ? last?.points.get(id)
          : placed?.get(id)
      return points ? [{ ...tube, points }] : []
    })
  }, [view, kept, answer, placed])
}

/** The cables between two ports of a rack: its own view has them with the
 * rack, a room asks for them once they are wanted. */
export function useRackCords(
  rack: SceneRack,
  wanted: boolean
): readonly SceneCord[] {
  const own = rack.cords
  const asked = useQuery({
    queryKey: ["rack-cords", rack.id],
    queryFn: () => api<{ cords: SceneCord[] }>(`/api/racks/${rack.id}/cords/`),
    staleTime: 60_000,
    enabled: wanted && !own,
  }).data?.cords
  return (wanted ? (own ?? asked) : undefined) ?? NONE
}
const NONE: readonly SceneCord[] = []
