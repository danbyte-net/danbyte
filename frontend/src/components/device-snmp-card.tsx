import { useMemo } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { toast } from "sonner"
import { RefreshCw } from "lucide-react"

import { api } from "@/lib/api"
import type { DeviceMacs, DeviceSnmp, IPAddress, Interface } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { KvCard, mono } from "@/components/kv-card"
import { InfoTip } from "@/components/ui/info-tip"
import type { KvRow } from "@/components/kv-card"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import {
  SnmpBindingControl,
  SnmpBindingHint,
} from "@/components/snmp-binding-control"
import { SnmpVrfControl } from "@/components/snmp-vrf-control"
import {
  LearnedMacsCell,
  RefreshMacsButton,
} from "@/components/learned-macs-cell"
import { DeviceCell } from "@/components/cells/device-cell"
import { timeAgo } from "@/components/cells/time-ago"
import { HIDDEN_NEIGHBOR } from "@/components/columns/neighbor-columns"
import { useMe } from "@/lib/use-me"
import { useDateFormat } from "@/lib/datetime"
import { apiErrorToast } from "@/lib/api-toast"
import {
  isPartialRead,
  reportsMacTable,
  useDeviceMacs,
} from "@/lib/mac-tracking"
import type { MacSource } from "@/lib/mac-tracking"
import { fmtMbps } from "@/lib/speed"

// Friendly labels for the system-group OIDs we poll. Anything unmapped falls
// back to the raw key.
const FACT_LABELS: Record<string, string> = {
  sys_name: "Name",
  sys_descr: "Description",
  sys_object_id: "Object ID",
  sys_uptime: "Uptime",
  sys_contact: "Contact",
  sys_location: "Location",
}
const FACT_ORDER = [
  "sys_name",
  "sys_descr",
  "sys_object_id",
  "sys_uptime",
  "sys_contact",
  "sys_location",
]

interface ListResp<T> {
  count: number
  results: T[]
}

/**
 * The device's last observed SNMP state. One query key for the whole tab, so
 * every card that reads it - facts/interfaces here, LLDP and ARP below -
 * shares a single fetch and sees the result of a poll immediately.
 */
function useDeviceSnmp(deviceId: string) {
  return useQuery({
    queryKey: ["device-snmp", deviceId],
    queryFn: () => api<DeviceSnmp>(`/api/monitoring/devices/${deviceId}/snmp/`),
  })
}

/**
 * Danbyte's own view of this device - shared cache with the IPs/Interfaces
 * tabs - indexed by the strings SNMP reports, so an observed value can link to
 * the real object. Things SNMP sees but Danbyte lacks stay plain text.
 */
function useObservedLinks(deviceId: string) {
  const ipsQ = useQuery({
    queryKey: ["device-ips", deviceId],
    queryFn: () => api<ListResp<IPAddress>>(`/api/devices/${deviceId}/ips/`),
  })
  const ifsQ = useQuery({
    queryKey: ["device-interfaces", deviceId],
    queryFn: () =>
      api<ListResp<Interface>>(`/api/devices/${deviceId}/interfaces/`),
  })
  const ipIdByAddr = useMemo(() => {
    const m = new Map<string, string>()
    for (const ip of ipsQ.data?.results ?? []) m.set(ip.ip_address, ip.id)
    return m
  }, [ipsQ.data])
  const ifaceIdByName = useMemo(() => {
    const m = new Map<string, string>()
    for (const i of ifsQ.data?.results ?? []) m.set(i.name.toLowerCase(), i.id)
    return m
  }, [ifsQ.data])
  const vlanIdByVid = useMemo(() => {
    const m = new Map<string, string>()
    for (const i of ifsQ.data?.results ?? [])
      if (i.vlan) m.set(String(i.vlan.vlan_id), i.vlan.id)
    return m
  }, [ifsQ.data])
  return { ipIdByAddr, ifaceIdByName, vlanIdByVid }
}

/**
 * Read-only **observed** SNMP facts for a device (issue #84, Phase 1). Polling
 * never touches the device's source-of-truth fields - it only refreshes this
 * card. Gated to users who can change the device.
 *
 * Every observed value that corresponds to an object Danbyte already records
 * (interface, VLAN, IP, MAC) links to that object's detail page - so the tab
 * is a jumping-off point, not a dead end. The lookups resolve
 * client-side from the device's own interfaces/IPs (shared query cache), so
 * there's no extra backend work: things SNMP sees but Danbyte lacks stay plain
 * text (import them from the Drift inbox or "Sync from SNMP").
 */
