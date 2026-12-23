import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"

/** Groups a tenant can hold values of its own for (core.deployment
 * OWN_VALUES). */
export type OwnGroup =
  | "email"
  | "ui"
  | "sharing"
  | "separation"
  | "datetime"
  | "floorplan_popover"
  | "topology_card"

const NAMED = 3

/** "Danbyte Demo has its own", "A, B, C and 2 more have their own". */
export function ownValuesText(tenants: readonly string[]): string {
  if (tenants.length === 1) return `${tenants[0]} has its own`
  const more = tenants.length - NAMED
  if (more > 0)
    return `${tenants.slice(0, NAMED).join(", ")} and ${more} more have their own`
  return `${tenants.slice(0, -1).join(", ")} and ${tenants.at(-1)} have their own`
}

/** On a card for every tenant: which tenants do not follow it. */
export function OwnValues({ group }: { group: OwnGroup }) {
  const q = useQuery({
    queryKey: ["deployment-own-values"],
    queryFn: () =>
      api<Record<OwnGroup, string[]>>("/api/deployment/own-values/"),
  })
  const tenants = q.data?.[group] ?? []
  if (!tenants.length) return null
  return (
    <p className="mt-0.5 text-xs text-foreground">{ownValuesText(tenants)}</p>
  )
}
