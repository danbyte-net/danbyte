import * as React from "react"
import { useEffect, useMemo, useRef, useState } from "react"
import { useQueries, useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"

import { api, formatBytes } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { formatMemory } from "@/lib/memory-size"
import type {
  Device,
  DeviceSnmp,
  DeviceType,
  FacePort,
  FacePorts,
  Interface,
  InventoryItemRow,
  Paginated,
  SnmpDriftItem,
  TerminationKind,
  VLANMini,
} from "@/lib/api"
import {
  CONNECTOR_MM,
  MIN_LABEL_PX,
  normalizePortName,
  PANEL_MM,
  PX_PER_MM,
  renderTemplateName,
} from "@/lib/faceplate-geometry"
import {
  bayHex,
  EMPTY_LEGEND,
  legendContent,
  PORT_NEUTRAL,
  portCapabilityHex,
  portHex,
  portOverlayStyle,
  portState,
  portTintStyle,
  type LegendContent,
  type PortState,
} from "@/lib/faceplate-colors"
import {
  HardwareStatusKey,
  AirflowKey,
  ModuleBayKey,
  SpeedScale,
  useReportLegend,
  type LegendReporter,
} from "@/components/speed-scale"
import { InventoryItemDialog } from "@/components/device-inventory-pane"
import {
  PartStatusMenuItems,
  PartStatusPicker,
  useCanSetPartStatus,
} from "@/components/part-status"
import type { PartRef } from "@/components/part-status"
import { PointerMenu } from "@/components/pointer-menu"
import { StatusBadge } from "@/components/status-badge"
import { InstallModuleDialog } from "@/components/device-modules-pane"
import { ConnectCableDialog } from "@/components/connect-cable-dialog"
import { interfacePort, useDeviceMenus } from "@/components/model-viewer-menus"
import type { DeviceMenuTarget } from "@/components/model-viewer-menus"
import { VlanBadge } from "@/components/cells/vlan-badge"
import { useMe } from "@/lib/use-me"
import {
  autoLayout,
  composeModuleFaceplates,
  facePortsOnSide,
  markerTerminationKind,
  resolveLayout,
  type FaceplateDoc,
  type FaceplateSide,
  type PortComponent,
  type ResolvedFaceplate,
  type ResolvedGroup,
  type ResolvedSlot,
  type SlotKind,
} from "@/lib/faceplate-layout"
import {
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
} from "@/components/ui/hover-card"
import { cableState } from "@/lib/cable-state"
import {
  effectivePortLabelSource,
  fitLabelFontPx,
  portLabelText,
  type PortLabelFacts,
} from "@/lib/port-label"
import type { DevicePortLabels, PortLabelSource } from "@/lib/api"
import { usePortLabelsShown } from "@/lib/port-labels-pref"
import { displayScale } from "@/lib/photo-calibration"
import { cn } from "@/lib/utils"
import { TruncatedText } from "@/components/ui/truncated-text"

/**
 * Draws a device's front panel at millimetre-true scale - the "switch
 * builder". Connector cages are sized from real form-factor dimensions
 * (SFF-8432 SFP, QSFP MSA, EIA-310 panel), so an SFP28 field reads narrower
 * than the QSFP28 uplinks beside it, exactly like the hardware. Layout comes
 * from the device type's saved faceplate document when one exists (the
 * drag-and-drop builder), else from `autoLayout()` - same doc shape either
 * way, one render path. Color carries state only; every interface links to
 * its page and carries a tooltip; live SNMP facts overlay as dots.
 */

/** Live (observed) facts for one port, keyed by normalized interface name -
 * read-only SNMP data drawn OVER the intent, never instead of it. */
export interface ObservedPort {
  oper_status: string
  admin_status: string
  speed_mbps: string
}

// normalizePortName moved to the pure-geometry lib so the 3D world math (and
// its tests) can share it; re-exported because consumers import it from here.
export { normalizePortName }

/** Observed per-port facts from the device's last SNMP poll - shares the
 * ["device-snmp", id] cache with the SNMP tab, so no extra polling. Returns
 * null until data exists (device never polled / SNMP not set up). */
export function useObservedPorts(
  deviceId: string | undefined
): Map<string, ObservedPort> | null {
  const q = useQuery({
    queryKey: ["device-snmp", deviceId],
    queryFn: () => api<DeviceSnmp>(`/api/monitoring/devices/${deviceId}/snmp/`),
    enabled: !!deviceId,
    staleTime: 60_000,
  })
  return useMemo(() => {
    const rows = q.data?.interfaces ?? []
    if (rows.length === 0) return null
    const map = new Map<string, ObservedPort>()
    for (const o of rows) {
      if (!o.name) continue
      map.set(normalizePortName(o.name), {
        oper_status: o.oper_status,
        admin_status: o.admin_status,
        speed_mbps: o.speed_mbps,
      })
    }
    return map.size ? map : null
  }, [q.data])
}

// UniFi-style speed tint on cabled ports: ≥10G sky, 1–5G emerald, <1G amber.
// State logic + hex mirror live in `@/lib/faceplate-colors` (shared with 3D);
// these are the 2D CSS classes for the same states.
const PORT_STATE_CLASS: Record<PortState, string> = {
  fast: "border-sky-500/70 bg-sky-500/15 text-sky-700 dark:text-sky-300",
  gig: "border-emerald-500/70 bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
  slow: "border-amber-500/70 bg-amber-500/15 text-amber-700 dark:text-amber-300",
  cabled:
    "border-emerald-500/70 bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
  free: "border-border bg-muted/40 text-muted-foreground",
  disabled: "border-dashed border-border/70 text-muted-foreground/40",
}

function VlanLink({ vlan }: { vlan: VLANMini }) {
  return <VlanBadge vlan={vlan} />
}

function VlanRow({ i }: { i: Interface }) {
  const trunk = i.mode === "tagged" || i.mode === "tagged-all"
  if (trunk)
    return (
      <>
        trunk
        {i.vlan && (
          <>
            {" · native "}
            <VlanLink vlan={i.vlan} />
          </>
        )}
        {i.mode === "tagged-all"
          ? " · all VLANs"
          : i.tagged_vlans.length
            ? ` · ${i.tagged_vlans.length} tagged`
            : null}
      </>
    )
  if (i.vlan)
    return (
      <>
        {"access · "}
        <VlanLink vlan={i.vlan} />
      </>
    )
  return null
}

function liveDotClass(o: ObservedPort): string {
  if (o.admin_status === "down") return "bg-zinc-400 dark:bg-zinc-600"
  return o.oper_status === "up" ? "bg-emerald-500" : "bg-red-500"
}

function liveLine(o: ObservedPort): string {
  if (o.admin_status === "down") return "live: admin down"
  const speed =
    o.oper_status === "up" && o.speed_mbps && Number(o.speed_mbps) > 0
      ? ` · ${Number(o.speed_mbps) >= 1000 ? `${Number(o.speed_mbps) / 1000}G` : `${o.speed_mbps}M`}`
      : ""
  return `live: ${o.oper_status || "?"}${speed}`
}

// ─── port cage ──────────────────────────────────────────────────────────────

/** A port's label fitted inside its marker or cage: an SVG the size of the
 * box, the text sized by `fitLabelFontPx` for that box, so however long the
 * label it never leaves the port (the box is the viewport and the fit keeps
 * the glyphs inside it). `w`/`h` are the box's dimensions in ANY unit with
 * the right aspect - CSS px for a cage, photo px for a photo marker. */
export function PortLabelText({
  text,
  w,
  h,
  color = "#ffffff",
  topInset = 0,
}: {
  text: string
  w: number
  h: number
  color?: string
  /** Box height (same unit as `h`) reserved at the top - the rendered cage
   * keeps its port number there, above the label. */
  topInset?: number
}) {
  const bh = h - topInset
  if (!text || w <= 0 || bh <= 0) return null
  const fs = fitLabelFontPx(text, w, bh)
  if (fs <= 0) return null
  return (
    <svg
      aria-hidden
      className="pointer-events-none absolute inset-0 h-full w-full"
      viewBox={`0 0 ${w} ${h}`}
      preserveAspectRatio="xMidYMid meet"
    >
      <text
        x={w / 2}
        y={topInset + bh / 2}
        textAnchor="middle"
        dominantBaseline="central"
        fontSize={fs}
        fontWeight={600}
        fontFamily="'Inter Variable', Inter, ui-sans-serif, system-ui, sans-serif"
        fill={color}
        stroke="rgba(0,0,0,0.65)"
        strokeWidth={fs * 0.14}
        paintOrder="stroke"
      >
        {text}
      </text>
    </svg>
  )
}

/** What the faceplate below prints inside its port markers: the source in
 * force on THIS device (deployment setting + the device's override) and the
 * colour. FaceplateView provides it; a cage or marker outside a view falls
 * back to the deployment setting alone. */
const PortLabelContext = React.createContext<{
  source: PortLabelSource
  color: string
} | null>(null)

export function usePortLabelStyle(): {
  source: PortLabelSource
  color: string
} {
  const ctx = React.useContext(PortLabelContext)
  const { faceplatePortLabels, faceplatePortLabelColor } = useMe()
  const shown = usePortLabelsShown()
  const style = ctx ?? {
    source: faceplatePortLabels,
    color: faceplatePortLabelColor,
  }
  return shown ? style : { ...style, source: "" }
}

/** The facts a port offers a label - one shape for a live Interface row and
 * a face-ports entry, so the text rule lives in one place. */
function ifaceLabelFacts(i: Interface): PortLabelFacts {
  return {
    label: i.label,
    hideLabel: i.hide_label,
    cableLabel: i.cable?.label,
    peerDevice: i.link_peer?.device,
    peerPortLabel: i.link_peer?.port_label,
    color: i.label_color,
  }
}
function facePortLabelFacts(fp: FacePort): PortLabelFacts {
  return {
    label: fp.label,
    hideLabel: fp.label_hidden,
    cableLabel: fp.cable_label,
    peerDevice: fp.peer?.device,
    peerPortLabel: fp.peer?.port_label,
    color: fp.label_color,
  }
}

/** A cabled port a page traces where it stands - the rack page opens the
 * run's trace dialog rather than the port's own page. */
export interface PortTrace {
  /** An interface traces from the port; any other kind by its cable. */
  kind: "interface" | "cable"
  /** The interface's id, or the cable's. */
  id: string
  /** The port, and the device it is on, for the dialog's title. */
  name: string
  device: string
}

const PortTraceContext = React.createContext<((t: PortTrace) => void) | null>(
  null
)

/** Inside it, a plain press on a cabled port calls `onTrace` instead of
 * following the port's link. A free port, and a press with a modifier key
 * (a new tab), keep the link. Null leaves every port its link. */
export function PortTraceProvider({
  onTrace,
  children,
}: {
  onTrace: ((t: PortTrace) => void) | null
  children: React.ReactNode
}) {
  return (
    <PortTraceContext.Provider value={onTrace}>
      {children}
    </PortTraceContext.Provider>
  )
}

/** A right-click on a port or bay of the face: the device menus (see
 * `model-viewer-menus`) at the pointer. Null where the face offers none -
 * no device, or a host that opted out. */
type FaceMenu = (
  e: React.MouseEvent,
  target: DeviceMenuTarget,
  deviceName?: string
) => void

const FaceMenuContext = React.createContext<FaceMenu | null>(null)

/** A marker's contextmenu handler for `target`, or undefined when the
 * face has no menus. */
function faceMenuHandler(
  menu: FaceMenu | null,
  target: DeviceMenuTarget | null,
  deviceName?: string
): React.MouseEventHandler | undefined {
  if (!menu || !target) return undefined
  return (e) => menu(e, target, deviceName)
}

/** A port link's click handler that traces instead of navigating. */
function traceInstead(go: () => void): React.MouseEventHandler {
  return (e) => {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)
      return
    e.preventDefault()
    go()
  }
}

