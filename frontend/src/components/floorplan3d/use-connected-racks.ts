import { useMemo, useState } from "react"
import { keepPreviousData, useQueries, useQuery } from "@tanstack/react-query"
import type { UseQueryResult } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { useConnectedRacksShown } from "@/lib/connected-racks-pref"

import { RACKS_MAX, RACKS_STEP, placeRow } from "./connected-racks"
import type { ConnectedRacksPayload, Neighbour } from "./connected-racks"
import type { SceneRack } from "./world"

export interface ConnectedRacksView {
  /** Why the switch does nothing (greyed out), or null. */
  none: string | null
  on: boolean
  /** The racks drawn, nearest first. */
  row: readonly Neighbour[]
  /** All asked for are drawn. */
  settled: boolean
  /** How many more a click adds. */
  more: number
  /** There are more than the view draws. */
  capped: boolean
  showMore: () => void
}

const NO_ROW: readonly Neighbour[] = []

/** A rack that can't be read (removed meanwhile) is left out. */
const sceneOf = (all: UseQueryResult<SceneRack>[]) =>
  all.map((q) => q.data ?? (q.isError ? null : undefined))

/** The racks `rack` has cables to, for its 3D view: which ones once it is
 * drawn itself, each one's geometry only while the switch is on. */
export function useConnectedRacks(rack: SceneRack): ConnectedRacksView {
  const wanted = useConnectedRacksShown()
  const [limit, setLimit] = useState(RACKS_STEP)
  const asked = useQuery({
    queryKey: ["rack-connected", rack.id, limit],
    queryFn: () =>
      api<ConnectedRacksPayload>(
        `/api/racks/${rack.id}/connected/?limit=${limit}`
      ),
    staleTime: 30_000,
    placeholderData: keepPreviousData,
  })
  const total = asked.data?.total ?? 0
  const on = wanted && total > 0
  const links = useMemo(
    () => (on ? (asked.data?.racks ?? []) : []),
    [on, asked.data]
  )
  const scenes = useQueries({
    queries: links.map((l) => ({
      // As the rack's own page asks for it, so Open rack has it at once.
      queryKey: ["rack-scene", l.id],
      queryFn: () => api<SceneRack>(`/api/racks/${l.id}/scene/`),
      staleTime: 30_000,
    })),
    combine: sceneOf,
  })
  const row = useMemo(() => {
    if (!links.length) return NO_ROW
    // From the nearest outward: one still loading holds back those beyond.
    const first = scenes.findIndex((s) => s === undefined)
    const n = first < 0 ? links.length : first
    return placeRow(
      rack,
      links
        .slice(0, n)
        .flatMap((link, i) => (scenes[i] ? [{ link, rack: scenes[i] }] : []))
    )
  }, [rack, links, scenes])
  const next = Math.min(limit + RACKS_STEP, RACKS_MAX, total)
  return {
    none: asked.isError
      ? "Couldn't load the connected racks"
      : asked.data && total === 0
        ? "No cables to other racks"
        : null,
    on,
    row,
    settled:
      on &&
      !asked.isPlaceholderData &&
      scenes.length === links.length &&
      scenes.every((s) => s !== undefined),
    more: on ? Math.max(0, next - limit) : 0,
    capped: on && total > RACKS_MAX && limit >= RACKS_MAX,
    showMore: () => setLimit(next),
  }
}