export function DeviceSnmpCard({ deviceId }: { deviceId: string }) {
  const qc = useQueryClient()
  const { formatDateTime } = useDateFormat()
  const { canDo } = useMe()
  const canPoll = canDo("device", "change")

  const snmp = useDeviceSnmp(deviceId)
  const util = useQuery({
    queryKey: ["device-snmp-util", deviceId],
    queryFn: () =>
      api<{
        interfaces: Record<
          string,
          { in_pct: number | null; out_pct: number | null }[]
        >
      }>(`/api/monitoring/devices/${deviceId}/snmp/utilization/`),
  })

  const { ipIdByAddr, ifaceIdByName, vlanIdByVid } = useObservedLinks(deviceId)

  // MAC tracking (#284): on a device that reports a MAC table, the learned
  // MACs replace the column of the ports' own hardware addresses. The card
  // shows the stack owner's observation, so it reads the observed view.
  const macsQ = useDeviceMacs(deviceId, "observed")
  const macSource: MacSource = { deviceId, view: "observed" }
  const portMacs = useMemo(() => indexPorts(macsQ.data), [macsQ.data])

  const poll = useMutation({
    // No profile_id - the backend resolves it along the hierarchy
    // (device → role → type → tenant default).
    mutationFn: () =>
      api<DeviceSnmp & { queued?: boolean; detail?: string }>(
        `/api/monitoring/devices/${deviceId}/snmp-poll/`,
        {
          method: "POST",
          body: JSON.stringify({}),
        }
      ),
    onSuccess: (data) => {
      // A device on an Outpost-bound site queues there instead of polling
      // centrally (#128) - results land when the agent's next pass reports.
      if (data.queued) {
        toast.info(data.detail || "Queued on the site's Outpost")
        setTimeout(() => {
          void qc.invalidateQueries({ queryKey: ["device-snmp", deviceId] })
        }, 30_000)
        return
      }
      qc.setQueryData(["device-snmp", deviceId], data)
      qc.invalidateQueries({ queryKey: ["device-snmp-util", deviceId] })
      qc.invalidateQueries({ queryKey: ["device-snmp-drift", deviceId] })
      // A poll reads the MAC table too (the quick read).
      qc.invalidateQueries({ queryKey: ["device-macs"] })
      qc.invalidateQueries({ queryKey: ["interface-macs"] })
      if (data.reachable) toast.success("Polled device over SNMP")
      else toast.error(data.error || "Device did not respond to SNMP")
    },
    onError: (e) => apiErrorToast(e),
  })

  const state = snmp.data
  const macTable = reportsMacTable(state?.fdb_meta, state?.fdb_polled_at)
  const facts = state?.data ?? {}
  const factKeys = [
    ...FACT_ORDER.filter((k) => facts[k]),
    ...Object.keys(facts).filter((k) => !FACT_ORDER.includes(k)),
  ]
  const factRows: KvRow[] = factKeys.map((k) => ({
    label: FACT_LABELS[k] ?? k,
    value: mono(facts[k]),
    copy: facts[k],
  }))

  const ifColumns: SimpleColumn<DeviceSnmp["interfaces"][number]>[] = [
    {
      id: "name",
      header: "Name",
      cell: (i) => (
        <IfaceLink name={i.name} id={ifaceIdByName.get(i.name.toLowerCase())} />
      ),
    },
    {
      id: "status",
      header: "Status",
      cell: (i) => <IfStatus admin={i.admin_status} oper={i.oper_status} />,
    },
    {
      id: "layer",
      header: "Layer",
      cell: (i) =>
        i.layer ? <Badge variant="secondary">{i.layer}</Badge> : <Muted />,
    },
    {
      id: "vlan",
      header: "VLAN",
      cell: (i) => (
        <VlanLink
          vid={i.vlan}
          name={i.vlan_name}
          id={vlanIdByVid.get(String(i.vlan))}
        />
      ),
    },
    {
      id: "speed",
      header: "Speed",
      cell: (i) => (
        <span className="font-mono">
          {fmtMbps(Number(i.speed_mbps), { long: true }) || "-"}
        </span>
      ),
    },
    {
      id: "util",
      header: "Util (in)",
      cell: (i) => {
        // The Record index is undefined at runtime for an interface with no
        // counter samples yet - the `?? []` keeps UtilCell from mapping over it.
        const series = util.data?.interfaces[i.if_index] ?? []
        return <UtilCell series={series} />
      },
    },
    macTable
      ? {
          id: "learned",
          header: "Learned MACs",
          cell: (i) => (
            <LearnedMacsCell
              port={
                portMacs.byIndex.get(i.if_index) ??
                portMacs.byKey.get(portKeyOf(i))
              }
              source={macSource}
            />
          ),
        }
      : { id: "mac", header: "MAC", cell: (i) => <MacLink mac={i.mac} /> },
    {
      id: "ips",
      header: "IP addresses",
      cell: (i) => <IpLinks ips={i.ip_addresses ?? []} idByAddr={ipIdByAddr} />,
    },
    {
      id: "descr",
      header: "Description",
      flex: true,
      cell: (i) => (
        <span
          className="text-muted-foreground"
          title={i.alias || i.descr || i.type_name}
        >
          {i.alias || i.descr || i.type_name || "-"}
        </span>
      ),
    },
  ]

  return (
    <div className="space-y-6">
      {/* Observed: reachability + the credential binding + Poll now. Uses the
          shared Section so its actions line up with every other card's. */}
      <Section
        boxed
        title="Observed"
        badge={
          state?.reachable === true ? (
            <Badge variant="success">reachable</Badge>
          ) : state?.reachable === false ? (
            <Badge variant="destructive">unreachable</Badge>
          ) : undefined
        }
        actions={
          <>
            <SnmpBindingControl
              scope="device"
              objectId={deviceId}
              canEdit={canPoll}
              inline
            />
            <SnmpVrfControl
              scope="device"
              objectId={deviceId}
              canEdit={canPoll}
            />
            {canPoll && (
              <Button
                writes="POST /api/monitoring/devices/{}/snmp-poll/"
                size="sm"
                variant="outline"
                disabled={poll.isPending}
                onClick={() => poll.mutate()}
              >
                <RefreshCw
                  className={
                    "h-3.5 w-3.5 " + (poll.isPending ? "animate-spin" : "")
                  }
                />
                Poll now
              </Button>
            )}
            {canPoll && macTable && <RefreshMacsButton deviceId={deviceId} />}
          </>
        }
      >
        <SnmpBindingHint scope="device" objectId={deviceId} />
        {state?.polled_via && (
          <p className="text-[13px] text-muted-foreground">
            Polled via stack member{" "}
            <Link
              to="/devices/$id"
              params={{ id: state.polled_via.id }}
              className="link font-mono"
            >
              {state.polled_via.name}
            </Link>
            .
          </p>
        )}
        <SnmpPollSource state={state} />
        {factRows.length === 0 ? (
          <p className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
            {state?.error ? state.error : "Not polled yet."}
            {!state?.error && (
              <InfoTip>
                Pick an SNMP profile (top right) and click “Poll now” to read
                the device's live system facts. No profiles yet? Create one in
                Settings → SNMP profiles.
              </InfoTip>
            )}
          </p>
        ) : (
          <KvCard title="System" rows={factRows} />
        )}
      </Section>

      {state && state.interfaces.length > 0 && (
        <Section title="Interfaces" count={state.interfaces.length}>
          <SimpleTable
            columns={ifColumns}
            data={state.interfaces}
            getRowKey={(i) => i.if_index}
          />
          {macTable && macsQ.data && <MacTableLine macs={macsQ.data} />}
        </Section>
      )}

      {state?.polled_at && (
        <p className="text-[11px] text-muted-foreground">
          Last polled{" "}
          <span className="num">{formatDateTime(state.polled_at)}</span>
          {state.profile_name ? ` · ${state.profile_name}` : ""}
        </p>
      )}
    </div>
  )
}