/** The port number kept above the label in a rendered cage needs this much
 * cage height (CSS px): an 8 px number band plus room for a readable label.
 * A life-size RJ45 cage is about 20 px; shorter cages print the label alone. */
const CAGE_NUMBER_MIN_H = 18

/** One connector cage, mm-sized. Interfaces get state color + link + hover
 * card; other component kinds render as static cages with a title tooltip;
 * unmatched ports are dashed ghosts; blanks are empty cages. */
function Cage({
  r,
  scale,
  observed,
}: {
  r: ResolvedSlot
  scale: number
  observed?: ObservedPort
}) {
  const dims = CONNECTOR_MM[r.family]
  const style = {
    width: Math.round(dims.w * scale),
    height: Math.round(dims.h * scale),
  }
  const showNum = style.width >= MIN_LABEL_PX

  if (r.slot.t === "label") {
    return (
      <span className="flex items-center px-0.5 font-mono text-[9px] whitespace-nowrap text-muted-foreground">
        {r.slot.text}
      </span>
    )
  }

  if (r.slot.t === "blank" || (r.slot.t === "port" && !r.component)) {
    // Unpopulated cage / layout slot whose component is gone → ghost.
    return (
      <span
        style={style}
        title={r.slot.t === "port" ? `${r.slot.name} (missing)` : undefined}
        className="num flex items-center justify-center rounded-[3px] border border-dashed border-border/60 text-[9px] leading-none text-muted-foreground/40"
      >
        {r.slot.t === "port" && showNum ? (r.num ?? "·") : ""}
      </span>
    )
  }

  // Non-interface component (console / power / aux / panel port): static cage.
  if (r.kind !== "interface" || !r.iface) {
    return (
      <span
        style={style}
        title={`${r.component!.name}${r.component!.type ? ` · ${r.component!.type}` : ""}`}
        className="num flex items-center justify-center rounded-[3px] border border-border bg-muted/40 text-[9px] leading-none font-medium text-muted-foreground"
      >
        {showNum ? (r.num ?? "·") : ""}
      </span>
    )
  }

  return (
    <InterfaceCage
      i={r.iface}
      num={r.num}
      style={style}
      showNum={showNum}
      observed={observed}
    />
  )
}

/** An interface's cage. Its own component, so the hooks run on every render
 * of it and the cages that need none (blank, console, power) don't pay. */
function InterfaceCage({
  i,
  num,
  style,
  showNum,
  observed,
}: {
  i: Interface
  num: ResolvedSlot["num"]
  style: { width: number; height: number }
  showNum: boolean
  observed?: ObservedPort
}) {
  const { faceplateMarkedLit } = useMe()
  const labelStyle = usePortLabelStyle()
  const onTrace = React.useContext(PortTraceContext)
  const faceMenu = React.useContext(FaceMenuContext)
  const state = portState(i)
  const portLabel = portLabelText(labelStyle.source, ifaceLabelFacts(i))
  const keepNumber = showNum && style.height >= CAGE_NUMBER_MIN_H
  const trunk = i.mode === "tagged" || i.mode === "tagged-all"
  const hasVlan = trunk || !!i.vlan
  // Cabled ports wear their speed TIER (shared ramp); free ports get a muted
  // capability outline from their type's max speed; disabled stays neutral.
  const tint = { ...i, type: i.type_display || i.type }
  // A port that is only "marked connected" lights up too when the deployment
  // asks for it (Settings → Devices & maps → Devices → Faceplates).
  const markedLit = faceplateMarkedLit && cableState(i) === "marked"
  const cabled = (state !== "free" && state !== "disabled") || markedLit
  // The tier colour helpers key off "has a cable"; a lit marked port borrows
  // the cabled path so it draws in its speed tier, not the free grey.
  const tintAsCabled = markedLit ? { ...tint, cable: true } : tint
  const capability = portCapabilityHex(tint)
  return (
    <HoverCard openDelay={100} closeDelay={80}>
      <HoverCardTrigger asChild>
        <Link
          to="/interfaces/$id"
          params={{ id: i.id }}
          onClick={
            onTrace && i.cable
              ? traceInstead(() =>
                  onTrace({
                    kind: "interface",
                    id: i.id,
                    name: i.name,
                    device: i.device.name,
                  })
                )
              : undefined
          }
          onContextMenu={faceMenuHandler(
            faceMenu,
            { port: interfacePort(i) },
            i.device.name
          )}
          data-cable-state={cableState(i)}
          data-port-name={i.name}
          data-port-kind="interface"
          data-port-id={i.id}
          style={
            cabled
              ? { ...style, ...portTintStyle(portHex(tintAsCabled)) }
              : cableState(i) === "reserved"
                ? // Directly reserved (no cable yet) - amber outline so the
                  // hold reads on the panel, matching the utilization card.
                  {
                    ...style,
                    borderColor: "#f59e0bb3",
                    ["--port-color" as never]: "#f59e0b",
                  }
                : capability
                  ? {
                      ...style,
                      borderColor: `${capability}73`,
                      ["--port-color" as never]: capability,
                    }
                  : { ...style, ["--port-color" as never]: "#a1a1aa" }
          }
          className={cn(
            "num relative flex items-center justify-center rounded-[3px] border text-[9px] leading-none font-medium transition-colors hover:border-primary hover:text-foreground",
            !cabled && PORT_STATE_CLASS[state]
          )}
        >
          {portLabel ? (
            <>
              {/* The number stays, small, along the top edge; the label is
                  fitted to what is left below it. A cage too short for both
                  prints the label alone - the hover card still names the port. */}
              {keepNumber && (
                <span
                  aria-hidden
                  className="absolute top-0 right-0 left-0 text-center text-[7px] leading-[8px] opacity-70"
                >
                  {num ?? ""}
                </span>
              )}
              <PortLabelText
                text={portLabel}
                w={style.width}
                h={style.height}
                color={i.label_color || labelStyle.color}
                topInset={keepNumber ? 8 : 0}
              />
            </>
          ) : showNum ? (
            (num ?? "·")
          ) : (
            ""
          )}
          {trunk && (
            <span
              className="absolute inset-x-1 top-0 h-[2px] rounded-b bg-current opacity-70"
              aria-hidden
            />
          )}
          {observed && (
            <span
              className={cn(
                "absolute -right-0.5 -bottom-0.5 h-1.5 w-1.5 rounded-full ring-1 ring-background",
                liveDotClass(observed)
              )}
              aria-hidden
            />
          )}
        </Link>
      </HoverCardTrigger>
      <HoverCardContent
        side="top"
        className="grid gap-0.5 font-mono text-[11px] whitespace-nowrap"
      >
        <PortHoverBody
          i={i}
          state={state}
          hasVlan={hasVlan}
          observed={observed}
        />
      </HoverCardContent>
    </HoverCard>
  )
}

// ─── configurable hover card ────────────────────────────────────────────────

const PORT_POPOVER_DEFAULTS = [
  "name",
  "type",
  "state",
  "peer",
  "vlan",
  "live",
  "ips",
]

/** The admin-ordered field list for the port hover card - the component
 * analogue of the floor-plan tile popover (Settings → Devices & maps → Devices → Port pop-up). */
function usePortPopoverFields(): string[] {
  const q = useQuery({
    queryKey: ["component-popover"],
    queryFn: () => api<{ fields: string[] }>("/api/component-popover/"),
    staleTime: 5 * 60_000,
  })
  return q.data?.fields ?? PORT_POPOVER_DEFAULTS
}

