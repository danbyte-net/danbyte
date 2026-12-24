import { useRef, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useQueries } from "@tanstack/react-query"
import {
  Building2,
  Cloud,
  MapPinOff,
  Plus,
  RotateCcw,
  SlidersHorizontal,
  Trash2,
  X,
} from "lucide-react"

import { api } from "@/lib/api"
import type {
  FrontPort,
  Interface,
  Paginated,
  RearPort,
  SiteMapCable,
  SiteMapCableBundle,
  SiteMapConnection,
  SiteMapDevice,
  SiteMapMarker,
  SiteMapProviderNetwork,
  SiteMapSite,
} from "@/lib/api"
import { BundleCables, bundleTitle } from "@/components/site-map/bundle-cables"
import { fmtKbps } from "@/lib/speed"
import { PanelRow, PanelSection } from "@/components/map-panel"
import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { ColorBadge } from "@/components/cells/color-badge"
import { RowCheckBadge } from "@/components/foldable-group"
import { Loading } from "@/components/loading"
import { BarButton, BarTip } from "@/components/map-toolbar"
import { OpenLink } from "@/components/open-link"
import { TileBadge } from "@/components/floorplan/tile-badge"
import { Field } from "@/components/forms"
import { CableForm } from "@/components/cable-form"
import { DevicePathsList } from "@/components/device-paths-list"
import {
  cfOptionKey,
  DEVICE_FIELD_OPTIONS,
  DeviceExtraRows,
  SITE_FIELD_OPTIONS,
  SiteDetailRows,
} from "@/components/site-map/detail-rows"
import { CableSummary, LinkFacts } from "@/components/site-map/link-facts"
import { useCustomFieldDefs } from "@/components/custom-field-display"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { FormCheckbox } from "@/components/forms"
import { cn } from "@/lib/utils"

// The site map's right inspector - a direct clone of the floor planner's
// TileInspector: w-72, uppercase header with coordinates, identity row with
// the type badge, fields, and the destructive action pinned to the bottom.

function num(v: number | string) {
  return Number(v).toFixed(4)
}

const INSPECTOR_W_KEY = "site-map:inspector-w"
const INSPECTOR_W_DEFAULT = 288 // = the old fixed w-72
// The hard 640 ceiling still let the inspector swallow the map on a narrow
// window (sidebar + palette are fixed width, so at 1280px the map was down to
// ~96px, and negative in layout mode - #108). Cap against the viewport so at
// least 400px of map always survives; the floor wins if the two conflict.
const clampW = (w: number) => {
  const ceiling = Math.max(
    INSPECTOR_W_DEFAULT,
    Math.min(
      640,
      (typeof window === "undefined" ? 1920 : window.innerWidth) - 400
    )
  )
  return Math.min(ceiling, Math.max(INSPECTOR_W_DEFAULT, w))
}