/**
 * The neighbours the device reports over LLDP and CDP. Three narrow columns, so it's its own
 * card rather than a full-width section under the interface table - the
 * Monitoring tab pairs it with the ARP table. Reads the same observed-state
 * query as {@link DeviceSnmpCard} (one fetch), and renders nothing when the
 * device reports no neighbours.
 */
export function DeviceLldpCard({ deviceId }: { deviceId: string }) {
  const snmp = useDeviceSnmp(deviceId)
  const { ifaceIdByName } = useObservedLinks(deviceId)
  const { canDo } = useMe()
  const canAdd = canDo("device", "add") && canDo("device", "change")

  const state = snmp.data
  if (!state || state.neighbors.length === 0) return null

  const columns: SimpleColumn<DeviceSnmp["neighbors"][number]>[] = [
    {
      id: "local",
      header: "Local port",
      cell: (n) => (
        <IfaceLink
          name={n.local_port}
          id={ifaceIdByName.get(n.local_port.toLowerCase())}
        />
      ),
    },
    {
      id: "neighbour",
      header: "Neighbour",
      cell: (n) =>
        n.state === "hidden" ? (
          <span className="text-muted-foreground">{HIDDEN_NEIGHBOR}</span>
        ) : n.matched_device ? (
          <DeviceCell device={n.matched_device} className="font-medium" />
        ) : (
          <span className="flex items-center gap-2">
            <span className="font-mono font-medium">{n.remote_device}</span>
            {canAdd && n.state === "unknown" && n.neighbor_id && (
              <Link
                to="/devices/new"
                search={{ neighbour: n.neighbor_id }}
                className="link text-xs"
                aria-label={`Add ${n.remote_device}`}
              >
                Add
              </Link>
            )}
          </span>
        ),
    },
    {
      id: "remote",
      header: "Remote port",
      flex: true,
      cell: (n) => (
        <span className="font-mono text-muted-foreground">
          {n.remote_port || "-"}
        </span>
      ),
    },
  ]

  return (
    <Section title="Neighbours" count={state.neighbors.length}>
      <SimpleTable
        columns={columns}
        data={state.neighbors}
        getRowKey={(_n, i) => i}
      />
    </Section>
  )
}

