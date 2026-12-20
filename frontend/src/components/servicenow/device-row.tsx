import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { Paginated, ServiceNowLink } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { TimeCell } from "@/components/cells/time-ago"
import type { KvRow } from "@/components/kv-card"
import {
  ServiceNowKindBadge,
  ServiceNowRecordLink,
} from "@/components/columns/servicenow-import-columns"

/** The device page's ServiceNow line: the record and the last sync. Nothing
 * while the integration is off or the device has no record. */
export function useServiceNowDeviceRows(deviceId: string): KvRow[] {
  const { canDo } = useMe()
  const toggles = useQuery({
    queryKey: ["integrations-enabled"],
    queryFn: () => api<Record<string, boolean>>("/api/integrations/enabled/"),
    staleTime: 5 * 60_000,
  })
  const q = useQuery({
    queryKey: ["servicenow-links", "device", deviceId],
    queryFn: () =>
      api<Paginated<ServiceNowLink>>(
        `/api/servicenow-links/?device=${deviceId}`
      ),
    enabled: !!toggles.data?.servicenow && canDo("servicenowlink", "view"),
  })
  return (q.data?.results ?? []).map((l) => ({
    label: "ServiceNow",
    value: (
      <span className="inline-flex flex-wrap items-center gap-2">
        <ServiceNowRecordLink url={l.url}>
          {l.name || l.connection_name}
        </ServiceNowRecordLink>
        {l.missing_since && <ServiceNowKindBadge kind="missing" />}
        {l.last_sync_at && <TimeCell iso={l.last_sync_at} />}
      </span>
    ),
  }))
}