function InspectorShell({
  kind,
  coords,
  actions,
  onClose,
  children,
}: {
  kind: string
  coords?: string
  /** Extra header buttons (e.g. the field chooser), before the close X. */
  actions?: React.ReactNode
  onClose: () => void
  children: React.ReactNode
}) {
  // Width is draggable via the left-edge handle and remembered per browser.
  // The map's ResizeObserver picks the change up, so tiles reflow live.
  const [w, setW] = useState(() => {
    const stored = Number(localStorage.getItem(INSPECTOR_W_KEY))
    return Number.isFinite(stored) && stored > 0
      ? clampW(stored)
      : INSPECTOR_W_DEFAULT
  })
  const drag = useRef<{ x: number; w: number } | null>(null)
  return (
    <aside
      style={{ width: w }}
      className="relative flex shrink-0 flex-col gap-4 overflow-y-auto border-l border-border p-4"
    >
      <div
        role="separator"
        aria-orientation="vertical"
        onPointerDown={(e) => {
          e.preventDefault()
          ;(e.target as HTMLElement).setPointerCapture(e.pointerId)
          drag.current = { x: e.clientX, w }
        }}
        onPointerMove={(e) => {
          if (!drag.current) return
          setW(clampW(drag.current.w + (drag.current.x - e.clientX)))
        }}
        onPointerUp={() => {
          drag.current = null
          setW((v) => {
            localStorage.setItem(INSPECTOR_W_KEY, String(v))
            return v
          })
        }}
        className="absolute inset-y-0 left-0 w-1.5 cursor-col-resize touch-none hover:bg-border active:bg-border"
      />
      <div className="flex items-center justify-between">
        <span className="text-[11px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
          {kind}
        </span>
        <span className="flex items-center gap-2">
          {coords && (
            <span className="num text-[11px] text-muted-foreground">
              {coords}
            </span>
          )}
          {actions}
          {w !== INSPECTOR_W_DEFAULT && (
            <BarTip tip="Reset width">
              <button
                onClick={() => {
                  localStorage.removeItem(INSPECTOR_W_KEY)
                  setW(INSPECTOR_W_DEFAULT)
                }}
                className="text-muted-foreground hover:text-foreground"
                aria-label="Reset width"
              >
                <RotateCcw className="h-3.5 w-3.5" />
              </button>
            </BarTip>
          )}
          <BarTip tip="Close">
            <button
              onClick={onClose}
              className="text-muted-foreground hover:text-foreground"
              aria-label="Close"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </BarTip>
        </span>
      </div>
      {children}
    </aside>
  )
}

/** Per-browser choice of which detail rows the inspector shows; null = all. */
function useStoredKeys(
  storageKey: string
): [string[] | null, (v: string[] | null) => void] {
  const [value, setValue] = useState<string[] | null>(() => {
    try {
      const p = JSON.parse(localStorage.getItem(storageKey)!)
      return Array.isArray(p) ? p : null
    } catch {
      return null
    }
  })
  const set = (v: string[] | null) => {
    if (v === null) localStorage.removeItem(storageKey)
    else localStorage.setItem(storageKey, JSON.stringify(v))
    setValue(v)
  }
  return [value, set]
}

function FieldsButton({
  options,
  cfOptions = [],
  value,
  onChange,
}: {
  options: { key: string; label: string }[]
  /** One entry per custom field on this object's model. */
  cfOptions?: { key: string; label: string }[]
  value: string[] | null
  onChange: (v: string[] | null) => void
}) {
  const allKeys = [...options, ...cfOptions].map((o) => o.key)
  const current = value ?? allKeys
  const toggle = (k: string, on: boolean) => {
    const next = on ? [...current, k] : current.filter((x) => x !== k)
    // Everything ticked = no preference stored; future rows appear by default.
    onChange(next.length === allKeys.length ? null : next)
  }
  return (
    <Popover>
      <BarTip tip="Details">
        <PopoverTrigger asChild>
          <button
            className="text-muted-foreground hover:text-foreground"
            aria-label="Details"
          >
            <SlidersHorizontal className="h-3.5 w-3.5" />
          </button>
        </PopoverTrigger>
      </BarTip>
      <PopoverContent align="end" className="w-56 gap-1 p-2">
        {options.map((o) => (
          <FormCheckbox
            key={o.key}
            label={o.label}
            checked={current.includes(o.key)}
            onChange={(v) => toggle(o.key, v)}
            className="items-center rounded px-2 py-1 text-[12px] hover:bg-muted/60"
          />
        ))}
        {cfOptions.length > 0 && (
          <>
            <div className="my-1 h-px bg-border" />
            <p className="px-2 py-0.5 text-[10px] font-semibold tracking-[0.08em] text-muted-foreground uppercase">
              Custom fields
            </p>
            {cfOptions.map((o) => (
              <FormCheckbox
                key={o.key}
                label={o.label}
                checked={current.includes(o.key)}
                onChange={(v) => toggle(o.key, v)}
                className="items-center rounded px-2 py-1 text-[12px] hover:bg-muted/60"
              />
            ))}
          </>
        )}
        {value !== null && (
          <button
            onClick={() => onChange(null)}
            className="mt-1 w-full rounded px-2 py-1 text-left text-[12px] text-muted-foreground hover:bg-muted/60 hover:text-foreground"
          >
            Show all
          </button>
        )}
      </PopoverContent>
    </Popover>
  )
}