/**
 * The device's ARP table - IP ↔ MAC ↔ ifIndex. Same deal as
 * {@link DeviceLldpCard}: three narrow columns off the shared observed-state
 * query, so it sits beside another card instead of spanning the page.
 */
export function DeviceArpCard({ deviceId }: { deviceId: string }) {
  const snmp = useDeviceSnmp(deviceId)
  const { ipIdByAddr } = useObservedLinks(deviceId)

  const state = snmp.data
  if (!state || state.arp.length === 0) return null

  const columns: SimpleColumn<DeviceSnmp["arp"][number]>[] = [
    {
      id: "ip",
      header: "IP address",
      cell: (a) => <IpLinks ips={[a.ip]} idByAddr={ipIdByAddr} />,
    },
    { id: "mac", header: "MAC", cell: (a) => <MacLink mac={a.mac} /> },
    {
      id: "if",
      header: "Interface",
      flex: true,
      cell: (a) => (
        <span className="font-mono text-muted-foreground">
          {a.if_index || "-"}
        </span>
      ),
    },
  ]

  return (
    <Section title="ARP table" count={state.arp.length}>
      <SimpleTable
        columns={columns}
        data={state.arp}
        getRowKey={(_a, i) => i}
      />
    </Section>
  )
}

function Muted() {
  return <span className="text-muted-foreground">-</span>
}

/** An interface name that links to its detail page when Danbyte records it. */
function IfaceLink({ name, id }: { name: string; id?: string }) {
  if (!name) return <Muted />
  if (!id) return <span className="font-mono">{name}</span>
  return (
    <Link to="/interfaces/$id" params={{ id }} className="link font-mono">
      {name}
    </Link>
  )
}

/** A VLAN (id · name) that links to its detail page when Danbyte records it. */
function VlanLink({
  vid,
  name,
  id,
}: {
  vid: string
  name: string
  id?: string
}) {
  if (!vid) return <Muted />
  const label = name ? `${vid} · ${name}` : vid
  if (!id) return <span className="font-mono">{label}</span>
  return (
    <Link to="/vlans/$id" params={{ id }} className="link font-mono">
      {label}
    </Link>
  )
}

/** Observed IPs - each links to its IP detail page when Danbyte records it. */
export function IpLinks({
  ips,
  idByAddr,
}: {
  ips: string[]
  idByAddr: Map<string, string>
}) {
  if (ips.length === 0) return <Muted />
  return (
    <div className="flex flex-wrap gap-x-2 gap-y-1">
      {ips.map((ip) => {
        const id = idByAddr.get(ip)
        return id ? (
          <Link
            key={ip}
            to="/ips/$id"
            params={{ id }}
            className="link font-mono"
          >
            {ip}
          </Link>
        ) : (
          <span key={ip} className="font-mono">
            {ip}
          </span>
        )
      })}
    </div>
  )
}

