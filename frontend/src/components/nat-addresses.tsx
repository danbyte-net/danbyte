import { useMemo } from "react"
import { Link } from "@tanstack/react-router"

import type { NATRule } from "@/lib/api"
import type { ConnectHost } from "@/lib/connect-host"
import { addressLabel, useHostAddresses } from "@/lib/host-addresses"
import type { HostAddresses } from "@/lib/host-addresses"
import { buildNATRuleColumns } from "@/components/columns/nat-rule-columns"
import { DnsNameLink } from "@/components/cells/dns-name-link"
import { DataTable } from "@/components/data-table"
import type { KvRow } from "@/components/kv-card"
import { Badge } from "@/components/ui/badge"
import { InfoTip } from "@/components/ui/info-tip"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// The addresses that a 1:1 NAT rule translates to one of a device's or VM's
// own. They are not assigned to it, so they are never among its IPs: a row in
// the Management card, and a table of their own on the IPs tab.

/** Management card rows: "Public IP", and "External IP" for a private one.
 * Each with its DNS name below it, if there is one. */
export function natAddressRows(data: HostAddresses | undefined): KvRow[] {
  const rows = new Map<
    string,
    { address: string; id: string; rule: NATRule }[]
  >()
  for (const a of data?.addresses ?? []) {
    const rule = data?.nat_rules.find((r) => r.id === a.rule_id)
    if (a.kind !== "nat" || !rule) continue
    const label = addressLabel(a)
    rows.set(label, [...(rows.get(label) ?? []), { ...a, rule }])
  }
  return [...rows].flatMap(([label, found]) => {
    const names = found
      .map((a) => a.rule.external_ip?.dns_name)
      .filter((n) => n !== undefined && n !== "")
    const address: KvRow = {
      label,
      value: (
        <span className="grid gap-1">
          {found.map((a) => (
            <span key={a.id} className="inline-flex items-center gap-2">
              <Link
                to="/ips/$id"
                params={{ id: a.id }}
                className="link font-mono text-[13px]"
              >
                {a.address}
              </Link>
              <Tooltip>
                <TooltipTrigger asChild>
                  <Badge variant="outline" asChild>
                    <Link to="/nat-rules/$id" params={{ id: a.rule.id }}>
                      NAT
                    </Link>
                  </Badge>
                </TooltipTrigger>
                <TooltipContent>
                  A NAT rule translates it to{" "}
                  {a.rule.internal_ip?.ip_address.split("/")[0]}
                </TooltipContent>
              </Tooltip>
            </span>
          ))}
        </span>
      ),
      copy: found.length === 1 ? found[0].address : undefined,
    }
    if (!names.length) return [address]
    return [
      address,
      {
        label: label.replace("IP", "DNS name"),
        value: (
          <span className="grid gap-1">
            {names.map((n) => (
              <DnsNameLink key={n} name={n} />
            ))}
          </span>
        ),
        copy: names.length === 1 ? names[0] : undefined,
      },
    ]
  })
}

/** Below the IPs of a device or VM; nothing when no rule leads there. */
export function NatAddressesSection({
  host,
}: {
  host: Pick<ConnectHost, "kind" | "id">
}) {
  const rules = useHostAddresses(host).data?.nat_rules ?? []
  // The address first: that is what one looks for here.
  const columns = useMemo(() => {
    const cols = buildNATRuleColumns<NATRule>({
      include: ["outside", "inside", "name", "device", "status"],
    })
    const [name, ...rest] = cols
    rest.splice(2, 0, { ...name, header: "NAT rule" })
    return rest
  }, [])
  if (!rules.length) return null
  return (
    <section className="space-y-3">
      <h3 className="flex items-center gap-1.5 text-sm font-medium">
        Reached through NAT
        <InfoTip>
          These addresses are not assigned to this{" "}
          {host.kind === "device" ? "device" : "VM"}. A static NAT rule
          translates each one to an address above.
        </InfoTip>
      </h3>
      <DataTable
        data={rules}
        total={rules.length}
        columns={columns}
        tableId="nat-addresses"
      />
    </section>
  )
}
