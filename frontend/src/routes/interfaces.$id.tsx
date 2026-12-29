import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { CustomFieldValues } from "@/components/custom-field-display"
import { useUrlTab } from "@/lib/use-url-tab"
import { keepPreviousData, useQueries, useQuery } from "@tanstack/react-query"
import {
  Bookmark,
  Cable as CableIcon,
  Layers,
  RotateCcw,
  TriangleAlert,
  Workflow,
} from "lucide-react"
import { useCallback, useMemo, useState } from "react"

import { api } from "@/lib/api"
import type {
  Interface,
  InterfaceLagSummary,
  InterfaceMacs,
  SnmpDriftItem,
  UplinkState,
} from "@/lib/api"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { buildInterfaceColumns } from "@/components/columns/interface-columns"
import { DriftDescription, driftKey } from "@/components/drift-detail"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { TagList } from "@/components/cells/tag-list"
import { TimeCell } from "@/components/cells/time-ago"
import { hereUrl } from "@/lib/return-url"
import { KvCard, dash, type KvRow } from "@/components/kv-card"
import {
  DerivedStackLinkValue,
  useDerivedStackLinks,
} from "@/components/stack-link-row"
import { QueryError } from "@/components/query-error"
import { InterfaceDeleteDialog } from "@/components/interface-delete-dialog"
import {
  MarkConnectedToggle,
  PortReservationDialog,
  ReservedBadge,
  UndocumentedBadge,
} from "@/components/port-reservation-dialog"
import {
  AssignedIpsPane,
  assignedIpsQuery,
  type AssignedIpsScope,
} from "@/components/assigned-ips-pane"
import { TraceSection } from "@/components/topology/trace-section"
import {
  TracePathStrip,
  TracePreview,
  traceUrl,
} from "@/components/cable-trace-path"
import { PathRow } from "@/components/device-paths-list"
import { OutsideSet } from "@/components/change-sets/outside-set"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import { PortResetDialog } from "@/components/port-reset-dialog"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { VlanBadge } from "@/components/cells/vlan-badge"
import { InterfaceRoutingCard } from "@/components/routing/interface-routing-card"
import { useMe } from "@/lib/use-me"
import { canStartCable } from "@/lib/cable-rights"
import { useDcimChoices } from "@/lib/use-dcim-choices"
import { TransceiverValue } from "@/components/transceiver-dialog"
import { PortPartThumb } from "@/components/pluggable-model"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { buildLearnedMacColumns } from "@/components/columns/learned-mac-columns"
import { RefreshMacsButton, UplinkBadge } from "@/components/learned-macs-cell"
import { uplinkModeOf, uplinkWhy } from "@/lib/mac-tracking"
import type { LearnedMacColumnId } from "@/components/columns/learned-mac-columns"
import {
  PrtgSensorsSection,
  usePrtgSensors,
} from "@/components/prtg/sensors-tab"
import { ObjectPinnedSensors } from "@/components/prtg/sensor-pins"

export const Route = createFileRoute("/interfaces/$id")({
  // `?tab=macs` opens the MACs tab - an uplink's MAC count links there.
  validateSearch: (s: Record<string, unknown>): { tab?: string } =>
    typeof s.tab === "string" ? { tab: s.tab } : {},
  component: InterfaceDetail,
})

/** Rows per page on the MACs tab. */
const MAC_PAGE = 100

function InterfaceDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["interface", id],
    queryFn: () => api<Interface>(`/api/interfaces/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body iface={q.data} />
}

function Body({ iface: i }: { iface: Interface }) {
  const [tab, setTab] = useUrlTab<
    | "overview"
    | "ips"
    | "members"
    | "macs"
    | "sensors"
    | "trace"
    | "journal"
    | "history"
  >("overview")
  // The PRTG traffic sensor measuring this port; the tab shows once there is
  // one (none while the integration is off).
  const prtgSensors = usePrtgSensors({ interface: i.id })
  const sensorCount = prtgSensors.data?.length ?? 0
  // The sensor whose panel is open on the Sensors tab; a pinned tile on the
  // Overview opens it there.
  const [sensor, setSensor] = useState<string | null>(null)
  const isLag = i.type === "lag"
  // MAC tracking (#284): the port's uplink state and MAC counts - the tab and
  // the Switching card read them; the tab pages through the MACs itself.
  const macs = useQuery({
    queryKey: ["interface-macs", i.id, "summary"],
    queryFn: () =>
      api<InterfaceMacs>(
        `/api/monitoring/interfaces/${i.id}/macs/?state=present&limit=1`
      ),
  })
  // A port of a device that reads a MAC table, or one with history.
  const hasMacs =
    !!macs.data && (macs.data.read_at != null || macs.data.counts.all > 0)
  // The bundle summary (members, capacity, peers) - aggregates only.
  const lag = useQuery({
    queryKey: ["interface-lag", i.id],
    queryFn: () => api<InterfaceLagSummary>(`/api/interfaces/${i.id}/lag/`),
    enabled: isLag,
  })
  // The IPs the viewer may see - the tab count, the IP addresses tab and the
  // Overview card all read this one query.
  const ipScope: AssignedIpsScope = {
    kind: "interface",
    deviceId: i.device.id,
    interfaceId: i.id,
    interfaceName: i.name,
  }
  const ips = useQuery(assignedIpsQuery(ipScope))
  const nav = useNavigate()
  const { canDo } = useMe()
  const [deleting, setDeleting] = useState<Interface | null>(null)
  const [reserving, setReserving] = useState(false)
  const [resetting, setResetting] = useState(false)
  const goBack = useCallback(() => nav({ to: "/interfaces" }), [nav])

  return (
    <DetailShell
      // An interface always belongs to a device - back leads home to its
      // Components tab, not the flat interfaces list (the sidebar covers
      // that). Clicking a faceplate port and stepping straight back is the
      // common loop.
      backTo="/devices/$id"
      backParams={{ id: i.device.id }}
      backSearch={{ tab: "components" }}
      backLabel={i.device.name}
      crumbs={
        <Link to="/interfaces" className="link">
          Interfaces
        </Link>
      }
      title={<span className="font-mono">{i.name}</span>}
      presence={{ type: "interface", id: i.id }}
      edit={
        canDo("interface", "change") && (
          <EditButton to="/interfaces/$id/edit" params={{ id: i.id }} />
        )
      }
      actions={
        <>
          {canStartCable(canDo) && i.cable_count === 0 && (
            <Button variant="outline" size="sm" asChild>
              <Link
                to="/cables/new"
                search={{ a_kind: "interface", a_id: i.id, ret: hereUrl() }}
              >
                <CableIcon className="h-3.5 w-3.5" /> Connect cable
              </Link>
            </Button>
          )}
          {!i.cable &&
            !i.virtual &&
            !i.mark_connected &&
            (canDo("portreservation", "add") || i.reservation) && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setReserving(true)}
              >
                <Bookmark className="h-3.5 w-3.5" />{" "}
                {i.reservation ? "Reservation" : "Reserve port"}
              </Button>
            )}
          {!i.cable && !i.virtual && !i.reservation && (
            <MarkConnectedToggle
              endpoint="/api/interfaces/"
              portId={i.id}
              name={i.name}
              marked={i.mark_connected}
              canEdit={canDo("interface", "change")}
              labeled
            />
          )}
        </>
      }
      more={
        !i.virtual &&
        canDo("interface", "change") && (
          <OutsideSet what="Resets" className="block [&>*]:w-full">
            {(blocked) => (
              <DropdownMenuItem
                disabled={blocked}
                onSelect={() => setResetting(true)}
              >
                <RotateCcw className="h-3.5 w-3.5" /> Reset to device type
              </DropdownMenuItem>
            )}
          </OutsideSet>
        )
      }
      remove={
        canDo("interface", "delete") && (
          <DeleteButton onClick={() => setDeleting(i)} />
        )
      }
      hero={
        <DetailHero
          title={i.name}
          mono
          subtitle={
            <>
              {i.enabled ? (
                <Badge variant="success">Enabled</Badge>
              ) : (
                <Badge variant="secondary">Disabled</Badge>
              )}
              {isLag ? (
                <Badge variant="secondary" className="gap-1">
                  <Layers className="h-3 w-3" /> Aggregate
                </Badge>
              ) : (
                i.virtual && <Badge variant="secondary">Virtual</Badge>
              )}
              {i.lag && (
                <Link to="/interfaces/$id" params={{ id: i.lag.id }}>
                  <Badge variant="secondary" className="gap-1 hover:bg-muted">
                    <Layers className="h-3 w-3" />
                    Member of {i.lag.name}
                    {lacpLabel(i.lag) ? ` · ${lacpLabel(i.lag)}` : ""}
                    {i.lag.device.id !== i.device.id
                      ? ` · on ${i.lag.device.name}`
                      : ""}
                  </Badge>
                </Link>
              )}
              {!i.cable && i.mark_connected && <UndocumentedBadge />}
              {!i.cable && !i.mark_connected && i.reservation && (
                <ReservedBadge reservation={i.reservation} />
              )}
              {i.tunnel_terminations.map((tt) => (
                <Link
                  key={tt.id}
                  to="/tunnels/$id"
                  params={{ id: tt.tunnel.id }}
                  title={`${tt.role_display} termination on tunnel ${tt.tunnel.name}`}
                >
                  <Badge variant="secondary" className="gap-1 hover:bg-muted">
                    <Workflow className="h-3 w-3" />
                    {tt.tunnel.name}
                  </Badge>
                </Link>
              ))}
            </>
          }
          tags={
            i.tags.length > 0 && <TagList tags={i.tags} listTo="/interfaces" />
          }
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "ips", label: "IP addresses", count: ips.data?.count },
        ...(isLag
          ? [{ value: "members", label: "Members", count: lag.data?.count }]
          : []),
        ...(hasMacs
          ? [{ value: "macs", label: "MACs", count: macs.data.counts.present }]
          : []),
        ...(sensorCount > 0
          ? [{ value: "sensors", label: "Sensors", count: sensorCount }]
          : []),
        { value: "trace", label: "Trace" },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        <div className="mb-6 empty:hidden">
          <ObjectPinnedSensors
            parent={{ interface: i.id }}
            onOpen={(id) => {
              setSensor(id)
              setTab("sensors")
            }}
          />
        </div>
        <InterfaceOverview
          iface={i}
          ips={ips.data?.results ?? []}
          lag={isLag ? lag.data : undefined}
          onMembers={() => setTab("members")}
          uplink={macs.data?.uplink}
          macTable={hasMacs}
        />
      </DetailTab>
      {hasMacs && (
        <DetailTab value="macs">
          <InterfaceMacsPane iface={i} summary={macs.data} />
        </DetailTab>
      )}
      {isLag && (
        <DetailTab value="members">
          <LagMembers iface={i} summary={lag.data} loading={lag.isLoading} />
        </DetailTab>
      )}
      <DetailTab value="ips">
        <AssignedIpsPane
          scope={ipScope}
          canAddIp={canDo("ipaddress", "add")}
          canAssignIp={canDo("ipaddress", "change")}
          canChangeDevice={canDo("device", "change")}
        />
      </DetailTab>
      <DetailTab value="sensors">
        <PrtgSensorsSection
          scope={{ interface: i.id }}
          selected={sensor ?? undefined}
          onSelect={setSensor}
        />
      </DetailTab>
      <DetailTab value="trace">
        <div className="space-y-6">
          <TracePathStrip
            url={traceUrl("interface", i.id)}
            queryKey={["trace", "interface", i.id]}
            highlightPort={i.name}
          />
          <TraceSection
            url={traceUrl("interface", i.id)}
            queryKey={["trace", "interface", i.id]}
            focusNodeId={`dev:${i.device.id}`}
            urlKey="dir"
            name={`Trace · ${i.device.name} ${i.name}`}
          />
        </div>
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.interface" objectId={i.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.interface" objectId={i.id} />
      </DetailTab>

      <InterfaceDeleteDialog
        iface={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
      {resetting && (
        <PortResetDialog
          ports={[{ id: i.id, name: i.name }]}
          invalidate={[
            ["interface"],
            ["interfaces"],
            ["device-interfaces"],
            ["interface-macs"],
            ["interface-lag"],
          ]}
          onClose={() => setResetting(false)}
          onDone={() => setResetting(false)}
        />
      )}
      <PortReservationDialog
        target={
          reserving
            ? {
                kind: "interface",
                id: i.id,
                name: i.name,
                reservation: i.reservation,
              }
            : null
        }
        onClose={() => setReserving(false)}
      />
    </DetailShell>
  )
}

/** The interface's attributes, grouped into labelled tables - the detail that
 * used to crowd the page header. Only headline data (name, state) stays up
 * top; everything else, device and type included, reads here. */
function InterfaceOverview({
  iface: i,
  ips,
  lag,
  onMembers,
  uplink,
  macTable,
}: {
  iface: Interface
  /** The addresses the viewer may see, for the summary card. */
  ips: Interface["ip_addresses"]
  /** The bundle summary - set for aggregates once loaded. */
  lag?: InterfaceLagSummary
  onMembers: () => void
  /** How the uplink rules classify the port (#284). */
  uplink?: UplinkState
  /** Its device reads a MAC table, so Automatic has an answer. */
  macTable: boolean
}) {
  const { canDo } = useMe()
  const choices = useDcimChoices()
  const pluggable = new Set(choices.pluggable_interface_types)
  // A stack port in a ring derived from member order: where its cable
  // would be (components/stack-link-row).
  const stackLinks = useDerivedStackLinks(i.device.id, !i.cable)
  const derived = (!i.cable && stackLinks.data?.[i.id]) || null
  const attributes: KvRow[] = [
    {
      label: "Device",
      value: (
        <Link
          to="/devices/$id"
          params={{ id: i.device.id }}
          className="link font-mono"
        >
          {i.device.name}
        </Link>
      ),
    },
    {
      label: "Enabled",
      value: i.enabled ? "Yes" : "No",
    },
    // The hold's who/why - the badge alone says "Reserved" but not by whom
    // or what for, and that context is the whole point of a reservation.
    ...(!i.cable && !i.mark_connected && i.reservation
      ? [
          {
            label: "Reserved",
            value: (
              <span className="text-[13px]">
                {i.reservation.note || "No note"}
                <span className="text-muted-foreground">
                  {i.reservation.claimed_by
                    ? ` - by ${i.reservation.claimed_by}`
                    : ""}
                  {" · "}
                  <TimeCell iso={i.reservation.created_at} />
                </span>
              </span>
            ),
          } satisfies KvRow,
        ]
      : []),
    {
      label: "Management only",
      value: i.mgmt_only ? "Yes" : "No",
    },
    {
      label: "Type",
      value: i.type ? (
        <span className="font-mono text-[13px]">{i.type_display}</span>
      ) : (
        dash
      ),
    },
    // The optic in the cage (docs/dcim/inventory.md → Transceivers).
    ...(pluggable.has(i.type) || i.transceiver
      ? [
          {
            label: "Transceiver",
            value: (
              <span className="flex flex-wrap items-start justify-between gap-3">
                <TransceiverValue
                  iface={i}
                  canEdit={canDo("inventoryitem", "change")}
                />
                {/* The exact part in 3D, with its cord while cabled
                    (docs/dcim/pluggables.md). */}
                <PortPartThumb interfaceId={i.id} />
              </span>
            ),
          } satisfies KvRow,
        ]
      : []),
    { label: "Speed", value: i.speed || dash },
    { label: "Duplex", value: i.duplex || dash },
    {
      label: "PoE",
      value: i.poe_mode ? (
        <span>
          {i.poe_mode.toUpperCase()}
          {i.poe_type && (
            <span className="ml-1.5 text-muted-foreground">{i.poe_type}</span>
          )}
        </span>
      ) : (
        dash
      ),
    },
    {
      label: "WWN",
      value: i.wwn ? (
        <span className="font-mono text-[13px]">{i.wwn}</span>
      ) : (
        dash
      ),
    },
    {
      label: "MTU",
      value: i.mtu != null ? <span className="num">{i.mtu}</span> : dash,
    },
    {
      label: "MAC addresses",
      value:
        i.mac_addresses.length > 0 ? (
          <span className="flex flex-wrap items-center gap-2">
            {i.mac_addresses.map((m) => (
              <span key={m.id} className="inline-flex items-center gap-1">
                <Link
                  to="/macs/$mac"
                  params={{ mac: m.mac_address }}
                  className="link font-mono text-[13px]"
                >
                  {m.mac_address}
                </Link>
                {m.vendor && (
                  <span className="text-xs text-muted-foreground">
                    {m.vendor}
                  </span>
                )}
                {m.is_primary && i.mac_addresses.length > 1 && (
                  <Badge variant="secondary" className="h-4 px-1 text-[10px]">
                    primary
                  </Badge>
                )}
              </span>
            ))}
          </span>
        ) : (
          dash
        ),
    },
    { label: "Cables", value: <span className="num">{i.cable_count}</span> },
    ...(derived
      ? [
          {
            label: "Stack cable",
            value: (
              <DerivedStackLinkValue
                portId={i.id}
                deviceName={i.device.name}
                link={derived}
              />
            ),
          },
        ]
      : []),
    { label: "Description", value: i.description || dash },
  ]

  const switching: KvRow[] = [
    { label: "802.1Q mode", value: i.mode_display || dash },
    {
      label: "Untagged VLAN",
      value: i.vlan ? <VlanBadge vlan={i.vlan} /> : dash,
    },
    {
      label: "Tagged VLANs",
      value:
        i.tagged_vlans.length > 0 ? (
          <span className="flex flex-wrap gap-1">
            {i.tagged_vlans.map((v) => (
              <VlanBadge key={v.id} vlan={v} />
            ))}
          </span>
        ) : (
          dash
        ),
    },
    {
      label: "VRF",
      value: i.vrf ? (
        <Link
          to="/vrfs/$id"
          params={{ id: i.vrf.id }}
          className="link text-[13px]"
        >
          {i.vrf.name}
        </Link>
      ) : (
        <span className="text-muted-foreground">Global</span>
      ),
    },
    {
      label: "Uplink",
      value: <UplinkValue iface={i} uplink={uplink} macTable={macTable} />,
    },
  ]

  const relationships: KvRow[] = [
    {
      label: "Parent",
      value: i.parent ? (
        <Link
          to="/interfaces/$id"
          params={{ id: i.parent.id }}
          className="link font-mono"
        >
          {i.parent.name}
        </Link>
      ) : (
        dash
      ),
    },
    {
      label: "LAG",
      value: i.lag ? (
        <Link
          to="/interfaces/$id"
          params={{ id: i.lag.id }}
          className="link font-mono"
        >
          {i.lag.name}
        </Link>
      ) : (
        dash
      ),
    },
    {
      label: "Bridge",
      value: i.bridge ? (
        <Link
          to="/interfaces/$id"
          params={{ id: i.bridge.id }}
          className="link font-mono"
        >
          {i.bridge.name}
        </Link>
      ) : (
        dash
      ),
    },
    {
      label: "Tunnels",
      value:
        i.tunnel_terminations.length > 0 ? (
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
            {i.tunnel_terminations.map((tt) => (
              <span key={tt.id} className="inline-flex items-center gap-1">
                <Link
                  to="/tunnels/$id"
                  params={{ id: tt.tunnel.id }}
                  className="link text-[13px]"
                >
                  {tt.tunnel.name}
                </Link>
                <Badge variant="secondary" className="h-4 px-1 text-[10px]">
                  {tt.role_display}
                </Badge>
              </span>
            ))}
          </span>
        ) : (
          dash
        ),
    },
    {
      label: "Sub-interfaces",
      value: <span className="num">{i.child_count}</span>,
    },
  ]

  // The bundle at a glance. Peers are where the members' cables land: one
  // aggregate on one device is the plain case; two is MLAG/vPC and reads as
  // information, never a fault.
  const bundle: KvRow[] | null =
    i.type === "lag"
      ? [
          { label: "Protocol", value: i.lag_protocol_display || "Static" },
          ...(i.lag_protocol === "lacp"
            ? [
                { label: "LACP mode", value: i.lacp_mode || dash },
                { label: "LACP rate", value: i.lacp_rate || dash },
              ]
            : []),
          { label: "Mode", value: i.lag_mode_display || dash },
          { label: "Hash policy", value: i.lag_hash_policy_display || dash },
          {
            label: "MII monitor",
            value:
              i.lag_miimon != null ? (
                <span className="num">{i.lag_miimon} ms</span>
              ) : (
                dash
              ),
          },
          {
            label: "Min links",
            value:
              i.lag_min_links != null ? (
                <span className="inline-flex items-center gap-2">
                  <span className="num">{i.lag_min_links}</span>
                  {lag?.degraded && (
                    <Badge variant="warning">below min links</Badge>
                  )}
                </span>
              ) : (
                dash
              ),
          },
          {
            label: "Members",
            value: (
              <button
                type="button"
                onClick={onMembers}
                className="link num text-left"
              >
                {lag ? lag.count : i.lag_member_count}
              </button>
            ),
          },
          {
            label: "Capacity",
            value: lag?.capacity ? (
              <span className="inline-flex items-center gap-2">
                <span className="num">{lag.capacity}</span>
                {lag.unparsed_speeds > 0 && (
                  <span className="text-[11px] text-muted-foreground">
                    {lag.unparsed_speeds} without a speed
                  </span>
                )}
              </span>
            ) : (
              dash
            ),
          },
          {
            label:
              lag && lag.peers.length > 1
                ? "Peer aggregates"
                : "Peer aggregate",
            value:
              lag && lag.peers.length > 0 ? (
                <span className="flex flex-col gap-0.5">
                  {lag.peers.map((p) => (
                    <Link
                      key={p.id}
                      to="/interfaces/$id"
                      params={{ id: p.id }}
                      className="link font-mono text-[13px]"
                    >
                      {p.device.name}: {p.name}
                      <span className="pl-1 text-muted-foreground">
                        · {p.members} {p.members === 1 ? "link" : "links"}
                      </span>
                    </Link>
                  ))}
                  {lag.mixed_peers && (
                    <span className="text-[11px] text-muted-foreground">
                      Ends on {lag.peers.length} devices - only valid for an
                      MLAG / vPC pair
                    </span>
                  )}
                  {lag.unpaired.length > 0 && (
                    <span className="text-[11px] text-muted-foreground">
                      No peer aggregate: {lag.unpaired.join(", ")}
                    </span>
                  )}
                </span>
              ) : lag && lag.unpaired.length > 0 ? (
                <span className="text-[11px] text-muted-foreground">
                  No peer aggregate: {lag.unpaired.join(", ")}
                </span>
              ) : (
                dash
              ),
          },
        ]
      : null

  // The keychain by name only - its key is never on the interface.
  const macsec: KvRow[] = [
    { label: "MACsec", value: i.macsec_enabled ? "On" : "Off" },
    ...(i.macsec_enabled
      ? [
          {
            label: "Cipher",
            value: i.macsec_cipher_display || "Device default",
          },
          {
            label: "Keychain",
            value: i.macsec_keychain ? (
              <Link
                to="/routing-keychains/$id"
                params={{ id: i.macsec_keychain.id }}
                className="link"
              >
                {i.macsec_keychain.name}
              </Link>
            ) : (
              dash
            ),
          },
          {
            label: "Replay window",
            value:
              i.macsec_replay_window != null ? (
                <span className="num">{i.macsec_replay_window}</span>
              ) : (
                "Device default"
              ),
          },
        ]
      : []),
  ]

  return (
    <div className="space-y-6">
      <InterfaceDriftAlert deviceId={i.device.id} interfaceId={i.id} />
      <div className="grid gap-6 lg:grid-cols-2">
        <div className="space-y-6">
          <KvCard title="Interface" rows={attributes} />
          {bundle && <KvCard title="Bundle" rows={bundle} />}
          <KvCard title="Switching" rows={switching} />
          <KvCard title="MACsec" rows={macsec} />
          <KvCard title="Relationships" rows={relationships} />
          <InterfaceRoutingCard
            interfaceId={i.id}
            deviceId={i.device.id}
            evpnMhUplink={i.evpn_mh_uplink}
          />
          {ips.length > 0 && (
            // The addresses at a glance - the IP tab stays where they're
            // assigned and removed.
            <div className="overflow-hidden rounded-lg border border-border bg-card">
              <div className="flex items-center justify-between border-b border-border px-4 py-2">
                <h2 className="text-sm font-semibold">IP addresses</h2>
                <Badge variant="secondary">{ips.length}</Badge>
              </div>
              <ul className="divide-y divide-border">
                {ips.map((ip) => (
                  <li key={ip.id}>
                    <Link
                      to="/ips/$id"
                      params={{ id: ip.id }}
                      className="link block px-4 py-2 font-mono text-[13px] hover:bg-muted/60"
                    >
                      {ip.ip_address}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <CustomFieldValues
            model="interface"
            values={i.custom_fields}
            layout="cards"
          />
        </div>
        {i.cable && (
          <div className="rounded-lg border border-border bg-card p-4">
            <TracePreview
              url={traceUrl("interface", i.id)}
              queryKey={["trace", "interface", i.id]}
              highlightPort={i.name}
              originInterfaceId={i.id}
              originDeviceId={i.device.id}
            />
          </div>
        )}
        {lag && lag.count > 0 && (
          // An aggregate has no cable of its own - its members do. Their runs
          // are the bundle's physical legs, drawn the way the device overview
          // draws them.
          <div className="rounded-lg border border-border bg-card p-4">
            <LagRuns iface={i} summary={lag} />
          </div>
        )}
      </div>
    </div>
  )
}

// Config-drift callout on the interface detail page - lists exactly what SNMP
// observed that differs from the source of truth, with a link into the device's
// Drift panel to review/accept. Renders nothing when there's no drift.
function InterfaceDriftAlert({
  deviceId,
  interfaceId,
}: {
  deviceId: string
  interfaceId: string
}) {
  const q = useQuery({
    queryKey: ["device-snmp-drift", deviceId],
    queryFn: () =>
      api<{ drift: SnmpDriftItem[] }>(
        `/api/monitoring/devices/${deviceId}/snmp/drift/`
      ),
  })
  const items = (q.data?.drift ?? []).filter(
    (it) => "interface_id" in it && it.interface_id === interfaceId
  )
  if (items.length === 0) return null
  return (
    <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-4">
      <div className="mb-1.5 flex items-center gap-2 text-sm font-semibold text-amber-700 dark:text-amber-400">
        <TriangleAlert className="h-4 w-4" />
        Config drift on this interface
      </div>
      <p className="mb-2 text-[12px] text-muted-foreground">
        SNMP observed values that differ from the source of truth. Review and
        accept them in the device's{" "}
        <Link to="/devices/$id" params={{ id: deviceId }} className="link">
          Drift panel
        </Link>{" "}
        - nothing changes here until you do.
      </p>
      <ul className="space-y-1.5 text-[13px]">
        {items.map((it) => (
          <li key={driftKey(it)}>
            <DriftDescription item={it} />
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Uplink: Automatic / Always / Never, and what Automatic decided (#284). */
function UplinkValue({
  iface,
  uplink,
  macTable,
}: {
  iface: Interface
  uplink?: UplinkState
  macTable: boolean
}) {
  const mode = uplinkModeOf(iface)
  if (mode === "always") return <span>Always</span>
  if (mode === "never") return <span>Never</span>
  // Automatic says yes or no once there is something to decide on.
  if (!uplink || (!macTable && uplink.reasons.length === 0))
    return <span>Automatic</span>
  return (
    <span>
      Automatic
      <span className="text-muted-foreground">
        {" · "}
        {uplink.is && uplink.reasons.length
          ? `yes, ${uplinkWhy(uplink.reasons[0])}`
          : uplink.is
            ? "yes"
            : "no"}
      </span>
    </span>
  )
}

/**
 * The port's MACs tab (#284): what the switch learned on it - present ones,
 * or All with the history the tenant keeps. On an uplink these are the MACs
 * seen through the port, each with where it really sits.
 */
function InterfaceMacsPane({
  iface,
  summary,
}: {
  iface: Interface
  summary: InterfaceMacs
}) {
  const { canDo } = useMe()
  const [state, setState] = useState<"present" | "all">("present")
  const [page, setPage] = useState(1)
  const q = useQuery({
    queryKey: ["interface-macs", iface.id, state, page],
    queryFn: () =>
      api<InterfaceMacs>(
        `/api/monitoring/interfaces/${iface.id}/macs/?state=${state}&limit=${MAC_PAGE}&cursor=${(page - 1) * MAC_PAGE}`
      ),
    placeholderData: keepPreviousData,
  })
  const data = q.data ?? summary
  const total = data.counts[state]
  const pages = Math.max(1, Math.ceil(total / MAC_PAGE))
  const uplink = data.uplink
  // One page holds the whole list: sorting it sorts everything.
  const columns = useMemo(
    () =>
      buildLearnedMacColumns<InterfaceMacs["results"][number]>({
        include: [
          "mac",
          "vendor",
          "vlan",
          "ip",
          "name",
          ...(uplink.is ? (["location"] as LearnedMacColumnId[]) : []),
          "first_seen",
          "last_seen",
          "state",
        ],
        sortable: pages <= 1,
      }),
    [uplink.is, pages]
  )
  const reason = uplink.reasons.at(0)
  return (
    <div className="space-y-3">
      {uplink.is && (
        <p className="flex items-center gap-2 text-[13px]">
          <UplinkBadge uplink={uplink} label="Uplink" />
          {reason?.code === "lldp" && reason.neighbor ? (
            <span>
              LLDP neighbour{" "}
              <span className="font-mono">{reason.neighbor}</span>
            </span>
          ) : (
            <span>{reason?.text ?? "Set on the interface"}</span>
          )}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <SegmentedTabs
          value={state}
          onValueChange={(v) => {
            setState(v)
            setPage(1)
          }}
          items={[
            { value: "present", label: "Present", count: data.counts.present },
            { value: "all", label: "All", count: data.counts.all },
          ]}
        />
        {canDo("device", "change") && (
          // No per-port read exists: SNMP walks the whole table.
          <RefreshMacsButton deviceId={iface.device.id} className="ml-auto" />
        )}
      </div>
      {q.isLoading ? (
        <Loading />
      ) : q.isError ? (
        <QueryError error={q.error} />
      ) : data.results.length === 0 ? (
        <EmptyState title="No MACs learned on this port yet." />
      ) : (
        <DataTable
          data={data.results}
          columns={columns}
          embedded
          // The name gives way first; the location never truncates.
          flexColumn="name"
          serverPagination={
            pages > 1
              ? {
                  page,
                  pageCount: pages,
                  totalRows: total,
                  onPageChange: setPage,
                }
              : undefined
          }
        />
      )}
    </div>
  )
}

/** "LACP active" / "LACP" / "PAgP" for a member's chip; "" for static. */
function lacpLabel(lag: NonNullable<Interface["lag"]>): string {
  if (lag.lag_protocol === "lacp")
    return lag.lacp_mode ? `LACP ${lag.lacp_mode}` : "LACP"
  if (lag.lag_protocol === "pagp") return "PAgP"
  return ""
}

/** The aggregate's members as the shared interface table. A Device column
 * appears only when the members span stack members. */
function LagMembers({
  iface,
  summary,
  loading,
}: {
  iface: Interface
  summary?: InterfaceLagSummary
  loading: boolean
}) {
  const rows = summary?.results ?? []
  const spansDevices = rows.some((r) => r.device.id !== iface.device.id)
  const columns = useMemo(
    () =>
      buildInterfaceColumns<Interface>({
        include: [
          ...(spansDevices ? (["device"] as const) : []),
          "name",
          "type",
          "status",
          "enabled",
          "speed",
          "cables",
        ],
      }),
    [spansDevices]
  )
  if (loading) return <Loading />
  if (rows.length === 0)
    return (
      <EmptyState title="No members yet">
        Set a port's LAG / aggregate field to {iface.name} to add it.
      </EmptyState>
    )
  return <DataTable data={rows} columns={columns} embedded />
}

/** A cabled run as the path-strip row draws it. */
type Run = React.ComponentProps<typeof PathRow>["run"]

/** The member cables' end-to-end runs, one strip each. Members may sit on
 * several stack devices, so each device's paths are fetched once (the same
 * cache key the device overview uses) and filtered to this aggregate. */
function LagRuns({
  iface,
  summary,
}: {
  iface: Interface
  summary: InterfaceLagSummary
}) {
  const deviceIds = [...new Set(summary.results.map((r) => r.device.id))]
  const queries = useQueries({
    queries: deviceIds.map((id) => ({
      queryKey: ["device-paths", id],
      queryFn: () => api<{ runs: Run[] }>(`/api/devices/${id}/paths/`),
    })),
  })
  const loading = queries.some((q) => q.isLoading)
  const runs = queries
    .flatMap((q) => q.data?.runs ?? [])
    .filter((r) => r.origin.lag?.id === iface.id)
  return (
    <>
      <div className="mb-1.5 flex items-center gap-2">
        <span className="text-[10px] font-semibold tracking-[0.08em] text-muted-foreground uppercase">
          Member runs
        </span>
        <span className="num text-[10px] text-muted-foreground">
          {runs.length} of {summary.count} cabled
        </span>
      </div>
      {loading ? (
        <Loading className="min-h-16" />
      ) : runs.length === 0 ? (
        <p className="text-[12px] text-muted-foreground">
          No member is cabled yet.
        </p>
      ) : (
        <div className="divide-y divide-border">
          {runs.map((run, n) => (
            <PathRow key={`${run.origin.name}:${n}`} run={run} />
          ))}
        </div>
      )}
    </>
  )
}