export function SiteInspector({
  site: s,
  onClose,
}: {
  site: SiteMapSite
  onClose: () => void
}) {
  const [fields, setFields] = useStoredKeys("site-map:inspector-site-fields")
  const siteCfs = (useCustomFieldDefs("site").data?.results ?? []).map((d) => ({
    key: cfOptionKey(d.key),
    label: d.label ?? d.key,
  }))
  return (
    <InspectorShell
      kind="Site"
      coords={
        s.latitude !== null ? `${num(s.latitude)}, ${num(s.longitude!)}` : ""
      }
      actions={
        <FieldsButton
          options={SITE_FIELD_OPTIONS}
          cfOptions={siteCfs}
          value={fields}
          onChange={setFields}
        />
      }
      onClose={onClose}
    >
      <div className="flex items-center gap-2 text-sm">
        <span className="inline-flex h-6 w-6 items-center justify-center rounded bg-muted text-muted-foreground">
          <Building2 className="h-3.5 w-3.5" />
        </span>
        <span className="min-w-0 truncate font-medium">{s.name}</span>
      </div>
      <div className="flex items-center gap-2 text-[12px] text-muted-foreground">
        <span>
          {s.device_count} device{s.device_count === 1 ? "" : "s"}
          {s.floor_plan_count > 0 &&
            ` · ${s.floor_plan_count} floor plan${s.floor_plan_count === 1 ? "" : "s"}`}
        </span>
        <RowCheckBadge check={s.check} />
      </div>
      <div className="grid gap-1.5">
        <span className="text-[11px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
          Details
        </span>
        <SiteDetailRows site={s} enabledKeys={fields ?? undefined} />
      </div>
      {s.floor_plans.length > 0 && (
        <div className="grid gap-2">
          <span className="text-[11px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
            Floor plans
          </span>
          <div className="grid gap-0.5">
            {s.floor_plans.map((fp) => (
              <Link
                key={fp.id}
                to="/floorplans/$id"
                params={{ id: fp.id }}
                className="truncate rounded px-1.5 py-1 text-[12px] hover:bg-muted"
              >
                ⌗ {fp.name}
              </Link>
            ))}
          </div>
        </div>
      )}
      <div className="mt-auto grid gap-2 border-t border-border pt-3">
        <OpenLink to="/sites/$id" params={{ id: s.id }} className="w-full">
          Open site
        </OpenLink>
      </div>
    </InspectorShell>
  )
}

