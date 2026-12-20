import { useQuery, useQueryClient } from "@tanstack/react-query"
import type { QueryClient } from "@tanstack/react-query"

import { ApiError, firstErrorText } from "@/lib/api"
import type { RackOption, SiteEquipmentRow, Status } from "@/lib/api"
import { apiAll } from "@/lib/api-all"

// What the Equipment tab's table and dialogs share.

export const GROUP_LABELS: Record<SiteEquipmentRow["group"], string> = {
  arriving: "Arriving",
  ready: "Not installed",
}

/** The statuses offered to devices or to inventory items. */
export function useStatusOptions(kind: "device" | "inventoryitem") {
  return useStatusOptionsState(kind).options
}

/** The options and whether they have loaded, so "none" is not shown early. */
export function useStatusOptionsState(kind: "device" | "inventoryitem") {
  const q = useQuery({
    queryKey: ["statuses", kind],
    queryFn: () =>
      apiAll<Status>(`/api/statuses/?available_to=${kind}&picker=1`),
    staleTime: 5 * 60_000,
  })
  return { options: q.data?.results ?? [], loaded: q.isSuccess }
}

export function useSiteRacks(siteId: string) {
  const q = useQuery({
    queryKey: ["racks-picker", "site", siteId],
    queryFn: () => apiAll<RackOption>(`/api/racks/?picker=1&site=${siteId}`),
    staleTime: 60_000,
  })
  return q.data?.results ?? []
}

/** Refresh what a change to a site's equipment shows in. */
export function useEquipmentChanged() {
  const qc = useQueryClient()
  return () => equipmentChanged(qc)
}

function equipmentChanged(qc: QueryClient) {
  for (const key of [
    "site-equipment",
    "site",
    "sites",
    "devices",
    "device",
    "devices-picker",
    "embedded-devices",
    "rack-devices",
    "rack",
    "racks",
    "inventory",
  ])
    void qc.invalidateQueries({ queryKey: [key] })
}

/** Messages by row id, then field; most rows have none. */
export type RowErrors = Partial<Record<string, Partial<Record<string, string>>>>

/** The rows' errors of a refused save: `{row id: {field: message}}`. */
export function rowErrors(err: unknown): RowErrors {
  const rows =
    err instanceof ApiError && err.body && typeof err.body === "object"
      ? (err.body as { rows?: unknown }).rows
      : undefined
  if (!rows || typeof rows !== "object" || Array.isArray(rows)) return {}
  return Object.fromEntries(
    Object.entries(rows as Record<string, Record<string, unknown>>).map(
      ([id, fields]) => [
        id,
        Object.fromEntries(
          Object.entries(fields).map(([k, v]) => [k, firstErrorText(v) ?? ""])
        ),
      ]
    )
  )
}
