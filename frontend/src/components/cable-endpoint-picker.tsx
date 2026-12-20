import { useEffect, useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { X } from "lucide-react"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  Circuit,
  Interface,
  Paginated,
  TerminationInput,
  TerminationKind,
} from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { IconTip } from "@/components/icon-tip"
import { Input } from "@/components/ui/input"
import { TruncatedText } from "@/components/ui/truncated-text"
import { DevicePicker } from "@/components/device-picker"
import { FaceplateView, useHasImagePorts } from "@/components/device-faceplate"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Field, FormCombobox } from "@/components/forms"
import { cn } from "@/lib/utils"
import { PORT_ENDPOINT, PORT_KIND_TABS } from "@/lib/cable-runs"

/** One end of a cable, picked the way people actually patch: look at the
 * panel, click the port. The faceplate is the primary control; the list
 * below is the keyboard/search path and the only way to reach kinds a panel
 * doesn't draw (console, power, aux).
 *
 * Ports already carrying a cable are shown but not selectable - hiding them
 * would make a 48-port panel lie about which slot is which. */

const KIND_ENDPOINT = PORT_ENDPOINT

const LABEL_ENDPOINT: Record<TerminationKind, string> = {
  ...KIND_ENDPOINT,
  power_feed: "power-feeds",
  circuit_termination: "circuit-terminations",
}

const KIND_TABS = PORT_KIND_TABS

interface PortRow {
  id: string
  name: string
  /** Interfaces, front and rear ports carry a label; every port a
   * description. Either says which port this is better than its name (#537). */
  label?: string
  description?: string
  cable?: { id: string } | null
  mark_connected?: boolean
  device?: { id: string; name: string }
  /** Only on a circuit end (/api/circuit-terminations/) - it names its
   * circuit and its side instead of a device and a port. */
  circuit?: { id: string; cid: string }
  term_side?: string
}

const keyOf = (t: { kind: TerminationKind; id: string }) => `${t.kind}:${t.id}`

/** What follows a port's name in the lists and chips: its label, else its
 * description, else nothing (#537). */
export function portNote(r: { label?: string; description?: string }): string {
  return (r.label || "").trim() || (r.description || "").trim()
}

/** The "Filter ports…" match: the name, the label or the description. */
export function portMatches(
  r: { name: string; label?: string; description?: string },
  q: string
): boolean {
  const needle = q.trim().toLowerCase()
  if (!needle) return true
  return [r.name, r.label, r.description].some((v) =>
    (v ?? "").toLowerCase().includes(needle)
  )
}

/** One line of capacity: bar + "12 of 48 free". The full card belongs on a
 * device page; in a form it only has to answer "is there room here?". */
function PortsFreeBar({ deviceId }: { deviceId: string }) {
  const q = useQuery({
    queryKey: ["device-port-utilization", deviceId],
    queryFn: () =>
      api<{ combined: { total: number; connected: number; reserved: number } }>(
        `/api/devices/${deviceId}/port-utilization/`
      ),
    staleTime: 60_000,
  })
  const d = q.data?.combined
  if (!d || d.total === 0) return null
  const used = d.connected + d.reserved
  const free = d.total - used
  return (
    <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
      <div className="h-1 w-24 shrink-0 overflow-hidden rounded-full bg-muted">
        <div
          className="h-full bg-primary"
          style={{ width: `${(used / d.total) * 100}%` }}
        />
      </div>
      <span className="num">
        <span className="font-medium text-foreground">{free}</span> of {d.total}{" "}
        free
      </span>
    </div>
  )
}