export function DeviceInspector({
  device: d,
  editing,
  fovEditor,
  onTraceCables,
  onConnected,
  onRemove,
  onClose,
}: {
  device: SiteMapDevice
  editing: boolean
  /** FOV editor slot - rendered when the device's role has FOV. */
  fovEditor?: React.ReactNode
  /** Highlight a run's cables on the map. */
  onTraceCables?: (cableIds: string[]) => void
  /** Called after a cable is connected from the Ports section. */
  onConnected?: () => void
  onRemove: () => void
  onClose: () => void
}) {
  const [fields, setFields] = useStoredKeys("site-map:inspector-device-fields")
  const deviceCfs = (useCustomFieldDefs("device").data?.results ?? []).map(
    (d) => ({ key: cfOptionKey(d.key), label: d.label ?? d.key })
  )
  return (
    <InspectorShell
      kind="Device"
      coords={`${num(d.latitude)}, ${num(d.longitude)}`}
      actions={
        <FieldsButton
          options={DEVICE_FIELD_OPTIONS}
          cfOptions={deviceCfs}
          value={fields}
          onChange={setFields}
        />
      }
      onClose={onClose}
    >
      <div className="flex items-center gap-2 text-sm">
        <TileBadge color={d.role?.color ?? ""} />
        <span className="min-w-0 truncate font-mono font-medium">{d.name}</span>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        {d.status && (
          <ColorBadge
            name={d.status.name}
            color={d.status.color || undefined}
          />
        )}
        {d.role && (
          <ColorBadge name={d.role.name} color={d.role.color || undefined} />
        )}
        {d.device_type && <Badge variant="outline">{d.device_type}</Badge>}
      </div>
      {d.front_image && (
        <img
          src={d.front_image}
          alt={d.device_type ?? "device"}
          className="max-h-16 w-full rounded-md border border-border object-contain"
        />
      )}
      {d.site && (
        <div className="text-[12px] text-muted-foreground">
          Site:{" "}
          <Link to="/sites/$id" params={{ id: d.site.id }} className="link">
            {d.site.name}
          </Link>
        </div>
      )}
      {fovEditor}

      <div className="grid gap-1.5">
        <span className="text-[11px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
          Details
        </span>
        {/* Empty shownKeys: the inspector's badges cover status/role/type,
            everything else from the device page renders here. */}
        <DeviceExtraRows
          id={d.id}
          shownKeys={[]}
          enabledKeys={fields ?? undefined}
          lat={d.latitude}
          lng={d.longitude}
        />
      </div>

      <div className="grid gap-1.5">
        <span className="text-[11px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
          Cabling
        </span>
        <DevicePathsList
          deviceId={d.id}
          onTraceCables={onTraceCables}
          max={4}
        />
      </div>

      <DevicePortsSection device={d} onConnected={onConnected} />

      <div className="mt-auto grid gap-2 border-t border-border pt-3">
        <OpenLink to="/devices/$id" params={{ id: d.id }} className="w-full">
          Open device
        </OpenLink>
        {editing && d.can_edit && (
          <BarButton
            className="w-full text-destructive hover:text-destructive"
            onClick={onRemove}
          >
            <MapPinOff /> Remove from map
          </BarButton>
        )}
      </div>
    </InspectorShell>
  )
}

export function MarkerInspector({
  marker: m,
  canEdit,
  editing,
  deviceLink,
  fovEditor,
  onTraceCables,
  onUpdate,
  onDelete,
  onClose,
}: {
  marker: SiteMapMarker
  canEdit: boolean
  editing: boolean
  /** Linked-device picker slot. */
  deviceLink?: React.ReactNode
  /** FOV editor slot - rendered when the marker's type has FOV. */
  fovEditor?: React.ReactNode
  /** Highlight the linked device's cables on the map. */
  onTraceCables?: (cableIds: string[]) => void
  onUpdate: (patch: { label?: string; description?: string }) => void
  onDelete: () => void
  onClose: () => void
}) {
  // The linked device honours the same per-browser field choice as the
  // device inspector.
  const [fields, setFields] = useStoredKeys("site-map:inspector-device-fields")
  const deviceCfs = (useCustomFieldDefs("device").data?.results ?? []).map(
    (d) => ({ key: cfOptionKey(d.key), label: d.label ?? d.key })
  )
  return (
    <InspectorShell
      kind="Marker"
      coords={`${num(m.latitude)}, ${num(m.longitude)}`}
      actions={
        m.device ? (
          <FieldsButton
            options={DEVICE_FIELD_OPTIONS}
            cfOptions={deviceCfs}
            value={fields}
            onChange={setFields}
          />
        ) : undefined
      }
      onClose={onClose}
    >
      <div className="flex items-center gap-2 text-sm">
        <TileBadge color={m.type?.color ?? ""} icon={m.type?.icon} />
        <span className="min-w-0 truncate font-medium">
          {m.label || m.device?.name || m.type?.name || "Marker"}
        </span>
      </div>
      {canEdit ? (
        <MarkerFields key={m.id} marker={m} onUpdate={onUpdate} />
      ) : (
        m.description && (
          <p className="text-[12px] text-muted-foreground">{m.description}</p>
        )
      )}
      {deviceLink}
      {fovEditor}
      {m.device && (
        <div className="grid gap-1.5">
          <span className="text-[11px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
            Linked device
          </span>
          <DeviceExtraRows
            id={m.device.id}
            shownKeys={[]}
            enabledKeys={fields ?? undefined}
          />
        </div>
      )}
      {m.device && (
        <div className="grid gap-1.5">
          <span className="text-[11px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
            Cabling
          </span>
          <DevicePathsList
            deviceId={m.device.id}
            onTraceCables={onTraceCables}
            max={4}
          />
        </div>
      )}
      <div className="mt-auto grid gap-2 border-t border-border pt-3">
        {m.device && (
          <OpenLink
            to="/devices/$id"
            params={{ id: m.device.id }}
            className="w-full"
          >
            Open device
          </OpenLink>
        )}
        {canEdit && editing && (
          <BarButton
            className="w-full text-destructive hover:text-destructive"
            onClick={onDelete}
          >
            <Trash2 /> Remove marker
          </BarButton>
        )}
      </div>
    </InspectorShell>
  )
}

