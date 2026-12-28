import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"

import { api } from "@/lib/api"
import type { IPAddress, NATRule } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { useMe } from "@/lib/use-me"
import type { KvRow } from "@/components/kv-card"
import { Badge } from "@/components/ui/badge"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// The other side of a 1:1 NAT rule on the page of an IP address: the address
// it is translated to and whose that is, or the address it has outside.

const PROTOCOLS = ["any", "tcp", "tcp-udp"]
const OFF = ["planned", "disabled"]

/** The rules that translate a whole address and are in force, as the server
 * picks them for the page of the machine (monitoring/connect_addresses.py). */
export function wholeAddressRules(rules: NATRule[]): NATRule[] {
  return rules.filter(
    (r) =>
      r.kind === "static" &&
      PROTOCOLS.includes(r.protocol) &&
      !r.external_ports &&
      !r.internal_ports &&
      !OFF.includes(r.status?.slug ?? "")
  )
}

export function useIpNat(ip: Pick<IPAddress, "id">) {
  const { canDo } = useMe()
  const enabled = canDo("natrule", "view")
  const outside = useQuery({
    queryKey: ["nat-rules", "external", ip.id],
    queryFn: () =>
      apiAll<NATRule>(`/api/nat-rules/?kind=static&external_ip=${ip.id}`),
    enabled,
  })
  const inside = useQuery({
    queryKey: ["nat-rules", "internal", ip.id],
    queryFn: () =>
      apiAll<NATRule>(`/api/nat-rules/?kind=static&internal_ip=${ip.id}`),
    enabled,
  })
  const to = wholeAddressRules(outside.data?.results ?? [])
  const from = wholeAddressRules(inside.data?.results ?? [])
  // Whose address it leads to. With several, the NAT row tells, not one name.
  const target = to.length === 1 ? to[0].internal_ip : null
  const owner = useQuery({
    queryKey: ["ip", target?.id],
    queryFn: () => api<IPAddress>(`/api/ips/${target!.id}/`),
    enabled: target !== null,
  })
  return { to, from, owner: target ? owner.data : undefined }
}

/** Beside a device or VM that has the address through NAT only. */
export function ThroughNat({ rule }: { rule: NATRule }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Badge variant="outline" asChild>
          <Link to="/nat-rules/$id" params={{ id: rule.id }}>
            NAT
          </Link>
        </Badge>
      </TooltipTrigger>
      <TooltipContent>
        Not assigned to it. A NAT rule translates this address to{" "}
        {rule.internal_ip?.ip_address.split("/")[0]}
      </TooltipContent>
    </Tooltip>
  )
}

/** "Translated to" and "Address outside"; none without a rule. */
export function ipNatRows(to: NATRule[], from: NATRule[]): KvRow[] {
  const row = (
    label: string,
    rules: NATRule[],
    side: "internal_ip" | "external_ip"
  ): KvRow[] => {
    const found = rules.flatMap((r) => (r[side] ? [r[side]] : []))
    if (!found.length) return []
    return [
      {
        label,
        value: (
          <span className="grid gap-1">
            {found.map((a) => (
              <Link
                key={a.id}
                to="/ips/$id"
                params={{ id: a.id }}
                className="link font-mono"
              >
                {a.ip_address.split("/")[0]}
              </Link>
            ))}
          </span>
        ),
        copy:
          found.length === 1 ? found[0].ip_address.split("/")[0] : undefined,
      },
    ]
  }
  return [
    ...row("Translated to", to, "internal_ip"),
    ...row("Address outside", from, "external_ip"),
  ]
}
