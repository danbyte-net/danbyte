import { useEffect, useState } from "react"

import type { CordEndStore } from "@/lib/cord-run"

/** How often it looks (ms). */
const LOOK_MS = 100
/** After this long without a change no more ends are coming (ms). */
export const ENDS_QUIET_MS = 1500
/** The cables are drawn by then, whatever is still on its way (ms). */
export const ENDS_MOST_MS = 15_000

/**
 * Whether a rack's cables can be laid: every port they end at has its plug,
 * so they don't move when one comes later. A port may never get one (a
 * device without a model), so it stops waiting when nothing comes any more.
 * Once there, it stays so while `wanted`. `ports` are `device|port`,
 * `version` changes with the ends and `loading` says that plugs are still on
 * their way.
 */
export function useEndsThere(
  ports: readonly string[],
  cords: Pick<CordEndStore, "get"> | null,
  version: string,
  wanted: boolean,
  loading: () => boolean
): boolean {
  const [settled, setSettled] = useState(false)
  const all =
    !cords ||
    ports.every((p) => {
      const cut = p.indexOf("|")
      return cords.get(p.slice(0, cut), p.slice(cut + 1)) != null
    })
  const waits = wanted && !settled && !all
  if (wanted && all && !settled) setSettled(true)
  if (!wanted && settled) setSettled(false)
  useEffect(() => {
    if (!waits) return
    const most = window.setTimeout(() => setSettled(true), ENDS_MOST_MS)
    return () => window.clearTimeout(most)
  }, [waits])
  useEffect(() => {
    if (!waits) return
    // Quiet for all of that time: the plugs' models are only asked for when
    // the list of plugs is there.
    let quiet = 0
    const timer = window.setInterval(() => {
      quiet = loading() ? 0 : quiet + LOOK_MS
      if (quiet >= ENDS_QUIET_MS) setSettled(true)
    }, LOOK_MS)
    return () => window.clearInterval(timer)
  }, [waits, version, loading])
  return !waits
}