function PortHoverBody({
  i,
  state,
  hasVlan,
  observed,
}: {
  i: Interface
  state: PortState
  hasVlan: boolean
  observed?: ObservedPort
}) {
  const fields = usePortPopoverFields()
  const rows: Record<string, React.ReactNode> = {
    name: (
      <>
        <Link
          to="/interfaces/$id"
          params={{ id: i.id }}
          className="link font-semibold"
        >
          {i.name}
        </Link>
        {i.label && <div className="text-muted-foreground">{i.label}</div>}
      </>
    ),
    type: i.type_display ? <div>{i.type_display}</div> : null,
    state: (
      <div>
        {state === "disabled"
          ? "disabled"
          : state === "free"
            ? "enabled · no cable"
            : `up${i.speed ? ` · ${i.speed}` : ""}${
                i.cable?.type ? ` · ${i.cable.type}` : ""
              }`}
      </div>
    ),
    peer: <FarEnd peer={i.link_peer} />,
    vlan: hasVlan ? (
      <div>
        <VlanRow i={i} />
      </div>
    ) : null,
    live: observed ? (
      <div className="text-muted-foreground">{liveLine(observed)}</div>
    ) : null,
    ips: i.ip_addresses.length ? (
      <>
        {i.ip_addresses.slice(0, 3).map((ip) => (
          <Link
            key={ip.id}
            to="/ips/$id"
            params={{ id: ip.id }}
            className="link"
          >
            {ip.ip_address}
          </Link>
        ))}
      </>
    ) : null,
    description: i.description ? (
      <div className="max-w-56 truncate text-muted-foreground">
        {i.description}
      </div>
    ) : null,
    mac: i.mac_address ? <div>{i.mac_address}</div> : null,
    mtu: i.mtu != null ? <div>MTU {i.mtu}</div> : null,
    lag: i.lag ? <div>LAG {i.lag.name}</div> : null,
    tags: i.tags.length ? (
      <div className="text-muted-foreground">
        {i.tags.map((t) => t.name).join(", ")}
      </div>
    ) : null,
  }
  return (
    <>
      {fields.map((key) => (
        <React.Fragment key={key}>{rows[key] ?? null}</React.Fragment>
      ))}
    </>
  )
}

/** A port's far end on its hover card: `→ device:port`, as the 3D port card
 * writes it. A cable that reaches no device (a circuit) names only what it
 * has; nothing when it reaches nothing named. */
function FarEnd({ peer }: { peer?: { device: string; port: string } | null }) {
  if (!peer || (!peer.device && !peer.port)) return null
  return (
    <div>
      → {peer.device}
      {peer.device && peer.port && (
        <span className="text-muted-foreground">:</span>
      )}
      {peer.port}
    </div>
  )
}

/** The far end on a power / console / aux / panel-port marker's card, which
 * has fixed rows otherwise: shown where the hover fields include it. */
function MarkerFarEnd({ peer }: { peer?: FacePort["peer"] }) {
  const fields = usePortPopoverFields()
  return fields.includes("peer") ? <FarEnd peer={peer} /> : null
}

// ─── group (banked zigzag grid) ─────────────────────────────────────────────

function chunk<T>(list: T[], size: number): T[][] {
  if (size <= 0) return [list]
  const out: T[][] = []
  for (let i = 0; i < list.length; i += size) out.push(list.slice(i, i + size))
  return out
}

function GroupBlock({
  group: g,
  scale,
  observed,
  showLabel,
}: {
  group: ResolvedGroup
  scale: number
  observed?: Map<string, ObservedPort> | null
  /** Print the derived interface prefix ("Ethernet1/") before the cages -
   * a deployment setting, off by default: on dense switches it pushes the
   * panel past its card. Authored label slots always render. */
  showLabel: boolean
}) {
  const cells = g.resolved.filter((r) => r.slot.t !== "label")
  const labels = g.resolved.filter((r) => r.slot.t === "label")
  const pitch = Math.max(...cells.map((r) => CONNECTOR_MM[r.family].pitch), 0)
  const maxW = Math.max(...cells.map((r) => CONNECTOR_MM[r.family].w), 0)
  const colGap = Math.max(0, Math.round((pitch - maxW) * scale))
  const rowGap = Math.round(PANEL_MM.rowGap * scale)
  const banks = chunk(cells, g.bank > 0 ? g.bank : cells.length)

  return (
    <div
      className="flex items-center gap-2"
      style={g.gapMm ? { marginLeft: Math.round(g.gapMm * scale) } : undefined}
    >
      {showLabel && g.label && (
        // Auto-derived from the interface prefix, which can be arbitrarily
        // long - capped so it can't run into the next group's cages (#130);
        // hover reveals the full name only when actually clipped.
        <TruncatedText className="num block w-fit max-w-[72px] shrink-0 font-mono text-[9px] text-muted-foreground">
          {g.label}
        </TruncatedText>
      )}
      {labels.map((r, i) => (
        <Cage key={`lbl-${i}`} r={r} scale={scale} />
      ))}
      <div
        className="flex items-center"
        style={{ gap: Math.round(PANEL_MM.bankGap * scale) }}
      >
        {banks.map((bank, bi) => (
          <div
            key={bi}
            className="grid grid-flow-col items-center justify-items-center"
            style={{
              gridTemplateRows: `repeat(${g.rows}, minmax(0, 1fr))`,
              columnGap: colGap,
              rowGap,
            }}
          >
            {bank.map((r, i) => (
              <Cage
                key={
                  r.component?.id ??
                  `${g.id}-${bi}-${i}` /* blanks/ghosts have no id */
                }
                r={r}
                scale={scale}
                observed={
                  r.iface
                    ? observed?.get(normalizePortName(r.iface.name))
                    : undefined
                }
              />
            ))}
          </div>
        ))}
      </div>
    </div>
  )
}

/** Resolved groups arranged into per-U lanes (`g.u`, default 1), stacked
 * vertically - a 2U device draws its slot-1 groups above its slot-2 groups.
 * Dividers separate adjacent groups of different families within a lane. */
function FaceplateLanes({
  resolved,
  scale,
  observed,
}: {
  resolved: ResolvedFaceplate
  scale: number
  observed?: Map<string, ObservedPort> | null
}) {
  const { faceplateGroupLabels } = useMe()
  const byLane = new Map<number, ResolvedGroup[]>()
  for (const g of resolved.groups) {
    const lane = g.u ?? 1
    const list = byLane.get(lane)
    if (list) list.push(g)
    else byLane.set(lane, [g])
  }
  const laneNos = [...byLane.keys()].sort((a, b) => a - b)
  const multi = laneNos.length > 1

  return (
    <div
      className="flex flex-col justify-center"
      style={{ rowGap: Math.round(PANEL_MM.rowGap * 2 * scale) }}
    >
      {laneNos.map((no) => {
        const laneGroups = byLane.get(no)!
        // A group spanning >1 U makes its lane that many units tall.
        const spanU = laneGroups.reduce((m, g) => Math.max(m, g.uSpan ?? 1), 1)
        const perU = Math.round(PANEL_MM.face * scale * 0.85)
        return (
          <div
            key={no}
            className="flex items-center"
            style={{
              columnGap: Math.round(PANEL_MM.groupGap * scale),
              minHeight: multi || spanU > 1 ? perU * spanU : undefined,
            }}
          >
            {laneGroups.map((g, i) => {
              const prev = laneGroups[i - 1]
              const divider = prev && prev.family !== g.family
              return (
                <div
                  key={g.id}
                  className="flex items-center"
                  style={{ columnGap: Math.round(PANEL_MM.groupGap * scale) }}
                >
                  {divider && <div className="h-8 w-px shrink-0 bg-border" />}
                  <GroupBlock
                    group={g}
                    scale={scale}
                    observed={observed}
                    showLabel={faceplateGroupLabels}
                  />
                </div>
              )
            })}
          </div>
        )
      })}
    </div>
  )
}

// ─── scale resolution ───────────────────────────────────────────────────────

function useContainerWidth(): [React.RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement | null>(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width ?? 0
      setWidth(w)
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, width]
}

// Component kinds a saved layout may reference and their list endpoints -
// fetched lazily, only when a doc actually places that kind.
const KIND_LIST_ENDPOINT: Record<Exclude<SlotKind, "interface">, string> = {
  "console-port": "console-ports",
  "console-server-port": "console-server-ports",
  "power-port": "power-ports",
  "power-outlet": "power-outlets",
  "front-port": "front-ports",
  "rear-port": "rear-ports",
  "aux-port": "aux-ports",
}

const NON_INTERFACE_KINDS = Object.keys(
  KIND_LIST_ENDPOINT
) as (keyof typeof KIND_LIST_ENDPOINT)[]

// ─── main component ─────────────────────────────────────────────────────────

type InstalledModule = {
  id: string
  module_bay: { id: string; name: string; position: string }
  module_type_faceplate: FaceplateDoc | null
  module_interfaces?: { name: string; type?: string }[]
}