/** Label + description - saved on blur or Enter, like tray fields. */
function MarkerFields({
  marker: m,
  onUpdate,
}: {
  marker: SiteMapMarker
  onUpdate: (patch: { label?: string; description?: string }) => void
}) {
  const [label, setLabel] = useState(m.label)
  const [description, setDescription] = useState(m.description)
  return (
    <>
      <Field label="Label" hint="Overrides the type name">
        <Input
          value={label}
          onChange={(e) => setLabel(e.target.value)}
          onBlur={() => label !== m.label && onUpdate({ label })}
          onKeyDown={(e) =>
            e.key === "Enter" && (e.target as HTMLElement).blur()
          }
          placeholder={m.type?.name || "Optional"}
          className="h-8 text-sm"
        />
      </Field>
      <Field label="Description">
        <Input
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          onBlur={() =>
            description !== m.description && onUpdate({ description })
          }
          onKeyDown={(e) =>
            e.key === "Enter" && (e.target as HTMLElement).blur()
          }
          placeholder="Optional"
          className="h-8 text-sm"
        />
      </Field>
    </>
  )
}

/** A line's two ends as links: two sites, or - a circuit to a provider
 * network (#466) - its site and the network. */
export function LineEnds({ edge: e }: { edge: SiteMapConnection }) {
  return (
    <>
      <Link to="/sites/$id" params={{ id: e.site_a.id }} className="link">
        {e.site_a.name}
      </Link>
      {" ↔ "}
      {e.provider_network ? (
        <Link
          to="/provider-networks/$id"
          params={{ id: e.provider_network.id }}
          className="link"
        >
          {e.provider_network.name}
        </Link>
      ) : (
        <Link to="/sites/$id" params={{ id: e.site_z.id }} className="link">
          {e.site_z.name}
        </Link>
      )}
    </>
  )
}

/** A provider network picked on the map (#466): its provider and the
 * circuits that meet at it, each to its line. */
