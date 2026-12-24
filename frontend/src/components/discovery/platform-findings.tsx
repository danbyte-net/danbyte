import { Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { useDiscoveryStatus } from "@/components/discovery/status"

/** On a platform's page: the hosts Discovery found it on that don't have it
 * recorded, for a reader who may accept them. */
export function PlatformFindings({ id }: { id: string }) {
  const { canDo } = useMe()
  const status = useDiscoveryStatus()
  const q = useQuery({
    queryKey: ["discovery", "findings", "platform", id],
    queryFn: () =>
      api<{ count: number }>(
        `/api/discovery/findings/?platform=${id}&acceptable=true&page_size=1`
      ),
    enabled: !!status.data?.active && canDo("installedsoftware", "view"),
    retry: false,
  })
  const n = q.data?.count ?? 0
  if (!n) return null
  return (
    <p className="text-sm text-muted-foreground">
      Found on {n.toLocaleString()} more {n === 1 ? "host" : "hosts"}.{" "}
      <Link
        to="/discovery/findings"
        search={{ platform: id }}
        className="text-foreground underline underline-offset-4"
      >
        Review
      </Link>
    </p>
  )
}