export function DeviceFaceplate({
  interfaces,
  deviceId,
  deviceTypeId,
  vcPosition,
  side = "front",
  fit,
  className,
  observed,
  onLegend,
  legendKey = "panel",
  modules,
  components,
}: {
  interfaces: Interface[]
  /** Enables resolving non-interface components a saved layout places. */
  deviceId?: string
  /** The device's installed modules, when the caller already has them - the
   * rack page loads every device's at once. No request of its own then. */
  modules?: InstalledModule[]
  /** The non-interface components the layout places, by slot kind, when the
   * caller already has them; a kind left out has none. No request per kind
   * then. */
  components?: Partial<Record<SlotKind, PortComponent[]>>
  /** Enables the device type's saved faceplate layout. */
  deviceTypeId?: string | null
  /** Stack member number - resolves `{position}` in saved slot names. */
  vcPosition?: number | null
  /** Which panel to draw - rear exists only via a saved layout. */
  side?: FaceplateSide
  /** "container" = fit panel to wrapper width (clamped); number = px/mm;
   * default = fixed 1.6 px/mm (stack bars - their container is w-fit). */
  fit?: "container" | number
  className?: string
  /** Live SNMP facts by normalized port name (see useObservedPorts). Adds a
   * status dot per port + a "live:" tooltip line - decoration only; the
   * source-of-truth styling is untouched. */
  observed?: Map<string, ObservedPort> | null
  /** Report the colours this panel actually uses (see `useLegendCollector`). */
  onLegend?: LegendReporter
  /** Identifies this panel to the collector - a stack passes one key per
   * member so the legend unions them. */
  legendKey?: string
}) {
  const physical = useMemo(
    () => interfaces.filter((i) => !i.virtual),
    [interfaces]
  )

  // Saved layout from the device type (shared cache with the detail page).
  const dt = useQuery({
    queryKey: ["device-type", deviceTypeId],
    queryFn: () => api<DeviceType>(`/api/device-types/${deviceTypeId}/`),
    enabled: !!deviceTypeId,
    staleTime: 5 * 60_000,
  })
  const savedDoc: FaceplateDoc | null = dt.data?.faceplate ?? null

  // Installed modules whose TYPE has a saved faceplate get composed into the
  // device render at their bay - slot names resolved {module} → bay position
  // (then {position} resolves with the rest of the pipeline), so the cages
  // match the interfaces the install stamped onto the device.
  const modulesQ = useQuery({
    queryKey: ["device-modules-faceplate", deviceId],
    queryFn: () => apiAll<InstalledModule>(`/api/modules/?device=${deviceId}`),
    enabled: !!deviceId && !modules,
    staleTime: 60_000,
  })
  const doc = useMemo<FaceplateDoc>(
    () =>
      composeModuleFaceplates(
        savedDoc ?? autoLayout(physical),
        modules ?? modulesQ.data?.results ?? []
      ),
    [savedDoc, physical, modules, modulesQ.data]
  )

  // Lazily fetch the non-interface component lists the doc references.
  const kindsNeeded = useMemo(
    () =>
      NON_INTERFACE_KINDS.filter((k) =>
        [...doc.front, ...doc.rear].some((g) =>
          g.slots.some((s) => s.t === "port" && (s.kind ?? "interface") === k)
        )
      ),
    [doc]
  )
  const kindQueries = useQueries({
    queries: kindsNeeded.map((k) => ({
      queryKey: ["faceplate-components", k, deviceId],
      queryFn: () =>
        api<Paginated<PortComponent>>(
          `/api/${KIND_LIST_ENDPOINT[k]}/?device=${deviceId}&page_size=500`
        ),
      enabled: !!deviceId && !components,
      staleTime: 60_000,
    })),
  })

  const resolved: ResolvedFaceplate = useMemo(() => {
    const componentsByKind: Partial<Record<SlotKind, PortComponent[]>> = {
      interface: physical,
    }
    kindsNeeded.forEach((k, i) => {
      componentsByKind[k] = components
        ? (components[k] ?? [])
        : (kindQueries[i]?.data?.results ?? [])
    })
    return resolveLayout(
      doc,
      side,
      componentsByKind,
      vcPosition ?? null,
      physical
    )
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    doc,
    side,
    physical,
    vcPosition,
    kindsNeeded,
    components,
    ...kindQueries.map((q) => q.data),
  ])

  // The cages this panel actually drew - a saved layout places a subset of the
  // device's ports, so the device's interface list is the wrong source.
  const legend = useMemo(() => {
    const drawn = resolved.groups.flatMap((g) => g.resolved)
    const obs = new Map<string, ObservedPort>()
    const ports: Parameters<typeof legendContent>[0]["ports"] = []
    for (const s of drawn) {
      if (!s.iface) continue
      ports.push({
        enabled: s.iface.enabled,
        cable: s.iface.cable,
        speed: s.iface.speed,
        type: s.iface.type_display || s.iface.type,
        mode: s.iface.mode,
      })
      const key = normalizePortName(s.iface.name)
      const live = observed?.get(key)
      if (live) obs.set(key, live)
    }
    return legendContent({ ports, observed: obs })
  }, [resolved, observed])
  useReportLegend(onLegend, legendKey, legend)

  const [wrapRef, containerWidth] = useContainerWidth()
  // "Full width" layouts render the whole blade even when sparsely populated
  // (a rear side with two PSUs shouldn't hug into a tiny box). The blade is
  // the type's actual footprint - half-width gear draws half the opening.
  const fullWidth = !!savedDoc?.full
  const bladeMm = PANEL_MM.opening * (dt.data?.rack_width === "half" ? 0.5 : 1)
  const panelSpanMm = fullWidth
    ? Math.max(resolved.spanMm, bladeMm)
    : resolved.spanMm
  const scale =
    fit === "container"
      ? containerWidth > 0 && panelSpanMm > 0
        ? Math.min(
            Math.max(containerWidth / (panelSpanMm + 8), PX_PER_MM.min),
            PX_PER_MM.max
          )
        : PX_PER_MM.default
      : (fit ?? PX_PER_MM.default)
  // Bar height follows the type's rack height - a 2U device draws a 2U blade.
  const uHeight = Math.max(1, dt.data?.u_height ?? 1)
  const faceMm = PANEL_MM.uPitch * (uHeight - 1) + PANEL_MM.face

  if (resolved.groups.length === 0) return null

  const panel = (
    <div
      className={cn(
        "flex w-fit max-w-full items-center overflow-x-auto rounded-md border border-border bg-muted/30 px-2",
        className
      )}
      style={{
        columnGap: Math.round(PANEL_MM.groupGap * scale),
        minHeight: Math.round(faceMm * scale * 0.9),
        minWidth: fullWidth
          ? Math.min(
              Math.round(bladeMm * scale),
              containerWidth || Number.MAX_SAFE_INTEGER
            )
          : undefined,
        paddingTop: 4,
        paddingBottom: 4,
      }}
    >
      <FaceplateLanes resolved={resolved} scale={scale} observed={observed} />
    </div>
  )

  if (fit === "container")
    return (
      <div ref={wrapRef} className="w-full">
        {panel}
      </div>
    )
  return panel
}

/** Template-driven, non-interactive faceplate - draws a device TYPE as
 * hardware without touching per-device state. Used by rack elevations'
 * "Render" mode: templates + the saved layout are cached per TYPE, so a rack
 * of twenty identical switches costs one fetch, not twenty. */
export function TypeFaceplate({
  deviceTypeId,
  side = "front",
  pxPerMm,
  vcPosition = null,
  compact = false,
  className,
}: {
  deviceTypeId: string
  side?: FaceplateSide
  /** Max scale (px per mm) - the panel shrinks below this to fit its
   * container so every port stays visible. */
  pxPerMm: number
  vcPosition?: number | null
  /** Strip group captions (rack-elevation scale). */
  compact?: boolean
  className?: string
}) {
  const dt = useQuery({
    queryKey: ["device-type", deviceTypeId],
    queryFn: () => api<DeviceType>(`/api/device-types/${deviceTypeId}/`),
    staleTime: 5 * 60_000,
  })
  const savedDoc = dt.data?.faceplate ?? null

  // Interface templates always (auto layout needs them); other kinds only
  // when the saved doc places them. Query keys match the builder's.
  const ifaceTpls = useQuery({
    queryKey: ["dt-interface-templates", deviceTypeId],
    queryFn: () =>
      apiAll<PortComponent>(
        `/api/interface-templates/?device_type=${deviceTypeId}`
      ),
    staleTime: 5 * 60_000,
  })
  const kindsNeeded = useMemo(
    () =>
      savedDoc
        ? NON_INTERFACE_KINDS.filter((k) =>
            [...savedDoc.front, ...savedDoc.rear].some((g) =>
              g.slots.some(
                (s) => s.t === "port" && (s.kind ?? "interface") === k
              )
            )
          )
        : [],
    [savedDoc]
  )
  const kindQueries = useQueries({
    queries: kindsNeeded.map((k) => ({
      queryKey: [`dt-${k}-templates`, deviceTypeId],
      queryFn: () =>
        apiAll<PortComponent>(
          `/api/${KIND_LIST_ENDPOINT[k].replace(/s$/, "")}-templates/?device_type=${deviceTypeId}`
        ),
      staleTime: 5 * 60_000,
    })),
  })

  const resolved = useMemo(() => {
    // Render {position} in template names so slots (also rendered) match.
    const render = (list: PortComponent[] = []) =>
      list.map((t) => ({ ...t, name: renderTemplateName(t.name, vcPosition) }))
    const componentsByKind: Partial<Record<SlotKind, PortComponent[]>> = {
      interface: render(ifaceTpls.data?.results),
    }
    kindsNeeded.forEach((k, i) => {
      componentsByKind[k] = render(kindQueries[i]?.data?.results)
    })
    const doc = savedDoc ?? autoLayout(componentsByKind.interface ?? [])
    const out = resolveLayout(doc, side, componentsByKind, vcPosition)
    if (compact) {
      // Rack scale: group captions just clutter - drop them (ports remain).
      return {
        ...out,
        groups: out.groups.map((g) => ({ ...g, label: undefined })),
      }
    }
    return out
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    savedDoc,
    side,
    vcPosition,
    compact,
    ifaceTpls.data,
    kindsNeeded,
    ...kindQueries.map((q) => q.data),
  ])

  // Fit-to-container: measure the wrapper and scale the panel to fill it, so
  // every port renders regardless of the block's width. pxPerMm caps the max.
  const [wrapRef, width] = useContainerWidth()
  const scale =
    width > 0 && resolved.spanMm > 0
      ? Math.min(pxPerMm, Math.max(0.35, width / (resolved.spanMm + 4)))
      : pxPerMm

  if (resolved.groups.length === 0) return null
  return (
    <div ref={wrapRef} className={cn("w-full min-w-0", className)}>
      <FaceplateLanes resolved={resolved} scale={scale} />
    </div>
  )
}

export type FaceplateMode = "image" | "rendered"