export function ProviderNetworkInspector({
  network: pn,
  onFocusConnection,
  onClose,
}: {
  network: SiteMapProviderNetwork
  /** Select a circuit's line on the map. */
  onFocusConnection: (id: string) => void
  onClose: () => void
}) {
  return (
    <InspectorShell kind="Provider network" onClose={onClose}>
      <div className="flex items-center gap-2 text-sm">
        <Cloud className="size-4 shrink-0 text-muted-foreground" aria-hidden />
        <span className="min-w-0 truncate font-medium">{pn.name}</span>
      </div>
      <div>
        <PanelRow label="Provider">
          <Link
            to="/providers/$id"
            params={{ id: pn.provider.id }}
            className="link"
          >
            {pn.provider.color ? (
              <ColorBadge name={pn.provider.name} color={pn.provider.color} />
            ) : (
              pn.provider.name
            )}
          </Link>
        </PanelRow>
        {pn.service_id && (
          <PanelRow label="Service ID">
            <span className="font-mono">{pn.service_id}</span>
          </PanelRow>
        )}
        <PanelRow label="Sites">
          <span className="num">{pn.site_ids.length}</span>
        </PanelRow>
      </div>
      <PanelSection label={`Circuits · ${pn.circuits.length}`}>
        <div className="divide-y divide-border">
          {pn.circuits.map((c) => {
            const rate = fmtKbps(c.commit_rate_kbps)
            return (
              <button
                key={c.id}
                type="button"
                onClick={() => onFocusConnection(`circuit:${c.id}`)}
                className="grid w-full gap-0.5 rounded px-1 py-1.5 text-left text-[12px] hover:bg-muted/60"
              >
                <span className="flex min-w-0 items-center gap-2">
                  <span className="min-w-0 flex-1 truncate font-mono font-medium">
                    {c.cid}
                  </span>
                  {c.status && (
                    <ColorBadge
                      name={c.status.name}
                      color={c.status.color || undefined}
                    />
                  )}
                </span>
                <span className="truncate text-[11px] text-muted-foreground">
                  {[c.site.name, c.type, rate].filter(Boolean).join(" · ")}
                </span>
              </button>
            )
          })}
        </div>
      </PanelSection>
      <div className="mt-auto grid gap-2 border-t border-border pt-3">
        <OpenLink
          to="/provider-networks/$id"
          params={{ id: pn.id }}
          className="w-full"
        >
          Open provider network
        </OpenLink>
      </div>
    </InspectorShell>
  )
}

export function ConnectionInspector({
  edge: e,
  onClose,
}: {
  edge: SiteMapConnection
  onClose: () => void
}) {
  const rawId = e.id.split(":")[1]
  return (
    <InspectorShell kind="Link" onClose={onClose}>
      <div className="flex items-center gap-2 text-sm">
        <span
          className={
            "min-w-0 truncate font-medium " +
            (e.kind === "circuit" ? "font-mono" : "")
          }
        >
          {e.name}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge variant="outline" className="uppercase">
          {e.kind}
        </Badge>
        {e.status && (
          <ColorBadge
            name={e.status.name}
            color={e.status.color || undefined}
          />
        )}
      </div>
      <div className="text-[12px] text-muted-foreground">
        <LineEnds edge={e} />
      </div>
      <LinkFacts line={e} />
      {(e.kind === "circuit" || e.kind === "tunnel") && (
        <div className="mt-auto grid gap-2 border-t border-border pt-3">
          {e.kind === "circuit" ? (
            <OpenLink
              to="/circuits/$id"
              params={{ id: rawId }}
              className="w-full"
            >
              Open circuit
            </OpenLink>
          ) : (
            <OpenLink
              to="/tunnels/$id"
              params={{ id: rawId }}
              className="w-full"
            >
              Open tunnel
            </OpenLink>
          )}
        </div>
      )}
    </InspectorShell>
  )
}

/** A line that stands for many cables. */
export function BundleInspector({
  bundle,
  onPick,
  onClose,
}: {
  bundle: SiteMapCableBundle
  onPick: (cableId: string) => void
  onClose: () => void
}) {
  return (
    <InspectorShell kind="Cables" onClose={onClose}>
      <div className="text-sm font-medium">{bundleTitle(bundle)}</div>
      <BundleCables bundle={bundle} onPick={onPick} />
    </InspectorShell>
  )
}

/** A cable picked on the map: what it is, how fast its links are, and the
 * ports at their ends - the facts its popover shows, with every link. */
export function CableInspector({
  cable: c,
  onClose,
}: {
  cable: SiteMapCable
  onClose: () => void
}) {
  return (
    <InspectorShell kind="Cable" onClose={onClose}>
      <div className="flex items-center gap-2 text-sm">
        <span className="min-w-0 truncate font-mono font-medium">
          {c.label || "Cable"}
        </span>
      </div>
      <CableSummary cable={c} />
      <LinkFacts line={{ ...c, kind: "cable", name: c.label }} />
      <div className="mt-auto grid gap-2 border-t border-border pt-3">
        <OpenLink to="/cables/$id" params={{ id: c.id }} className="w-full">
          Open cable
        </OpenLink>
      </div>
    </InspectorShell>
  )
}

