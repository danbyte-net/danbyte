import { useQuery } from "@tanstack/react-query"
import { Radio } from "lucide-react"

import { api } from "@/lib/api"
import type { PrefixChecksResponse } from "@/lib/api"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { DiscoverySection } from "./auto-discover-toggle"
import { MonitoredAddressSection } from "./monitored-addresses"
import { NotifyMeButton } from "./notify-me-button"
import { PrefixChecks } from "./prefix-checks"
import { ObjectSlaPanel } from "./sla-add"

/**
 * A prefix's Monitoring tab, in the order it is asked: is something wrong
 * here and when is it looked over next, on which addresses, what is checked,
 * and which agreements count it.
 */
export function PrefixMonitoring({
  prefix,
}: {
  prefix: { id: string; cidr: string }
}) {
  const q = useQuery({
    queryKey: ["prefix-checks", prefix.id],
    queryFn: () =>
      api<PrefixChecksResponse>(
        `/api/monitoring/prefixes/${prefix.id}/checks/`
      ),
  })
  const engine = q.data?.engine
  return (
    <div className="space-y-6">
      <MonitoredAddressSection
        scope={{ prefix: prefix.id }}
        beside={<DiscoverySection prefixId={prefix.id} />}
        empty="Add an address to this prefix, or let discovery find them."
        actions={
          <>
            {engine && !engine.is_local && (
              <Badge variant="secondary" className="gap-1">
                <Radio className="h-3 w-3" /> {engine.name}
              </Badge>
            )}
            <NotifyMeButton prefix={prefix.id} />
          </>
        }
      />
      {q.isLoading ? (
        <Loading />
      ) : q.data ? (
        <PrefixChecks prefix={prefix} data={q.data} />
      ) : (
        <QueryError error={q.error} />
      )}
      <ObjectSlaPanel objectType="api.prefix" objectId={prefix.id} />
    </div>
  )
}
