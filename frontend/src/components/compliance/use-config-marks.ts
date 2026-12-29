import { queryOptions } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { ConfigMarks } from "@/lib/api"

/** The types whose configuration rules look at. */
export type ConfigOwner = "device" | "virtualmachine"

/** Where the configuration rules fail on one object: one call for the whole
 * page. It needs view on compliance rules. */
export const configMarks = (type: ConfigOwner, id: string) =>
  queryOptions({
    queryKey: ["object-compliance", "config-marks", type, id],
    queryFn: () =>
      api<ConfigMarks>(`/api/compliance/objects/${type}/${id}/config-marks/`),
  })

/** `?line=` of a page with a Config tab. */
export function lineSearch(line: unknown): { line?: number } {
  const n = Number(line)
  return Number.isSafeInteger(n) && n > 0 ? { line: n } : {}
}