/** The device's cable-able ports, each cabled (● click to trace) or empty
 * (＋ Connect → seeds a cable form with that port as the A-side). The fast
 * way to wire fiber straight from the map. */
function DevicePortsSection({
  device: d,
  onConnected,
}: {
  device: SiteMapDevice
  onConnected?: () => void
}) {
  const [connect, setConnect] = useState<{
    kind: "interface" | "front_port" | "rear_port"
    id: string
    name: string
  } | null>(null)

  const [ifs, fps, rps] = useQueries({
    queries: [
      {
        queryKey: ["ports", "interface", d.id],
        queryFn: () =>
          api<Paginated<Interface>>(
            `/api/interfaces/?device=${d.id}&page_size=500`
          ),
      },
      {
        queryKey: ["ports", "front", d.id],
        queryFn: () =>
          api<Paginated<FrontPort>>(
            `/api/front-ports/?device=${d.id}&page_size=500`
          ),
      },
      {
        queryKey: ["ports", "rear", d.id],
        queryFn: () =>
          api<Paginated<RearPort>>(
            `/api/rear-ports/?device=${d.id}&page_size=500`
          ),
      },
    ],
  })

  type Row = {
    kind: "interface" | "front_port" | "rear_port"
    id: string
    name: string
    label: string
    cable: { color: string } | null
  }
  const rows: Row[] = [
    ...(ifs.data?.results ?? []).map((p) => ({
      kind: "interface" as const,
      id: p.id,
      name: p.name,
      label: "if",
      cable: p.cable,
    })),
    ...(rps.data?.results ?? []).map((p) => ({
      kind: "rear_port" as const,
      id: p.id,
      name: p.name,
      label: p.is_splitter ? "splitter" : "rear",
      cable: p.cable,
    })),
    ...(fps.data?.results ?? []).map((p) => ({
      kind: "front_port" as const,
      id: p.id,
      name: p.name,
      label: "front",
      cable: p.cable,
    })),
  ]

  if (ifs.isLoading || fps.isLoading || rps.isLoading)
    return <Loading className="min-h-16" />
  if (rows.length === 0) return null

  return (
    <div className="grid gap-1.5">
      <span className="text-[11px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
        Ports
      </span>
      <ul className="grid gap-0.5">
        {rows.map((r) => (
          <li
            key={`${r.kind}:${r.id}`}
            className="flex items-center gap-2 rounded px-1.5 py-1 text-[12px] hover:bg-muted/40"
          >
            <span className="w-12 shrink-0 text-[10px] text-muted-foreground/70">
              {r.label}
            </span>
            <span className="min-w-0 flex-1 truncate font-mono">{r.name}</span>
            {r.cable ? (
              <BarTip tip="Cabled">
                <span
                  className="size-2.5 shrink-0 rounded-full"
                  style={{ backgroundColor: r.cable.color || "#0ea5e9" }}
                />
              </BarTip>
            ) : (
              <button
                type="button"
                className={cn(
                  "inline-flex shrink-0 items-center gap-0.5 rounded px-1.5 py-0.5",
                  "text-[11px] text-primary hover:bg-primary/10"
                )}
                onClick={() =>
                  setConnect({ kind: r.kind, id: r.id, name: r.name })
                }
              >
                <Plus className="size-3" /> Connect
              </button>
            )}
          </li>
        ))}
      </ul>

      <Dialog
        open={connect !== null}
        onOpenChange={(o) => !o && setConnect(null)}
      >
        <DialogContent size="2xl">
          <DialogHeader>
            <DialogTitle>
              Connect a cable from {d.name}:{connect?.name}
            </DialogTitle>
          </DialogHeader>
          {connect && (
            <CableForm
              initialA={[{ kind: connect.kind, id: connect.id }]}
              onSaved={() => {
                setConnect(null)
                onConnected?.()
              }}
              onCancel={() => setConnect(null)}
            />
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}