/** A MAC that links to its `/macs/<mac>` object page, or "-" when absent. */
export function MacLink({ mac }: { mac: string }) {
  if (!mac) return <Muted />
  return (
    <Link to="/macs/$mac" params={{ mac }} className="link font-mono">
      {mac}
    </Link>
  )
}

/** Where Poll now runs for a device or a VM: the Outpost its engine resolves
 * to, or the core (#325). Renders nothing until the observation says. */
export function SnmpPollSource({
  state,
}: {
  state: Pick<DeviceSnmp, "poll_outpost"> | undefined
}) {
  if (!state || state.poll_outpost === undefined) return null
  return (
    <p className="text-[13px] text-muted-foreground">
      {state.poll_outpost ? (
        <>
          Polls from Outpost{" "}
          <span className="font-mono">{state.poll_outpost}</span>
        </>
      ) : (
        "Polls from the core"
      )}
    </p>
  )
}

/** The device's learned-MAC ports by ifIndex and by observed name - the two
 * ways an interface row of the observation names its port. */
function indexPorts(macs: DeviceMacs | undefined) {
  const byIndex = new Map<string, DeviceMacs["ports"][number]>()
  const byKey = new Map<string, DeviceMacs["ports"][number]>()
  for (const p of macs?.ports ?? []) {
    if (p.if_index) byIndex.set(p.if_index, p)
    byKey.set(p.port_key, p)
  }
  return { byIndex, byKey }
}

/** The key the MAC table files a port under: its ifName, else ifDescr. */
function portKeyOf(i: { name: string; descr: string }): string {
  return (i.name || i.descr).trim().toLowerCase()
}

/** `MAC table · 412 MACs on 37 ports · read 3m ago`, and a `partial` badge
 * when the last read stopped early. */
function MacTableLine({ macs }: { macs: DeviceMacs }) {
  const ports = macs.ports.filter((p) => p.count > 0).length
  const partial = isPartialRead(macs.meta) ? macs.meta : null
  const why = partial?.error
    ? capitalise(partial.error)
    : "The read stopped early"
  return (
    <p className="mt-2 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[11px] text-muted-foreground">
      <span>
        MAC table · <span className="num">{macs.macs.toLocaleString()}</span>{" "}
        {macs.macs === 1 ? "MAC" : "MACs"} on{" "}
        <span className="num">{ports.toLocaleString()}</span>{" "}
        {ports === 1 ? "port" : "ports"}
        {macs.read_at && <> · read {timeAgo(macs.read_at)}</>}
      </span>
      {partial && (
        <Tooltip>
          <TooltipTrigger asChild>
            <Badge variant="warning" className="h-4 cursor-default px-1.5">
              partial
            </Badge>
          </TooltipTrigger>
          <TooltipContent variant="panel" className="max-w-sm">
            {why}. Refresh MACs reads the whole table.
          </TooltipContent>
        </Tooltip>
      )}
    </p>
  )
}

const capitalise = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

/** A tiny inbound-utilisation sparkline + latest %, from the counter series. */
function UtilCell({
  series,
}: {
  series: { in_pct: number | null; out_pct: number | null }[]
}) {
  const vals = series.map((p) => p.in_pct ?? 0)
  if (vals.length === 0) return <Muted />
  const latest = vals[vals.length - 1]
  const W = 48
  const H = 14
  // Fixed 0–100% scale so heights are comparable across interfaces.
  const points = vals
    .map((v, i) => {
      const x = vals.length === 1 ? W : (i / (vals.length - 1)) * W
      const y = H - (Math.min(100, Math.max(0, v)) / 100) * H
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(" ")
  return (
    <span className="inline-flex items-center gap-1.5">
      <svg width={W} height={H} className="text-primary">
        {vals.length > 1 && (
          <polyline
            points={points}
            fill="none"
            stroke="currentColor"
            strokeWidth="1"
          />
        )}
      </svg>
      <span className="num text-[11px] text-muted-foreground">
        {latest.toFixed(0)}%
      </span>
    </span>
  )
}

/** Oper status drives the colour; admin-down is shown muted regardless. */
function IfStatus({ admin, oper }: { admin: string; oper: string }) {
  if (admin === "down") return <Badge variant="secondary">admin-down</Badge>
  const variant =
    oper === "up"
      ? "success"
      : oper === "down" || oper === "lowerLayerDown"
        ? "destructive"
        : "warning"
  return <Badge variant={variant}>{oper || "-"}</Badge>
}