/**
 * One faceplate, either way. `mode="image"` draws the device type's PHOTO with
 * ports marked on it when the type actually has a photo + markers; otherwise -
 * and for `mode="rendered"` - it draws the schematic faceplate. So a caller
 * can offer an Image/Rendered toggle and default to the photo without having
 * to branch, and a type with no photo silently falls back to the schematic.
 */
export function FaceplateView({
  mode = "image",
  deviceTypeId,
  deviceId,
  interfaces,
  vcPosition,
  side = "front",
  observed,
  onLegend,
  legendKey = "panel",
  className,
  fit,
  fill,
  photoMaxHeight,
  portLabels,
  device,
  facePorts,
  modules,
  components,
  menus = true,
}: {
  mode?: FaceplateMode
  deviceTypeId?: string | null
  deviceId?: string
  interfaces: Interface[]
  vcPosition?: number | null
  side?: FaceplateSide
  observed?: Map<string, ObservedPort> | null
  onLegend?: LegendReporter
  legendKey?: string
  className?: string
  fit?: "container" | number
  /** The photo, markers and all, stretched over the wrapper's box (see
   * `ImagePortsFaceplate`). */
  fill?: boolean
  /** A CSS length a photo faceplate stays under (see `ImagePortsFaceplate`). */
  photoMaxHeight?: string
  /** The device's own say over port labels: inherit / on / off. */
  portLabels?: DevicePortLabels | null
  /** Data the caller already holds, so the panel makes no request of its
   * own for it - see `ImagePortsFaceplate` and `DeviceFaceplate`. */
  device?: PhotoDevice
  facePorts?: FacePorts
  modules?: InstalledModule[]
  components?: Partial<Record<SlotKind, PortComponent[]>>
  /** Right-click menus on ports and bays (with a `deviceId`). Off where
   * the face is itself a picker or lives in a transient popover. */
  menus?: boolean
}) {
  const hasImage = useHasImagePorts(deviceTypeId)
  const { faceplatePortLabels, faceplatePortLabelColor } = useMe()
  const labelStyle = useMemo(
    () => ({
      source: effectivePortLabelSource(faceplatePortLabels, portLabels),
      color: faceplatePortLabelColor,
    }),
    [faceplatePortLabels, faceplatePortLabelColor, portLabels]
  )
  // Right-click a port or a bay: the device menus, as on the 3D model.
  const { open: openMenu, menus: menuHost } = useDeviceMenus()
  const faceMenu = useMemo<FaceMenu | null>(
    () =>
      deviceId && menus
        ? (e, target, deviceName) => {
            e.preventDefault()
            e.stopPropagation()
            void openMenu({ deviceId, deviceName }, target, {
              x: e.clientX,
              y: e.clientY,
            })
          }
        : null,
    [deviceId, menus, openMenu]
  )
  const panel =
    mode === "image" && hasImage && deviceTypeId ? (
      <ImagePortsFaceplate
        deviceTypeId={deviceTypeId}
        deviceId={deviceId}
        interfaces={interfaces}
        vcPosition={vcPosition}
        side={side}
        observed={observed}
        onLegend={onLegend}
        legendKey={legendKey}
        className={className}
        fill={fill}
        maxHeight={photoMaxHeight}
        device={device}
        facePorts={facePorts}
      />
    ) : (
      <DeviceFaceplate
        interfaces={interfaces}
        deviceId={deviceId}
        deviceTypeId={deviceTypeId}
        vcPosition={vcPosition}
        side={side}
        fit={fit}
        observed={observed}
        onLegend={onLegend}
        legendKey={legendKey}
        className={className}
        modules={modules}
        components={components}
      />
    )
  return (
    <PortLabelContext.Provider value={labelStyle}>
      <FaceMenuContext.Provider value={faceMenu}>
        {panel}
      </FaceMenuContext.Provider>
      {menuHost}
    </PortLabelContext.Provider>
  )
}

// ─── image-anchored ports (photo faceplate) ─────────────────────────────────

/** True when a device type has a photo + at least one placed port marker on
 * either side - i.e. the image faceplate should render instead of the
 * schematic one. Shares the ["device-type", id] cache. */
export function useHasImagePorts(deviceTypeId?: string | null): boolean {
  const dt = useQuery({
    queryKey: ["device-type", deviceTypeId],
    queryFn: () => api<DeviceType>(`/api/device-types/${deviceTypeId}/`),
    enabled: !!deviceTypeId,
    staleTime: 5 * 60_000,
  })
  const ip = dt.data?.image_ports
  const hasImg = !!(dt.data?.front_image || dt.data?.rear_image)
  return hasImg && !!ip && (ip.front.length > 0 || ip.rear.length > 0)
}

/** What the photo faceplate reads off the device's own record: its name and
 * its photo-port layout override (null inherits the type's). */
export type PhotoDevice = Pick<Device, "name" | "image_ports">

/** A hardware marker's part as the face-ports payload resolves it - its name
 * and lifecycle status, the rest blank. */
function facePortPart(fp: FacePort): InventoryItemRow {
  return {
    id: fp.id ?? "",
    device: { id: "", name: "" },
    parent: null,
    name: fp.name,
    manufacturer: null,
    part_id: "",
    serial_number: "",
    asset_tag: "",
    description: "",
    kind: "other",
    media: "",
    capacity_bytes: null,
    speed: "",
    slot: "",
    cores: null,
    status: fp.status,
    interface: null,
    standard: "",
    wavelength_nm: null,
    reach_m: null,
    connector: "",
    accessory_type: null,
    tags: [],
  }
}

/**
 * A device's front/rear PHOTO with its interface ports marked directly on the
 * image - the "photo faceplate". Markers come from the device type's
 * `image_ports` (normalized 0..1, center-anchored); each is matched to the
 * device's real interface by name (`{position}`-rendered), so it carries the
 * same state color, live SNMP dot, hover card and link as the schematic
 * faceplate. Coexists with it - the caller picks which to show.
 */
/** The photo box's width: the saved display scale, held under `maxHeight`
 * by the photo's aspect. */
export function photoBoxStyle({
  fill,
  photoScale,
  photoW,
  photoH,
  maxHeight,
}: {
  fill: boolean
  photoScale: number | null
  photoW: number | null
  photoH: number | null
  maxHeight?: string
}): React.CSSProperties | undefined {
  if (fill || !photoW) return undefined
  const scaled = photoScale != null ? Math.round(photoW * photoScale) : null
  if (!maxHeight || !photoH)
    return scaled != null ? { width: scaled } : undefined
  const aspect = +(photoW / photoH).toFixed(4)
  return {
    width: `min(${scaled ?? photoW}px, calc(${maxHeight} * ${aspect}))`,
  }
}

