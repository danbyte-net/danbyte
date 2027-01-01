import { keepPreviousData, useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { TrayFill } from "@/lib/api"

/** The most trays one request answers for (api/viewsets.py FILL_MAX). */
const MOST = 200

/** How full the trays of a page are, asked for once the rows are there. */
export function useTrayFill(
  trays: readonly { id: string }[]
): ReadonlyMap<string, TrayFill> {
  const ids = trays.map((t) => t.id)
  const q = useQuery({
    queryKey: ["tray-fill", ids],
    queryFn: async () => {
      const parts = Array.from(
        { length: Math.ceil(ids.length / MOST) },
        (_, i) => ids.slice(i * MOST, (i + 1) * MOST)
      )
      const out = new Map<string, TrayFill>()
      for (const part of parts) {
        const r = await api<{ results: TrayFill[] }>(
          `/api/floor-plan-trays/fill/?ids=${part.join(",")}`
        )
        for (const t of r.results) out.set(t.id, t)
      }
      return out
    },
    enabled: ids.length > 0,
    placeholderData: keepPreviousData,
  })
  return q.data ?? NONE
}

const NONE: ReadonlyMap<string, TrayFill> = new Map()
