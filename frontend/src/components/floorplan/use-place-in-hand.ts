import { useCallback, useEffect, useRef, useState } from "react"
import { useNavigate } from "@tanstack/react-router"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { FloorPlanPlaceable, FloorTileMount } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"

import type { PaletteEntry } from "./canvas-geometry"
import { placeKey } from "./placement"
import type { PlaceRow } from "./placement"

/**
 * A device that came from its form to be placed (`?place=<id>&mounting=`): the
 * plan opens in Edit with it in hand, and the next click puts it there. Put
 * down any other way - Esc, another tool, leaving the plan - it is not
 * placed, and that is said.
 */
export function usePlaceInHand({
  planId,
  place,
  mount,
  ready,
  armed,
  setArmed,
  onFloor,
  onEdit,
  onAlready,
}: {
  planId: string
  place: string | undefined
  mount: FloorTileMount | undefined
  /** The plan and what is on it are loaded, and it may be changed. */
  ready: boolean
  armed: PaletteEntry | null
  setArmed: (e: PaletteEntry | null) => void
  onFloor: Map<string, string>
  /** Go to Edit with the Select tool. */
  onEdit: () => void
  /** It stands on this plan already: its tile. */
  onAlready: (tileId: string) => void
}) {
  const nav = useNavigate()
  const [row, setRow] = useState<PlaceRow | null>(null)
  // The one in hand, for what runs as the page closes.
  const held = useRef<PlaceRow | null>(null)
  const asked = useRef<string | null>(null)
  const armedYet = useRef(false)

  const forget = useCallback(() => {
    held.current = null
    armedYet.current = false
    setRow(null)
    void nav({
      to: ".",
      search: (s: Record<string, unknown>) => ({
        ...s,
        place: undefined,
        mounting: undefined,
      }),
      replace: true,
    } as never)
  }, [nav])
  const notPlaced = (r: PlaceRow) =>
    toast.info(`${r.name} isn't placed on a floor plan.`)

  useEffect(() => {
    if (!place || !ready || asked.current === `${planId}:${place}`) return
    asked.current = `${planId}:${place}`
    const there = onFloor.get(placeKey("device", place))
    onEdit()
    if (there) {
      onAlready(there)
      forget()
      return
    }
    api<{ results: FloorPlanPlaceable[] }>(
      `/api/floor-plans/${planId}/placeable/?ids=${place}&kind=device`
    )
      .then(({ results }) => {
        const found = results.at(0)
        if (!found) {
          toast.error("That device can't be placed on this plan.")
          forget()
          return
        }
        const next = { ...found, ...(mount ? { mount } : {}) }
        const hangs = mount ?? found.role?.default_mount
        held.current = next
        setRow(next)
        setArmed({
          key: `place:${found.id}`,
          kind: "object",
          id: found.id,
          name: found.name,
          color: found.role?.color ?? "",
          icon: "",
          defaultWidth: 1,
          defaultHeight: 1,
          isZone: false,
          hasFov: false,
          defaultMount: hangs === "floor" ? "" : hangs,
        })
      })
      .catch((err: unknown) => {
        apiErrorToast(err)
        forget()
      })
  }, [place, ready, planId, onFloor])

  // Put down without a click on the plan: Esc, or another tool.
  useEffect(() => {
    if (!row) return
    if (armed?.kind === "object") armedYet.current = true
    else if (armedYet.current && held.current) {
      notPlaced(held.current)
      forget()
    }
  }, [armed, row, forget])

  // Left with it still in hand: the page closed, or another floor opened.
  useEffect(
    () => () => {
      if (!held.current) return
      notPlaced(held.current)
      held.current = null
      setRow(null)
      setArmed(null)
    },
    [planId]
  )

  /** Take it out of the hand to place it. */
  const take = useCallback((): PlaceRow | null => {
    const r = held.current
    if (!r) return null
    forget()
    setArmed(null)
    return r
  }, [forget, setArmed])

  return { row, take }
}
