import { useEffect, useState } from "react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { readKept, writeKept } from "@/lib/kept-here"
import {
  emptyDocument,
  readDefaultMap,
  storedDefaultMap,
} from "@/components/topology/view-document"
import type { ViewDocument } from "@/components/topology/view-document"
import { readTopoHidden } from "@/components/topology/hidden"
import {
  migratePositions,
  viewZones,
} from "@/components/topology/view-positions"
import type { MapStyle, PosByStyle } from "@/components/topology/view-positions"

// Before 0.22 this browser had one topology map for everybody who used it, in
// every tenant. Nothing in it says whose it is, but its cards are devices, by
// id. So the first person who opens the map gets it when they may see every
// device on it, in the tenant they are in. If they may see only some, they get
// the places of those: the zones and notes may be about the others.

export const MAP_KEY = "danbyte-topology-map"
export const DISPLAY_KEY = "danbyte-topology-display"
/** The arrangement alone, as still older pages kept it. */
const PARTS = {
  positions: "danbyte-topology-positions",
  zones: "danbyte-topology-zones",
  hidden: "danbyte-topology-hidden",
}
/** The shared map is not from this tenant. */
const ASKED_KEY = "danbyte-topology-not-here"
/** What the server answers in one go (`face-ports`). */
const AT_ONCE = 200

function parse(key: string): unknown {
  try {
    return JSON.parse(localStorage.getItem(key) ?? "null")
  } catch {
    return null
  }
}

function drop(...keys: string[]) {
  try {
    keys.forEach((k) => localStorage.removeItem(k))
  } catch {
    /* storage blocked */
  }
}

/** The shared map, or null. */
export function readOldMap(
  styleOf: (raw: unknown) => string
): ViewDocument | null {
  const whole = readDefaultMap(parse(MAP_KEY), styleOf)
  if (whole) return whole
  const style = styleOf(
    (parse(DISPLAY_KEY) as { viewStyle?: unknown } | null)?.viewStyle
  )
  const positions = migratePositions(parse(PARTS.positions), style as MapStyle)
  const zones = viewZones(parse(PARTS.zones))
  if (!Object.keys(positions).length && !Object.keys(zones).length) return null
  return emptyDocument({
    positions,
    zones,
    hidden: readTopoHidden(parse(PARTS.hidden)),
  })
}

/** The devices a map has a place for. */
export function devicesOf(doc: ViewDocument): string[] {
  const ids = Object.values(doc.positions).flatMap((m) => Object.keys(m))
  return [
    ...new Set(
      ids.filter((id) => id.startsWith("dev:")).map((id) => id.slice(4))
    ),
  ]
}

const hasText = (doc: ViewDocument) =>
  doc.notes.length > 0 || Object.values(doc.zones).some((z) => z.length > 0)

/** How the Diagram draws, which names nothing: for anybody. */
const look = ({ filters }: ViewDocument) =>
  filters.diagram ? { filters: { diagram: filters.diagram } } : {}

/** What of it somebody may have who sees the devices in `seen`; null: nothing. */
export function forWhoSees(
  doc: ViewDocument,
  seen: ReadonlySet<string>
): { doc: ViewDocument; lost: boolean } | null {
  const all = devicesOf(doc)
  const theirs = all.filter((id) => seen.has(id))
  if (!theirs.length) return null
  if (theirs.length === all.length) return { doc, lost: false }
  const positions: PosByStyle = {}
  for (const [style, map] of Object.entries(doc.positions))
    positions[style as MapStyle] = Object.fromEntries(
      Object.entries(map).filter(([id]) => seen.has(id.replace(/^dev:/, "")))
    )
  return { doc: emptyDocument({ positions, ...look(doc) }), lost: hasText(doc) }
}

async function visible(ids: string[]): Promise<Set<string>> {
  const out = new Set<string>()
  for (let i = 0; i < ids.length; i += AT_ONCE) {
    const part = ids.slice(i, i + AT_ONCE).join(",")
    const got = await api<Record<string, unknown>>(
      `/api/devices/face-ports/?ids=${part}`
    )
    Object.keys(got).forEach((id) => out.add(id))
  }
  return out
}

/** This person's display settings, else what the browser had for everybody:
 * the names of roles are already out of those (lib/kept-here.ts). */
export function readDisplay(): object {
  const old = parse(DISPLAY_KEY)
  return (
    readKept<object>(DISPLAY_KEY) ?? (old && typeof old === "object" ? old : {})
  )
}

/** Give the shared map to whom it belongs. True when the page can draw. */
export function useOldMap(styleOf: (raw: unknown) => string): boolean {
  const [old] = useState(() => {
    if (readKept(ASKED_KEY)) return null
    const own = readDefaultMap(readKept(MAP_KEY), styleOf)
    return own && (devicesOf(own).length || hasText(own))
      ? null
      : readOldMap(styleOf)
  })
  const [ready, setReady] = useState(!old)
  useEffect(() => {
    if (!old) return
    const all = devicesOf(old)
    const everything = [MAP_KEY, ...Object.values(PARTS)]
    const say = () =>
      toast.info(
        "The zones and notes of your old topology map could not be kept"
      )
    const keep = (doc: ViewDocument) =>
      writeKept(MAP_KEY, storedDefaultMap(doc))
    if (!all.length) {
      if (hasText(old)) say()
      keep(emptyDocument(look(old)))
      drop(...everything)
      setReady(true)
      return
    }
    let here = true
    visible(all)
      .then((seen) => {
        const got = forWhoSees(old, seen)
        // None of its devices: it waits for its own tenant.
        if (!here) return
        if (!got) {
          keep(emptyDocument(look(old)))
          return writeKept(ASKED_KEY, true)
        }
        keep(got.doc)
        drop(...everything)
        if (got.lost) say()
      })
      .catch(() => undefined) // asked again on the next visit
      .finally(() => here && setReady(true))
    return () => {
      here = false
    }
  }, [old])
  return ready
}
