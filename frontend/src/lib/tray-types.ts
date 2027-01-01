import { useQuery } from "@tanstack/react-query"
import type { QueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { TrayLevel, TrayType, TrayTypeField } from "@/lib/api"
import { useMe } from "@/lib/use-me"

export const TRAY_LEVELS: readonly { value: TrayLevel; label: string }[] = [
  { value: "overhead", label: "Overhead" },
  { value: "underfloor", label: "Underfloor" },
  { value: "floor", label: "Floor level" },
]

/** The types a picker offers; none for somebody who may not view them.
 * `site`: only those that may be used there. */
export function useTrayTypes({
  site,
  enabled = true,
}: { site?: string | null; enabled?: boolean } = {}) {
  const { canDo } = useMe()
  const canView = canDo("traytype", "view")
  const q = useQuery({
    queryKey: ["tray-types", "picker", site ?? ""],
    queryFn: () =>
      apiAll<TrayType>(
        `/api/tray-types/${site ? `?${new URLSearchParams({ usable_at: site }).toString()}` : ""}`
      ),
    enabled: enabled && canView,
    staleTime: 60_000,
  })
  return { types: q.data?.results ?? [], isLoading: q.isLoading, canView }
}

/** The type a new tray of a plan gets, or null. */
export function useDefaultTrayType(plan: string, enabled: boolean) {
  const { canDo } = useMe()
  return useQuery({
    queryKey: ["tray-types", "default", plan],
    queryFn: async () =>
      (
        await api<{ results: TrayType[] }>(
          `/api/tray-types/?${new URLSearchParams({ default_for: plan }).toString()}`
        )
      ).results.at(0) ?? null,
    enabled: enabled && !!plan && canDo("traytype", "view"),
    staleTime: 60_000,
  })
}

/** What a type gives a tray: what it leaves empty the tray keeps. The server
 * does the same (api/tray_types.py), and gives the run its lanes. */
export function typeValues(t: TrayType) {
  return {
    level: t.level,
    ...(t.kind ? { kind: t.kind } : {}),
    ...(t.color ? { color: t.color } : {}),
    ...(t.width_mm ? { width_mm: t.width_mm } : {}),
    ...(t.side_height_mm ? { side_height_mm: t.side_height_mm } : {}),
    ...(t.capacity ? { capacity: t.capacity } : {}),
  }
}

/** "300 x 110 mm"; what is not known is a question mark. */
export function sizeText(t: {
  width_mm?: number | null
  side_height_mm?: number | null
}): string {
  return t.width_mm || t.side_height_mm
    ? `${t.width_mm ?? "?"} x ${t.side_height_mm ?? "?"} mm`
    : ""
}

const FIELD: Record<TrayTypeField, string> = {
  kind: "kind",
  color: "color",
  level: "level",
  width_mm: "width",
  side_height_mm: "side height",
  capacity: "capacity",
  lanes: "lanes",
  cables: "cables placed by hand",
}

/** "Width, lanes". */
export function fieldsText(fields: readonly TrayTypeField[]): string {
  const text = fields.map((f) => FIELD[f]).join(", ")
  return text.charAt(0).toUpperCase() + text.slice(1)
}

export function invalidateTrayTypes(qc: QueryClient) {
  for (const key of ["tray-types", "tray-type"])
    void qc.invalidateQueries({ queryKey: [key] })
}

/** A tray was changed outside its plan: the list, its page and the plan. */
export function invalidateTrays(qc: QueryClient) {
  for (const key of [
    ["cable-trays"],
    ["cable-tray"],
    ["tray-fill"],
    ["floor-plan-contents"],
    ["floor-plan-scene"],
    ["tray-lane-sets"],
    // Of any tray: a run has the lanes of them all.
    ["tray-run-view"],
  ])
    void qc.invalidateQueries({ queryKey: key })
  invalidateTrayTypes(qc)
}