export function CableEndpointPicker({
  label,
  hint,
  value,
  onChange,
  seedDeviceId,
  error,
}: {
  label: string
  hint?: string
  value: TerminationInput[]
  onChange: (next: TerminationInput[]) => void
  /** Device of a pre-seeded termination, so the panel opens on it. */
  seedDeviceId?: string | null
  error?: string
}) {
  // A side can span several devices - a QSFP breakout lands on four hosts.
  // Each slot is a tab with its own panel; every slot's picks pool into the
  // one termination list this side submits.
  // What this end lands on. Most cables run box-to-box, but the provider's
  // handoff is a circuit end - a real endpoint, not free text in pp_info.
  const [source, setSource] = useState<"device" | "circuit">(
    value[0]?.kind === "circuit_termination" ? "circuit" : "device"
  )
  const [circuitId, setCircuitId] = useState<string | null>(null)
  const [slots, setSlots] = useState<(string | null)[]>([seedDeviceId ?? null])
  const [slot, setSlot] = useState(0)
  const deviceId = slots[slot] ?? null
  const setDeviceId = (v: string | null) =>
    setSlots((prev) => prev.map((d, i) => (i === slot ? v : d)))
  // Open on the seeded port's own tab and face: a front port starts on
  // Front, a rear port on Rear with the rear panel showing.
  const seeded = value.at(0)?.kind
  const [kind, setKind] = useState<string>(
    seeded && KIND_TABS.some((t) => t.value === seeded) ? seeded : "interface"
  )
  const [q, setQ] = useState("")
  const [names, setNames] = useState<Record<string, string>>({})
  // A picked port's label or description, shown after its name on the chip.
  const [notes, setNotes] = useState<Record<string, string>>({})
  const [slotNames, setSlotNames] = useState<Record<number, string>>({})
  // Front or rear panel - servers and many switches have ports on both.
  const [side, setSide] = useState<"front" | "rear">(
    seeded === "rear_port" ? "rear" : "front"
  )
  // Hovering a row lights that port on the panel - the list and the picture
  // are two views of the same thing, so pointing at one should point at both.
  const [hoverId, setHoverId] = useState<string | null>(null)

  const device = useQuery({
    queryKey: ["device", deviceId],
    queryFn: () =>
      api<{
        id: string
        name: string
        device_type: {
          id: string
          front_image?: string
          rear_image?: string
        } | null
      }>(`/api/devices/${deviceId}/`),
    enabled: !!deviceId,
  })
  const ifaces = useQuery({
    queryKey: ["device-interfaces", deviceId],
    queryFn: () => apiAll<Interface>(`/api/devices/${deviceId}/interfaces/`),
    enabled: !!deviceId,
  })
  // Circuits carry their ends nested, so one fetch feeds both the circuit
  // list and the A/Z rows under it.
  const circuits = useQuery({
    queryKey: ["cable-circuits"],
    queryFn: () => api<Paginated<Circuit>>("/api/circuits/?page_size=500"),
    enabled: source === "circuit",
    staleTime: 60_000,
  })
  const ports = useQuery({
    queryKey: ["cable-ports", kind, deviceId],
    queryFn: () =>
      api<Paginated<PortRow>>(
        `/api/${KIND_ENDPOINT[kind as keyof typeof KIND_ENDPOINT]}/?device=${deviceId}&page_size=500`
      ),
    enabled: !!deviceId,
  })

  // A termination can arrive already chosen ("Connect cable" from a port
  // page, or an edit). Resolve its name so the chip reads as a port, and
  // open the panel on its device.
  const unresolved = value.filter((v) => !names[keyOf(v)])
  useEffect(() => {
    if (unresolved.length === 0) return
    let alive = true
    void Promise.all(
      unresolved.map((v) =>
        api<PortRow>(`/api/${LABEL_ENDPOINT[v.kind]}/${v.id}/`).catch(
          () => null
        )
      )
    ).then((rows) => {
      if (!alive) return
      const add: Record<string, string> = {}
      const addNotes: Record<string, string> = {}
      rows.forEach((r, i) => {
        if (!r) return
        const v = unresolved[i]
        if (v.kind !== "circuit_termination" && portNote(r))
          addNotes[keyOf(v)] = portNote(r)
        add[keyOf(v)] =
          v.kind === "circuit_termination"
            ? `${r.circuit?.cid ?? "circuit"}:Side ${r.term_side}`
            : r.device
              ? `${r.device.name}:${r.name}`
              : r.name
        if (!slots[0] && r.device)
          setSlots((prev) => [r.device!.id, ...prev.slice(1)])
      })
      if (Object.keys(add).length) setNames((prev) => ({ ...prev, ...add }))
      if (Object.keys(addNotes).length)
        setNotes((prev) => ({ ...prev, ...addNotes }))
    })
    return () => {
      alive = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value])

  const deviceName = device.data?.name
  useEffect(() => {
    if (!deviceName) return
    setSlotNames((prev) =>
      prev[slot] === deviceName ? prev : { ...prev, [slot]: deviceName }
    )
  }, [deviceName, slot])

  const hasPhoto = useHasImagePorts(device.data?.device_type?.id)
  const dt = device.data?.device_type
  const hasTypeImage = !!(dt?.front_image || dt?.rear_image)
  // What to show without being asked: the photo with its mapped ports if the
  // type has them, else just the picture so it's obvious which box this is.
  // The schematic is a click away when neither exists (or when wanted).
  const [showRendered, setShowRendered] = useState(false)
  // Per-browser preference: some operators cable from the list alone and the
  // panel just costs vertical space (#130).
  const [hidePanel, setHidePanel] = useState(() => {
    try {
      return localStorage.getItem("danbyte-cable-port-panel") === "hidden"
    } catch {
      return false
    }
  })
  const setPanelHidden = (v: boolean) => {
    setHidePanel(v)
    try {
      localStorage.setItem("danbyte-cable-port-panel", v ? "hidden" : "")
    } catch {
      /* private mode - the toggle still works for the session */
    }
  }
  const effView: "photo" | "bare" | "rendered" = showRendered
    ? "rendered"
    : hasPhoto
      ? "photo"
      : hasTypeImage
        ? "bare"
        : "rendered"
  const selected = useMemo(() => new Set(value.map(keyOf)), [value])
  const rows = (ports.data?.results ?? []).filter((r) => portMatches(r, q))

  const toggle = (
    k: TerminationKind,
    id: string,
    cabled: boolean,
    name?: string,
    note?: string
  ) => {
    if (cabled) return
    const key = keyOf({ kind: k, id })
    if (name) setNames((prev) => ({ ...prev, [key]: name }))
    if (note) setNotes((prev) => ({ ...prev, [key]: note }))
    onChange(
      selected.has(key)
        ? value.filter((v) => keyOf(v) !== key)
        : [...value, { kind: k, id }]
    )
  }

  // The panel's ports carry data-port-{name,kind,id}; one delegated handler
  // turns any of them into a selection instead of a navigation, for both the
  // rendered cages and the photo markers.
  const onPanelClick = (e: React.MouseEvent<HTMLDivElement>) => {
    const el = (e.target as HTMLElement).closest<HTMLElement>("[data-port-id]")
    if (!el) return
    e.preventDefault()
    e.stopPropagation()
    const id = el.dataset.portId
    const portKind = (el.dataset.portKind || "interface") as TerminationKind
    const state = el.dataset.cableState
    if (!id) return
    // Only a real cable blocks a port: one marked connected is waiting for
    // the cable being drawn, and the server clears the mark when it lands.
    toggle(portKind, id, state === "connected", el.dataset.portName)
  }

  return (
    <Field label={label} hint={hint} error={error}>
      <div className="grid gap-3">
        <SegmentedTabs
          value={source}
          onValueChange={(v) => {
            const next = v as "device" | "circuit"
            setSource(next)
            // One end is one kind of port, so a device pick and a circuit
            // pick can't coexist here - switching drops the other family
            // rather than letting the save fail on it.
            onChange(
              value.filter((t) =>
                next === "circuit"
                  ? t.kind === "circuit_termination"
                  : t.kind !== "circuit_termination"
              )
            )
          }}
          items={[
            { value: "device", label: "Device" },
            { value: "circuit", label: "Circuit" },
          ]}
        />

        {source === "circuit" && (
          <div className="grid gap-2">
            <FormCombobox
              label="Circuit"
              value={circuitId ?? ""}
              onChange={setCircuitId}
              options={(circuits.data?.results ?? []).map((c) => ({
                value: c.id,
                label: c.provider ? `${c.cid} · ${c.provider.name}` : c.cid,
              }))}
              placeholder={
                circuits.isLoading ? "Loading…" : "Select a circuit…"
              }
              searchPlaceholder="Search circuits…"
              emptyText="No circuits."
            />
            {circuitId && (
              <div className="overflow-hidden rounded-md border border-border">
                {(
                  circuits.data?.results.find((c) => c.id === circuitId)
                    ?.terminations ?? []
                ).map((t) => {
                  const key = keyOf({ kind: "circuit_termination", id: t.id })
                  const on = selected.has(key)
                  const taken = !!t.cable && !on
                  const where =
                    t.site?.name ?? t.provider_network?.name ?? "unplaced"
                  return (
                    <button
                      key={t.id}
                      type="button"
                      disabled={taken}
                      onClick={() =>
                        toggle(
                          "circuit_termination",
                          t.id,
                          taken,
                          `Side ${t.term_side}`
                        )
                      }
                      className={cn(
                        "flex w-full items-center justify-between px-3 py-1.5 text-left text-xs",
                        on && "bg-accent text-accent-foreground",
                        taken
                          ? "cursor-not-allowed text-muted-foreground/60"
                          : "hover:bg-accent/60"
                      )}
                    >
                      <span className="font-mono">Side {t.term_side}</span>
                      <span className="text-[10px] text-muted-foreground">
                        {taken ? "already cabled" : where}
                      </span>
                    </button>
                  )
                })}
              </div>
            )}
          </div>
        )}

        {source === "device" && (slots.length > 1 || value.length > 0) && (
          <div className="flex items-center gap-1">
            {slots.map((_, i) => (
              <Button
                key={i}
                type="button"
                variant={i === slot ? "secondary" : "ghost"}
                size="sm"
                className="h-6 px-2 text-[11px]"
                onClick={() => setSlot(i)}
              >
                {slotNames[i] ?? `Device ${i + 1}`}
              </Button>
            ))}
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-6 px-2 text-[11px] text-muted-foreground"
              onClick={() => {
                setSlots((prev) => [...prev, null])
                setSlot(slots.length)
              }}
              title="Another device on this end (breakout)"
            >
              + device
            </Button>
          </div>
        )}

        {source === "device" &&
          deviceId &&
          hidePanel &&
          (ifaces.data?.results?.length ?? 0) > 0 && (
            <div className="flex justify-end">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-6 px-2 text-[11px] text-muted-foreground"
                onClick={() => setPanelHidden(false)}
              >
                Show port panel
              </Button>
            </div>
          )}

        {source === "device" &&
          deviceId &&
          !hidePanel &&
          (ifaces.data?.results?.length ?? 0) > 0 && (
            <div className="grid gap-2">
              {/* Orange, not the connected green: on a photo the jacks are
                themselves green and a green outline vanished into them. The
                dark halo keeps it readable on any artwork. Hover is the
                dashed version of the same. */}
              <style>
                {value
                  .map(
                    (v) =>
                      `[data-cable-pick="${label}"] [data-port-id="${v.id}"]{outline:3px solid #f97316;outline-offset:1px;background:#f97316d9;box-shadow:0 0 0 2px #00000073;--port-color:#f97316}`
                  )
                  .join("") +
                  (hoverId
                    ? `[data-cable-pick="${label}"] [data-port-id="${hoverId}"]{outline:3px dashed #f97316;outline-offset:2px;box-shadow:0 0 0 2px #00000073}`
                    : "")}
              </style>
              <div
                data-cable-pick={label}
                className="overflow-x-auto [&_a]:cursor-pointer"
                onClickCapture={onPanelClick}
              >
                <FaceplateView
                  interfaces={ifaces.data?.results ?? []}
                  deviceId={deviceId}
                  deviceTypeId={device.data?.device_type?.id ?? null}
                  mode={effView === "rendered" ? "rendered" : "image"}
                  menus={false}
                  side={side}
                  fit="container"
                />
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] text-muted-foreground">
                  {effView === "bare"
                    ? "Open the port view to pick by clicking"
                    : "Click a port to select it"}
                </span>
                <span className="flex items-center gap-1">
                  {(dt?.rear_image || showRendered) && (
                    <span className="flex items-center gap-0.5 rounded-md border border-border p-0.5">
                      {(["front", "rear"] as const).map((sd) => (
                        <Button
                          key={sd}
                          type="button"
                          variant={side === sd ? "secondary" : "ghost"}
                          size="sm"
                          className="h-5 px-1.5 text-[10px] capitalize"
                          onClick={() => setSide(sd)}
                        >
                          {sd}
                        </Button>
                      ))}
                    </span>
                  )}
                  {(hasPhoto || hasTypeImage) && (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="h-6 px-2 text-[11px]"
                      onClick={() => setShowRendered((v) => !v)}
                    >
                      {showRendered ? "Show photo" : "Show device ports"}
                    </Button>
                  )}
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="h-6 px-2 text-[11px] text-muted-foreground"
                    onClick={() => setPanelHidden(true)}
                  >
                    Hide
                  </Button>
                </span>
              </div>
            </div>
          )}

        {source === "device" && (
          <div className="grid gap-1.5">
            <DevicePicker
              allSites
              label="Device"
              value={deviceId}
              onChange={(v) => {
                setDeviceId(v)
                setQ("")
              }}
            />
            {deviceId && <PortsFreeBar deviceId={deviceId} />}
          </div>
        )}

        {source === "device" && deviceId && (
          <div className="grid gap-2">
            <SegmentedTabs
              value={kind}
              onValueChange={(v) => {
                setKind(v)
                setQ("")
              }}
              items={KIND_TABS}
            />
            <Input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Filter ports…"
              className="h-8 text-xs"
            />
            <div className="max-h-56 overflow-y-auto rounded-md border border-border">
              {rows.length === 0 ? (
                <p className="p-3 text-xs text-muted-foreground">
                  {ports.isLoading ? "Loading…" : "No ports of this kind."}
                </p>
              ) : (
                rows.map((r) => {
                  const cabled = !!r.cable
                  // Marked connected, no cable on record: pickable - the
                  // cable made here is the one the mark stood for.
                  const marked = !cabled && !!r.mark_connected
                  const key = keyOf({ kind: kind as TerminationKind, id: r.id })
                  const on = selected.has(key)
                  const note = portNote(r)
                  return (
                    <button
                      key={r.id}
                      type="button"
                      disabled={cabled}
                      onClick={() =>
                        toggle(
                          kind as TerminationKind,
                          r.id,
                          cabled,
                          r.name,
                          note
                        )
                      }
                      onMouseEnter={() => setHoverId(r.id)}
                      onMouseLeave={() =>
                        setHoverId((cur) => (cur === r.id ? null : cur))
                      }
                      onFocus={() => setHoverId(r.id)}
                      onBlur={() =>
                        setHoverId((cur) => (cur === r.id ? null : cur))
                      }
                      className={cn(
                        "flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-xs",
                        on && "bg-accent text-accent-foreground",
                        cabled
                          ? "cursor-not-allowed text-muted-foreground/60"
                          : "hover:bg-accent/60"
                      )}
                    >
                      <span className="flex min-w-0 items-baseline gap-2">
                        <span className="shrink-0 font-mono">{r.name}</span>
                        {note && (
                          <TruncatedText className="text-muted-foreground">
                            {note}
                          </TruncatedText>
                        )}
                      </span>
                      {cabled && (
                        <span className="shrink-0 text-[10px]">
                          already cabled
                        </span>
                      )}
                      {marked && (
                        <span className="shrink-0 text-[10px] text-muted-foreground">
                          marked connected
                        </span>
                      )}
                    </button>
                  )
                })
              )}
            </div>
          </div>
        )}

        {value.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            {value.length > 1 && (
              <span className="text-[11px] text-muted-foreground">
                {value.length} ports on this end
              </span>
            )}
            {value.map((v) => (
              <Badge
                key={keyOf(v)}
                variant="secondary"
                className="gap-1"
                onMouseEnter={() => setHoverId(v.id)}
                onMouseLeave={() =>
                  setHoverId((cur) => (cur === v.id ? null : cur))
                }
              >
                <span className="font-mono">
                  {names[keyOf(v)] ?? v.id.slice(0, 8)}
                </span>
                {notes[keyOf(v)] && (
                  <TruncatedText className="max-w-40 font-normal text-muted-foreground">
                    {notes[keyOf(v)]}
                  </TruncatedText>
                )}
                <IconTip label="Remove">
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="h-4 w-4"
                    onClick={() =>
                      onChange(value.filter((x) => keyOf(x) !== keyOf(v)))
                    }
                  >
                    <X className="h-3 w-3" />
                  </Button>
                </IconTip>
              </Badge>
            ))}
          </div>
        )}
      </div>
    </Field>
  )
}
