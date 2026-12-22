import { useQuery } from "@tanstack/react-query"
import { Link, useRouterState } from "@tanstack/react-router"

import { api } from "@/lib/api"
import { objectForPath } from "@/lib/object-routes"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"

interface Mark {
  id: string
  name: string
  kind: "update" | "delete"
}

/** On a live object's page: an open change set edits or deletes it. The page
 * itself keeps showing the live values. */
export function ChangeSetMark() {
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const target = objectForPath(pathname)
  const { canDo } = useMe()
  const q = useQuery({
    queryKey: ["change-set-marks"],
    queryFn: () =>
      api<{ targets?: Partial<Record<string, Mark[]>> }>(
        "/api/change-sets/marks/"
      ),
    enabled: !!target && canDo("changeset", "view"),
    staleTime: 2 * 60_000,
    refetchOnWindowFocus: false,
  })
  const marks = target
    ? (q.data?.targets?.[`${target.objectType}:${target.id}`] ?? [])
    : []
  return marks.map((m) => (
    <Badge key={m.id} variant="warning" asChild>
      <Link to="/change-sets/$id" params={{ id: m.id }}>
        {m.kind === "delete" ? "Delete" : "Change"} in {m.name}
      </Link>
    </Badge>
  ))
}
