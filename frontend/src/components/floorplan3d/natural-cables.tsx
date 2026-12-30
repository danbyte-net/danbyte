import {
  useContext,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
} from "react"
import type { ReactNode } from "react"
import { useQuery } from "@tanstack/react-query"

import { fetchFacePortsBatched } from "@/lib/face-ports-batch"

import { LoopStore } from "./cable-loops"
import { CableWaysContext } from "./cable-ways-3d"
import type { CableWaysScene } from "./cable-ways-3d"
import { CordEndsContext, ShortCordsContext } from "./cord-ends"
import { CordFadeContext, CordFadeStore } from "./cord-fade"
import type { Sel } from "./rack-mesh"
import type { SceneRack } from "./world"

/**
 * What a 3D view shares for its cables (cable-ways-3d, cable-loops-3d,
 * port-plugs): the rack's own view and the room of a floor plan both.
 */

/** `base` with the hanging cords (Cable shape: Natural), while `on`. */
export function useNaturalWays(
  base: CableWaysScene,
  on: boolean
): CableWaysScene {
  const [loops] = useState(() => new LoopStore())
  return useMemo(
    () => ({ ...base, loops: on ? loops : null }),
    [base, loops, on]
  )
}

/** Gives a view's cables their stores. `fade`: plugs fade with their
 * cables. */
export function CableStores({
  ways,
  fade,
  children,
}: {
  ways: CableWaysScene
  fade: boolean
  children: ReactNode
}) {
  const [store] = useState(() => new CordFadeStore())
  return (
    <CordEndsContext.Provider value={ways.cords ?? null}>
      <ShortCordsContext.Provider value={ways.loops != null}>
        <CordFadeContext.Provider value={fade ? store : null}>
          <CableWaysContext.Provider value={ways}>
            {children}
          </CableWaysContext.Provider>
        </CordFadeContext.Provider>
      </ShortCordsContext.Provider>
    </CordEndsContext.Provider>
  )
}

/**
 * Lights the selected port's cable as if it were picked, when the view
 * draws it: as a loop, along a way of `rack`, or - `all` - every cable is
 * drawn. With the ports first (Pluggables: Ghost) it is only faded less
 * than the others.
 */
export function usePortCable({
  ways: { store, loops },
  rack,
  port,
  hidden,
  all = false,
  also,
  portsFirst,
}: {
  ways: CableWaysScene
  rack: SceneRack | null
  port: Sel | null
  /** Cable routes: Hide. */
  hidden: boolean
  all?: boolean
  /** Cables the view draws besides: those to its connected racks. */
  also?: { has: (cableId: string) => boolean } | null
  portsFirst: boolean
}) {
  const deviceId = port?.deviceId
  const faces = useQuery({
    queryKey: ["device-face-ports", deviceId],
    queryFn: () => fetchFacePortsBatched(deviceId!),
    enabled: !!deviceId,
    staleTime: 30_000,
  }).data
  useSyncExternalStore(
    loops?.subscribe ?? noSubscribe,
    loops?.getVersion ?? noVersion,
    noVersion
  )
  const id =
    (port?.portSide ? faces?.[port.portSide] : undefined)?.find(
      (p) => p.marker === port?.portName
    )?.cable_id ?? null
  const drawn =
    id != null &&
    (all ||
      also?.has(id) ||
      (!hidden &&
        (loops?.all.has(id) || rack?.ways?.some((w) => w.cable_id === id))))
  useEffect(() => {
    store.setPort(drawn ? id : null, portsFirst)
  }, [store, drawn, id, portsFirst])
}

/** The cables drawn as loops now, to leave out elsewhere. */
export function useDrawnLoops(): LoopStore["all"] {
  const store = useContext(CableWaysContext)?.loops ?? null
  return useSyncExternalStore(
    store?.subscribe ?? noSubscribe,
    () => store?.all ?? NO_LOOPS,
    () => NO_LOOPS
  )
}
const NO_LOOPS: LoopStore["all"] = new Map()

const noSubscribe = () => () => {}
const noVersion = () => 0
