import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"

import { api } from "@/lib/api"
import type { CatalystLink, Paginated } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { CatalystKindBadge } from "@/components/columns/catalyst-columns"
import type { KvRow } from "@/components/kv-card"
import { TimeCell } from "@/components/cells/time-ago"

/** The device page's Catalyst Center line: its connection, and since when it
 * was not seen. Nothing while the integration is off or there is no link. */
export function useCatalystDeviceRows(deviceId: string): KvRow[] {
  const { canDo } = useMe()
  const toggles = useQuery({
    queryKey: ["integrations-enabled"],
    queryFn: () => api<Record<string, boolean>>("/api/integrations/enabled/"),
    staleTime: 5 * 60_000,
  })
  const q = useQuery({
    queryKey: ["catalyst-links", "device", deviceId],
    queryFn: () =>
      api<Paginated<CatalystLink>>(`/api/catalyst-links/?device=${deviceId}`),
    enabled: !!toggles.data?.catalyst && canDo("catalystlink", "view"),
  })
  return (q.data?.results ?? []).map((l) => ({
    label: "Catalyst Center",
    value: (
      <span className="inline-flex flex-wrap items-center gap-2">
        {canDo("catalystconnection", "view") ? (
          <Link
            to="/catalyst/$id"
            params={{ id: l.connection }}
            className="link"
          >
            {l.connection_name}
          </Link>
        ) : (
          l.connection_name
        )}
        {l.missing_since && <CatalystKindBadge kind="missing" />}
        {l.last_seen_at && <TimeCell iso={l.last_seen_at} />}
      </span>
    ),
  }))
}
