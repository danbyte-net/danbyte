import { Link, useRouterState } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type {
  BlueprintDeploymentRef,
  BlueprintDeploymentState,
} from "@/lib/api"
import { objectForPath } from "@/lib/object-routes"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"

// A deployment's state as a pill, and the "Part of" line object pages show
// (docs/features/blueprints.md).

const STATE: Record<
  BlueprintDeploymentState,
  { label: string; variant: "info" | "success" | "secondary" }
> = {
  planned: { label: "Planned", variant: "info" },
  applied: { label: "Applied", variant: "success" },
  removed: { label: "Removed", variant: "secondary" },
}

export function DeploymentStateBadge({
  state,
}: {
  state: BlueprintDeploymentState
}) {
  const s = STATE[state]
  return (
    <Badge variant={s.variant} className="whitespace-nowrap">
      {s.label}
    </Badge>
  )
}

/** The kinds a blueprint makes, by their object type. */
const PART_OF_TYPES = new Set([
  "api.device",
  "api.rack",
  "api.vlan",
  "api.prefix",
  "api.ipaddress",
])

/** "Part of <deployment>" in the detail header of an object a deployment
 * made or adopted. Route-derived, one request, only for the kinds a
 * blueprint makes and only for who may view deployments. */
export function PartOfDeployment() {
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const target = objectForPath(pathname)
  const { canDo } = useMe()
  const ask =
    !!target &&
    PART_OF_TYPES.has(target.objectType) &&
    canDo("blueprintdeployment", "view")
  const q = useQuery({
    queryKey: ["blueprint-part-of", target?.objectType, target?.id],
    queryFn: () =>
      api<{ results: BlueprintDeploymentRef[] }>(
        `/api/blueprint-deployments/for-object/?object_type=${target!.objectType}&object_id=${target!.id}`
      ),
    enabled: ask,
    staleTime: 60_000,
  })
  const first = q.data?.results[0]
  if (!ask || !first) return null
  return (
    <span className="whitespace-nowrap text-muted-foreground">
      Part of{" "}
      <Link
        to="/blueprint-deployments/$id"
        params={{ id: first.id }}
        className="underline-offset-2 hover:underline"
      >
        {first.blueprint_name}
        {first.numid ? ` #${first.numid}` : ""}
      </Link>
    </span>
  )
}