export function ImagePortsFaceplate({
  deviceTypeId,
  deviceId,
  interfaces,
  vcPosition,
  side,
  observed,
  onLegend,
  legendKey = "panel",
  className,
  fill = false,
  maxHeight,
  device,
  facePorts: givenFace,
}: {
  deviceTypeId: string
  /** Resolves hardware (inventory-item) markers to the device's real parts -
   * status-coloured disk bays etc. Optional; without it they render ghosts. */
  deviceId?: string
  /** The device's record, when the caller already has it - no request for
   * its name and photo-port override then. */
  device?: PhotoDevice
  /** The device's face-ports payload, when the caller already has it - the
   * rack page loads every device's at once. No request of its own then, and
   * a hardware marker reads its part's name and status from it, without
   * loading the device's parts (so parts are not edited from here). */
  facePorts?: FacePorts
  interfaces: Interface[]
  vcPosition?: number | null
  side: FaceplateSide
  observed?: Map<string, ObservedPort> | null
  /** Report the colours this panel actually uses, so a legend can key just
   * those - a shelf of disk bays shouldn't explain 400G. */
  onLegend?: LegendReporter
  /** Identifies this panel to the collector; default fits one panel per page. */
  legendKey?: string
  className?: string
  /** Stretch the photo, markers and all, over the wrapper's box, with no
   * frame of its own - a device's body on a cabinet's plate, which sizes it. */
  fill?: boolean
  /** A CSS length the photo stays under (a popover, a viewer): its width
   * narrows to keep the aspect, so the markers stay on their ports. */
  maxHeight?: string
}) {
  const { faceplateMarkedLit } = useMe()
  const labelStyle = usePortLabelStyle()
  const { canDo } = useMe()
  const onTrace = React.use(PortTraceContext)
  const faceMenu = React.use(FaceMenuContext)
  // Editing a bay writes to the device's parts, so it needs the same permission
  // the Hardware tab does - and a device to write them to. Module bays install
  // through the same gate (matching the Modules pane).
  const canEditParts = !!deviceId && canDo("device", "change")
  // A part is edited from its row of the device's parts list, which a
  // handed-in face-ports payload never loads.
  const canEditInventory = canEditParts && !givenFace
  // Cabling a free power/console/aux/panel port from its marker.
  const canConnect = !!deviceId && canDo("cable", "add")
  // A part's status, set from its card or a right-click on its marker -
  // wherever photo ports show, the rack's elevation included.
  const canSetStatus = useCanSetPartStatus() && !!deviceId
  const [statusMenu, setStatusMenu] = useState<{
    x: number
    y: number
    part: PartRef
  } | null>(null)
  const [partDialog, setPartDialog] = useState<{
    item: InventoryItemRow | null
    /** The marker's rendered name - the bay being filled, when creating. */
    name: string
  } | null>(null)
  // An empty module-bay marker was clicked - install into it.
  const [installBay, setInstallBay] = useState<{
    id: string
    name: string
  } | null>(null)
  // A free non-interface port marker was clicked - connect a cable from it.
  const [connect, setConnect] = useState<{
    id: string
    kind: TerminationKind
    name: string
  } | null>(null)
  const dt = useQuery({
    queryKey: ["device-type", deviceTypeId],
    queryFn: () => api<DeviceType>(`/api/device-types/${deviceTypeId}/`),
    enabled: !!deviceTypeId,
    staleTime: 5 * 60_000,
  })
  const ifaceByName = useMemo(
    () => new Map(interfaces.map((i) => [normalizePortName(i.name), i])),
    [interfaces]
  )
  const image = side === "front" ? dt.data?.front_image : dt.data?.rear_image
  // Memoized: the legend derives from these, and a fresh `[]` every render
  // would make it recompute (and re-report) forever.
  // A device-level override (special devices) replaces the type's layout
  // wholesale; the device payload carries it since api.0149.
  const devDoc = useQuery({
    queryKey: ["device", deviceId],
    queryFn: () => api<Device>(`/api/devices/${deviceId}/`),
    enabled: !!deviceId && !device,
    staleTime: 30_000,
  })
  // For the connect dialog's title. A patch panel has no interfaces to name
  // it, so the device's own record comes first.
  const deviceName =
    device?.name ?? devDoc.data?.name ?? interfaces.at(0)?.device.name ?? ""
  const photoDoc = useMemo(() => {
    const override = device ? device.image_ports : devDoc.data?.image_ports
    return override != null ? override : dt.data?.image_ports
  }, [device, devDoc.data, dt.data])
  const markers = useMemo(() => photoDoc?.[side] ?? [], [photoDoc, side])
  // Display size: the upload size (natural pixels, capped to the pane) unless
  // the editor saved an override for this side - a fraction of the natural
  // width, or null for "fit the pane". A raw `w-full` used to blow a portrait
  // photo up to the column's width. The side's view may hold only a
  // calibration (#277), which is no size.
  const photoScale = displayScale(photoDoc?.view?.[side])
  const [photoW, setPhotoW] = useState<number | null>(null)
  const [photoH, setPhotoH] = useState<number | null>(null)
  const wantsInventory =
    !!deviceId && !givenFace && markers.some((m) => m.kind === "inventory-item")
  // Console / power / aux / panel-port markers resolve through the same
  // /face-ports/ payload the 3D room uses. Without this they fell through to
  // the "not on this device" ghost even when the component was right there -
  // this component knew only two of the nine kinds, while 3D knew them all.
  const wantsFacePorts =
    !!deviceId &&
    !givenFace &&
    markers.some(
      (m) => m.kind && m.kind !== "interface" && m.kind !== "inventory-item"
    )
  const facePorts = useQuery({
    queryKey: ["device-face-ports", deviceId],
    queryFn: () => api<FacePorts>(`/api/devices/${deviceId}/face-ports/`),
    enabled: wantsFacePorts,
    staleTime: 30_000,
  })
  const portByMarker = useMemo(
    () => facePortsOnSide(givenFace ?? facePorts.data, side),
    [givenFace, facePorts.data, side]
  )
  const inventory = useQuery({
    queryKey: ["device-inventory", deviceId],
    queryFn: () =>
      api<Paginated<InventoryItemRow>>(
        `/api/inventory-items/?device=${deviceId}&page_size=500`
      ),
    enabled: wantsInventory,
  })
  // Last raw sensor readings, so a bay's popover can show what the agent
  // actually returned ("Normal", "4") rather than only the derived status.
  const sensorReadings = useQuery({
    queryKey: ["device-snmp", deviceId],
    queryFn: () =>
      api<{ sensors: { name: string; raw: string }[] }>(
        `/api/monitoring/devices/${deviceId}/snmp/`
      ),
    enabled: wantsInventory,
    staleTime: 60_000,
  })
  const sensorByName = useMemo(
    () =>
      new Map(
        (sensorReadings.data?.sensors ?? []).map((s) => [
          normalizePortName(s.name),
          s.raw,
        ])
      ),
    [sensorReadings.data]
  )
  // Observed-vs-set disagreements on this device's parts. Same query the
  // Monitoring tab and Hardware table use, so it costs nothing extra.
  const partDriftQuery = useQuery({
    queryKey: ["device-snmp-drift", deviceId],
    queryFn: () =>
      api<{ drift: SnmpDriftItem[] }>(
        `/api/monitoring/devices/${deviceId}/snmp/drift/`
      ),
    enabled: wantsInventory,
  })
  const partDrift = useMemo(() => {
    const map = new Map<string, string>()
    for (const d of partDriftQuery.data?.drift ?? [])
      if (d.kind === "part_status") map.set(d.part_id, d.observed)
    return map
  }, [partDriftQuery.data])
  const itemByName = useMemo(
    () =>
      new Map(
        (inventory.data?.results ?? []).map((i) => [
          normalizePortName(i.name),
          i,
        ])
      ),
    [inventory.data]
  )
  // A hardware marker's part: with a handed-in face-ports payload, the one
  // the server resolved the marker to; else the parts list row by name.
  const partFor = useMemo(
    () =>
      (marker: string, name: string): InventoryItemRow | undefined => {
        if (!givenFace) return itemByName.get(normalizePortName(name))
        const fp = portByMarker.get(marker)
        return fp?.id ? facePortPart(fp) : undefined
      },
    [givenFace, itemByName, portByMarker]
  )

  // What this panel puts on screen, walked exactly like the markers below:
  // only a marker that RESOLVED to something on this device is coloured, so
  // only it earns a legend entry. Unmatched markers draw as dashed ghosts and
  // carry no colour, hence no key.
  const legend = useMemo(() => {
    if (!image) return EMPTY_LEGEND
    const ports: Parameters<typeof legendContent>[0]["ports"] = []
    const parts: { status?: { id: string } | null }[] = []
    const bays: { occupied: boolean }[] = []
    const obs = new Map<string, ObservedPort>()
    for (const m of markers) {
      const kind = m.kind || "interface"
      const key = normalizePortName(
        renderTemplateName(m.name, vcPosition ?? null)
      )
      if (kind === "inventory-item") {
        const item = partFor(m.name, key)
        if (item) parts.push(item)
        continue
      }
      if (kind === "module-bay") {
        // A bay that resolved is keyed by what's in it; one that didn't is a
        // ghost with no colour, so it earns no entry.
        const fp = portByMarker.get(m.name)
        if (fp?.id) bays.push({ occupied: !!fp.module })
        continue
      }
      if (kind !== "interface") {
        // Non-interface ports (power inlets, console, aux) wear the neutral
        // cabled/free tints. A free one is the "idle" swatch the key already
        // explains; a cabled one has NO speed tier to claim, so it stays out of
        // the ramp rather than dragging FE into the key.
        const fp = portByMarker.get(m.name)
        if (fp?.id && !fp.connected)
          ports.push({ enabled: true, cable: null, speed: "" })
        continue
      }
      const iface = ifaceByName.get(key)
      if (!iface) continue
      ports.push({
        enabled: iface.enabled,
        cable: iface.cable,
        speed: iface.speed,
        type: iface.type_display || iface.type,
        mode: iface.mode,
      })
      const live = observed?.get(key)
      if (live) obs.set(key, live)
    }
    return legendContent({ ports, observed: obs, parts, bays })
  }, [image, markers, vcPosition, ifaceByName, partFor, portByMarker, observed])
  useReportLegend(onLegend, legendKey, legend)

  if (!image) return null

  return (
    <div
      className={cn(
        fill ? "h-full w-full" : "flex w-full justify-center",
        className
      )}
    >
      <div
        className={cn(
          "relative overflow-hidden",
          fill
            ? "h-full w-full"
            : "inline-block max-w-full rounded-md border border-border bg-muted/30"
        )}
        style={photoBoxStyle({
          fill,
          photoScale,
          photoW,
          photoH,
          maxHeight,
        })}
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={image}
          alt={`${side} panel`}
          // A cached photo is complete before React attaches onLoad (a fresh
          // page load hydrates after the image), so read its size from the
          // element too - the port labels need the photo's aspect.
          ref={(el) => {
            if (el?.complete && el.naturalWidth) {
              setPhotoW((w) => (w === el.naturalWidth ? w : el.naturalWidth))
              setPhotoH((h) => (h === el.naturalHeight ? h : el.naturalHeight))
            }
          }}
          onLoad={(e) => {
            setPhotoW(e.currentTarget.naturalWidth)
            setPhotoH(e.currentTarget.naturalHeight)
          }}
          className={cn(
            "block select-none",
            fill
              ? "h-full w-full"
              : photoScale != null || (maxHeight && photoW && photoH)
                ? "h-auto w-full"
                : "h-auto max-h-[60vh] w-auto max-w-full"
          )}
          draggable={false}
        />
        {markers.map((m, idx) => {
          // Interface markers resolve to a real interface (state + link);
          // other kinds render as a static marker with a name tooltip.
          const kind = m.kind || "interface"
          const name = renderTemplateName(m.name, vcPosition ?? null)
          const iface =
            kind === "interface"
              ? (ifaceByName.get(normalizePortName(name)) ?? null)
              : null
          const obs = observed?.get(normalizePortName(name))
          const style = {
            left: `${(m.x - m.w / 2) * 100}%`,
            top: `${(m.y - m.h / 2) * 100}%`,
            width: `${m.w * 100}%`,
            height: `${m.h * 100}%`,
          }
          // Hardware markers (disk bays…) - coloured by the PART's lifecycle
          // status (failed = red), not the port speed ramp.
          if (kind === "inventory-item") {
            const item = partFor(m.name, name)
            const hex = item?.status?.color || "#64748b"
            const part: PartRef | null =
              item && deviceId
                ? {
                    id: item.id,
                    name: item.name,
                    deviceId,
                    status: item.status,
                  }
                : null
            // Right-click: the part's statuses at the pointer.
            const onContextMenu =
              part && canSetStatus
                ? (e: React.MouseEvent) => {
                    e.preventDefault()
                    setStatusMenu({ x: e.clientX, y: e.clientY, part })
                  }
                : undefined
            // An empty bay: the marker is drawn but no part fills it. With write
            // access it's the install affordance - click to fit hardware here,
            // named after the bay so a sensor keyed on that name picks it up.
            if (!item)
              return canEditInventory ? (
                <button
                  key={`${m.name}-${idx}`}
                  type="button"
                  style={style}
                  title={`${name} - empty, click to install hardware`}
                  onClick={() => setPartDialog({ item: null, name })}
                  className="absolute cursor-pointer rounded-[2px] border border-dashed border-border/70 bg-background/20 hover:border-primary hover:bg-primary/10"
                />
              ) : (
                <span
                  key={`${m.name}-${idx}`}
                  style={style}
                  title={`${name} (no matching part)`}
                  className="absolute rounded-[2px] border border-dashed border-border/70 bg-background/20"
                />
              )
            return (
              <HoverCard
                key={`${m.name}-${idx}`}
                openDelay={100}
                closeDelay={80}
              >
                <HoverCardTrigger asChild>
                  {canEditInventory ? (
                    <button
                      type="button"
                      style={{
                        ...style,
                        borderColor: hex,
                        backgroundColor: `${hex}40`,
                      }}
                      title={
                        partDrift.get(item.id)
                          ? `${item.name} - SNMP says ${partDrift.get(item.id)}, click to review`
                          : `${item.name} - click to edit`
                      }
                      onClick={() => setPartDialog({ item, name })}
                      onContextMenu={onContextMenu}
                      data-port-kind="inventory-item"
                      data-port-name={item.name}
                      className={cn(
                        "absolute cursor-pointer rounded-[2px] border-2 transition-opacity hover:opacity-100 hover:ring-2 hover:ring-primary/40",
                        // Observed health disagrees with the set status: ring it
                        // rather than recolouring, so the bay keeps showing the
                        // SoT and the drift reads as a separate signal.
                        partDrift.get(item.id) &&
                          "ring-2 ring-amber-500 ring-offset-1 ring-offset-background"
                      )}
                    />
                  ) : (
                    <span
                      style={{
                        ...style,
                        borderColor: hex,
                        backgroundColor: `${hex}40`,
                      }}
                      onContextMenu={onContextMenu}
                      data-port-kind="inventory-item"
                      data-port-name={item.name}
                      className="absolute rounded-[2px] border-2 transition-opacity hover:opacity-100"
                    />
                  )}
                </HoverCardTrigger>
                <HoverCardContent
                  side="top"
                  className="grid gap-0.5 font-mono text-[11px] whitespace-nowrap"
                >
                  <div className="font-semibold">{item.name}</div>
                  <div className="text-muted-foreground">
                    {[
                      item.kind !== "other" ? item.kind : "",
                      item.media,
                      item.kind === "ram"
                        ? formatMemory(item.capacity_bytes)
                        : formatBytes(item.capacity_bytes),
                      item.speed,
                    ]
                      .filter(Boolean)
                      .join(" · ") || "hardware"}
                  </div>
                  {/* Its status: the catalog's pills to pick from where the
                      user may set it, else its own pill. */}
                  {part && canSetStatus ? (
                    <PartStatusPicker part={part} className="py-0.5" />
                  ) : (
                    item.status && (
                      <div>
                        <StatusBadge status={item.status} />
                      </div>
                    )
                  )}
                  {item.manufacturer?.name && (
                    <div className="text-muted-foreground">
                      {item.manufacturer.name}
                      {item.part_id ? ` · ${item.part_id}` : ""}
                    </div>
                  )}
                  {item.serial_number && (
                    <div className="text-muted-foreground">
                      SN {item.serial_number}
                    </div>
                  )}
                  {item.asset_tag && (
                    <div className="text-muted-foreground">
                      Asset {item.asset_tag}
                    </div>
                  )}
                  {item.parent?.name && (
                    <div className="text-muted-foreground">
                      in {item.parent.name}
                    </div>
                  )}
                  {/* The last thing the sensors read for this part, so a red bay
                    says what the agent actually returned, not just "failed". */}
                  {sensorByName.get(normalizePortName(name)) && (
                    <div className="text-muted-foreground">
                      SNMP {sensorByName.get(normalizePortName(name))}
                    </div>
                  )}
                  {/* Set status vs observed health, side by side - the difference
                    is the point, and accepting it stays in the drift inbox. */}
                  {partDrift.get(item.id) && (
                    <div className="font-sans text-[10px] text-amber-600 dark:text-amber-400">
                      drift · SNMP says {partDrift.get(item.id)}
                    </div>
                  )}
                  {canEditInventory && (
                    <div className="pt-0.5 font-sans text-[10px] text-muted-foreground">
                      Click to edit
                    </div>
                  )}
                </HoverCardContent>
              </HoverCard>
            )
          }
          // Module bays (line-card slots) read OCCUPANCY: an installed bay is
          // filled, a free one is the same faint outline an idle port wears.
          // Without a device (a type preview) every bay is definitionally
          // unoccupied - that's an empty slot, not a broken marker.
          if (kind === "module-bay") {
            const fp = portByMarker.get(m.name)
            if (deviceId && !fp?.id)
              return (
                <span
                  key={`${m.name}-${idx}`}
                  style={style}
                  title={`${name} (not on this device)`}
                  className="absolute rounded-[2px] border border-dashed border-border/70 bg-background/20"
                />
              )
            const mod = fp?.module ?? null
            const hex = bayHex(!!mod)
            // An EMPTY bay on a real device is the install affordance - click to
            // seat a module, exactly like an empty disk bay installs hardware.
            // (Removal stays on the Modules pane; occupied bays just report.)
            const installable = !mod && !!fp?.id && canEditParts
            const bayStyle = mod
              ? { ...style, ...portOverlayStyle(hex) }
              : { ...style, borderColor: `${hex}59` }
            // Right-click: the bay's module menu (install, replace, remove).
            const onBayMenu = faceMenuHandler(
              faceMenu,
              fp?.id ? { bay: fp.name } : null,
              deviceName
            )
            return (
              <HoverCard
                key={`${m.name}-${idx}`}
                openDelay={100}
                closeDelay={80}
              >
                <HoverCardTrigger asChild>
                  {installable ? (
                    <button
                      type="button"
                      style={bayStyle}
                      title={`${name} - empty, click to install a module`}
                      onClick={() =>
                        fp.id && setInstallBay({ id: fp.id, name: fp.name })
                      }
                      onContextMenu={onBayMenu}
                      data-bay-name={fp.name}
                      className="absolute cursor-pointer rounded-[2px] border-2 hover:ring-2 hover:ring-primary/40"
                    />
                  ) : (
                    <span
                      style={bayStyle}
                      onContextMenu={onBayMenu}
                      data-bay-name={fp?.name}
                      className="absolute rounded-[2px] border-2"
                    />
                  )}
                </HoverCardTrigger>
                <HoverCardContent
                  side="top"
                  className="grid gap-0.5 font-mono text-[11px] whitespace-nowrap"
                >
                  <div className="font-semibold">{name}</div>
                  <div className="text-muted-foreground">module bay</div>
                  {mod ? (
                    <>
                      <div>{mod.module_type.name}</div>
                      {mod.serial_number && (
                        <div className="text-muted-foreground">
                          SN {mod.serial_number}
                        </div>
                      )}
                    </>
                  ) : (
                    <div>Empty</div>
                  )}
                  {installable && (
                    <div className="pt-0.5 font-sans text-[10px] text-muted-foreground">
                      Click to install a module
                    </div>
                  )}
                </HoverCardContent>
              </HoverCard>
            )
          }
          // A non-interface port kind (power inlet, console, aux, panel port):
          // resolved through /face-ports/, drawn as a real cage - cabled ports
          // tinted, free ones outlined - with drift ringed like everywhere else.
          if (kind !== "interface") {
            const fp = portByMarker.get(m.name)
            const termKind = markerTerminationKind(kind)
            // A port of another kind than the marker draws is not this
            // marker's port, whatever its name.
            if (!fp?.id || (termKind && fp.kind && fp.kind !== termKind))
              return (
                <span
                  key={`${m.name}-${idx}`}
                  style={style}
                  title={`${name} (not on this device)`}
                  className="absolute rounded-[2px] border border-dashed border-border/70 bg-background/20"
                />
              )
            const hex = fp.connected ? PORT_NEUTRAL.cabled : PORT_NEUTRAL.free
            // A FREE port is the connect affordance - click opens the cable
            // maker in place with this end already on side A. Cabled markers
            // keep the plain hovercard; unknown marker kinds stay inert.
            const connectable = !fp.connected && !!termKind && canConnect
            // A cabled one opens its run's trace, where the page traces.
            const traceCable = onTrace && fp.cable_id
            const portStyle = fp.connected
              ? { ...style, ...portOverlayStyle(hex) }
              : {
                  ...style,
                  borderColor: `${hex}59`,
                  ["--port-color" as never]: hex,
                }
            const portClass = cn(
              "absolute rounded-[2px] border-2",
              fp.drift &&
                "ring-2 ring-amber-500 ring-offset-1 ring-offset-background"
            )
            // Right-click: the port menu, whichever click it answers.
            const onPortMenu = faceMenuHandler(
              faceMenu,
              { port: fp },
              deviceName
            )
            // The marker's box in photo pixels - the aspect PortLabelText
            // fits the text to. Unknown until the photo has loaded.
            const labelStr = portLabelText(
              labelStyle.source,
              facePortLabelFacts(fp)
            )
            const labelText =
              labelStr && photoW && photoH ? (
                <PortLabelText
                  text={labelStr}
                  w={m.w * photoW}
                  h={m.h * photoH}
                  color={fp.label_color || labelStyle.color}
                />
              ) : null
            return (
              <HoverCard
                key={`${m.name}-${idx}`}
                openDelay={100}
                closeDelay={80}
              >
                <HoverCardTrigger asChild>
                  {connectable ? (
                    <button
                      type="button"
                      style={portStyle}
                      data-cable-state={fp.cable_state}
                      data-port-name={fp.name}
                      data-port-kind={termKind ?? ""}
                      onContextMenu={onPortMenu}
                      data-port-id={fp.id ?? ""}
                      title={`${fp.name} - free, click to connect a cable`}
                      onClick={() =>
                        fp.id &&
                        setConnect({ id: fp.id, kind: termKind, name: fp.name })
                      }
                      className={cn(
                        portClass,
                        "cursor-pointer hover:ring-2 hover:ring-primary/40"
                      )}
                    >
                      {labelText}
                    </button>
                  ) : traceCable ? (
                    <button
                      type="button"
                      style={portStyle}
                      data-cable-state={fp.cable_state}
                      data-port-name={fp.name}
                      data-port-kind={termKind ?? ""}
                      onContextMenu={onPortMenu}
                      data-port-id={fp.id}
                      aria-label={`Trace ${fp.name}`}
                      onClick={() =>
                        onTrace({
                          kind: "cable",
                          id: traceCable,
                          name: fp.name,
                          device: deviceName,
                        })
                      }
                      className={cn(
                        portClass,
                        "cursor-pointer hover:ring-2 hover:ring-primary/40"
                      )}
                    >
                      {labelText}
                    </button>
                  ) : (
                    <span
                      style={portStyle}
                      data-cable-state={fp.cable_state}
                      data-port-name={fp.name}
                      data-port-kind={termKind ?? ""}
                      onContextMenu={onPortMenu}
                      data-port-id={fp.id ?? ""}
                      className={portClass}
                    >
                      {labelText}
                    </span>
                  )}
                </HoverCardTrigger>
                <HoverCardContent
                  side="top"
                  className="grid gap-0.5 font-mono text-[11px] whitespace-nowrap"
                >
                  <div className="font-semibold">
                    {fp.name}
                    {fp.label && (
                      <span className="pl-1.5 font-normal text-muted-foreground">
                        {fp.label}
                      </span>
                    )}
                  </div>
                  <div className="text-muted-foreground">
                    {[kind.replace(/-/g, " "), fp.type]
                      .filter(Boolean)
                      .join(" · ")}
                  </div>
                  <div>{fp.connected ? "cabled" : "free"}</div>
                  <MarkerFarEnd peer={fp.peer} />
                  {fp.drift && (
                    <div className="font-sans text-[10px] text-amber-600 dark:text-amber-400">
                      drift · {fp.drift}
                    </div>
                  )}
                  {connectable && (
                    <div className="pt-0.5 font-sans text-[10px] text-muted-foreground">
                      Click to connect a cable
                    </div>
                  )}
                </HoverCardContent>
              </HoverCard>
            )
          }
          if (!iface) {
            return (
              <span
                key={`${m.name}-${idx}`}
                style={style}
                title={`${name} (not on this device)`}
                className="absolute rounded-[2px] border border-dashed border-border/70 bg-background/20"
              />
            )
          }
          const state = portState(iface)
          const tint = { ...iface, type: iface.type_display || iface.type }
          const markedLit = faceplateMarkedLit && cableState(iface) === "marked"
          const tiered = (state !== "free" && state !== "disabled") || markedLit
          const tintAsCabled = markedLit ? { ...tint, cable: true } : tint
          const capability = portCapabilityHex(tint)
          return (
            <HoverCard key={iface.id} openDelay={100} closeDelay={80}>
              <HoverCardTrigger asChild>
                <Link
                  to="/interfaces/$id"
                  params={{ id: iface.id }}
                  onClick={
                    onTrace && iface.cable
                      ? traceInstead(() =>
                          onTrace({
                            kind: "interface",
                            id: iface.id,
                            name: iface.name,
                            device: deviceName,
                          })
                        )
                      : undefined
                  }
                  data-cable-state={cableState(iface)}
                  data-port-name={iface.name}
                  data-port-kind="interface"
                  onContextMenu={faceMenuHandler(
                    faceMenu,
                    { port: interfacePort(iface) },
                    deviceName
                  )}
                  data-port-id={iface.id}
                  style={
                    // On a photo: cabled markers get an OPAQUE tier border +
                    // solid-enough fill; idle markers are a VERY faint outline
                    // only (capability-tinted when the type tells us) - no fill,
                    // so the artwork stays the star until a port lights up.
                    tiered
                      ? { ...style, ...portOverlayStyle(portHex(tintAsCabled)) }
                      : cableState(iface) === "reserved"
                        ? // Directly reserved - amber outline, still no fill.
                          {
                            ...style,
                            borderColor: "#f59e0bb3",
                            backgroundColor: "transparent",
                            ["--port-color" as never]: "#f59e0b",
                          }
                        : {
                            ...style,
                            borderColor: `${capability ?? "#a1a1aa"}59`, // ~35%
                            backgroundColor: "transparent",
                            ["--port-color" as never]: capability ?? "#a1a1aa",
                          }
                  }
                  className={cn(
                    "absolute rounded-[2px] border-2 transition-opacity hover:opacity-100",
                    state === "disabled" && "border-dashed"
                  )}
                >
                  {(() => {
                    const t = portLabelText(
                      labelStyle.source,
                      ifaceLabelFacts(iface)
                    )
                    return t && photoW && photoH ? (
                      <PortLabelText
                        text={t}
                        w={m.w * photoW}
                        h={m.h * photoH}
                        color={iface.label_color || labelStyle.color}
                      />
                    ) : null
                  })()}
                  {obs && (
                    <span
                      className={cn(
                        "absolute -top-1 -right-1 h-2 w-2 rounded-full ring-1 ring-background",
                        liveDotClass(obs)
                      )}
                      aria-hidden
                    />
                  )}
                </Link>
              </HoverCardTrigger>
              <HoverCardContent
                side="top"
                className="grid gap-0.5 font-mono text-[11px] whitespace-nowrap"
              >
                <PortHoverBody
                  i={iface}
                  state={state}
                  hasVlan={
                    !!iface.vlan ||
                    iface.tagged_vlans.length > 0 ||
                    iface.mode === "tagged-all"
                  }
                  observed={obs}
                />
              </HoverCardContent>
            </HoverCard>
          )
        })}
        <PointerMenu
          menu={statusMenu}
          onClose={() => setStatusMenu(null)}
          label="Part status"
          className="w-48"
        >
          {(menu) => <PartStatusMenuItems part={menu.part} />}
        </PointerMenu>
        {/* The real part editor, not a copy of it - so changing a disk's status
          from the faceplate is the same write (and the same audit trail) as
          editing it on the Hardware tab. Shares its query key, so the bay
          recolours on save. */}
        {canEditInventory && partDialog && (
          <InventoryItemDialog
            deviceId={deviceId!}
            item={partDialog.item}
            initialName={partDialog.name}
            siblings={inventory.data?.results ?? []}
            open
            onOpenChange={(o) => {
              if (!o) setPartDialog(null)
            }}
          />
        )}
        {/* Same deal for module bays: the Modules pane's install dialog, not a
          copy - the write, the toast, and the cache invalidations are shared,
          so the bay marker flips to occupied on save. */}
        {canEditParts && deviceId && installBay && (
          <InstallModuleDialog
            deviceId={deviceId}
            bay={installBay}
            onOpenChange={(o) => {
              if (!o) setInstallBay(null)
            }}
          />
        )}
        {/* In-place cable maker for a clicked free port (shared with the 3D
          model viewer's port menu). */}
        <ConnectCableDialog
          from={connect}
          deviceName={deviceName}
          onClose={() => setConnect(null)}
        />
      </div>
    </div>
  )
}

/** The device type's saved faceplate doc (null = none / auto). Shares the
 * ["device-type", id] cache - parents use this to decide on a Front/Rear
 * toggle without a second fetch. */
export function useSavedFaceplate(
  deviceTypeId?: string | null
): FaceplateDoc | null {
  const dt = useQuery({
    queryKey: ["device-type", deviceTypeId],
    queryFn: () => api<DeviceType>(`/api/device-types/${deviceTypeId}/`),
    enabled: !!deviceTypeId,
    staleTime: 5 * 60_000,
  })
  return dt.data?.faceplate ?? null
}

/** Speed-scale key for the port colors - render once per page, under a
 * faceplate. The colorbar itself lives in `SpeedScale` (shared with the 3D
 * room HUD); this adds the faceplate-only extras (trunk mark, live dot). */
export function FaceplateLegend({
  className,
  observed,
  hardware,
  content,
  trunk = true,
}: {
  className?: string
  /** Also explain the live SNMP dot. */
  observed?: boolean
  /** Key the trunk mark (the 2D faceplate draws it; the 3D markers don't). */
  trunk?: boolean
  /** The faceplate carries hardware markers → add the status key. Ignored when
   * `content` is given, which knows this for itself. */
  hardware?: boolean
  /** What the panel(s) below actually drew, from `useLegendCollector`. Used
   * ONLY to pick the hardware statuses to list - the speed ramp is static, so
   * the same scale reads the same on every page. */
  content?: LegendContent
}) {
  const hasHardware = content ? content.partStatusIds.size > 0 : !!hardware
  return (
    <div className={cn("grid gap-1.5", className)}>
      <SpeedScale
        live={observed}
        extras={
          trunk ? (
            <span className="inline-flex items-center gap-1">
              <span className="relative h-2.5 w-3 rounded-[2px] border border-border bg-muted/40">
                <span className="absolute inset-x-0.5 top-0 h-[2px] rounded-b bg-foreground/60" />
              </span>
              trunk
            </span>
          ) : undefined
        }
      />
      {hasHardware && <HardwareStatusKey statusIds={content?.partStatusIds} />}
      {content && <ModuleBayKey bays={content.bays} />}
      {content && <AirflowKey airflow={content.airflow} />}
    </div>
  )
}
