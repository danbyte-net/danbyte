import { Fragment, useMemo, useState } from "react"

import type {
  CatalystPlace,
  CatalystPlaces,
  CatalystPreview,
  CatalystRule,
  CatalystSetup,
} from "@/lib/api"
import {
  CatalystKindBadge,
  buildCatalystModelColumns,
  buildCatalystPlaceColumns,
  buildCatalystPreviewColumns,
  notReadText,
} from "@/components/columns/catalyst-columns"
import type { CatalystSpots } from "@/components/columns/catalyst-columns"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { FormCombobox, FormSelect } from "@/components/forms"
import { usePickerOptions } from "@/components/servicenow/use-picker-options"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { InfoTip } from "@/components/ui/info-tip"
import { Section } from "@/components/ui/section"
import { Switch } from "@/components/ui/switch"

// The bodies of the import setup's steps. The wizard around them owns the
// draft and the navigation.

/** The kinds of device to read, and the role new ones get. */
export function DevicesStep({
  groups,
  onGroups,
  interfaces,
  onInterfaces,
  modules,
  onModules,
}: {
  groups: CatalystSetup["groups"]
  onGroups: (v: CatalystSetup["groups"]) => void
  interfaces: boolean
  onInterfaces: (v: boolean) => void
  modules: boolean
  onModules: (v: boolean) => void
}) {
  const roles = usePickerOptions(
    "device-roles-picker",
    "/api/device-roles/?picker=1",
    true
  )
  const set = (key: string, patch: Partial<CatalystSetup["groups"][number]>) =>
    onGroups(groups.map((g) => (g.key === key ? { ...g, ...patch } : g)))
  return (
    <div className="space-y-6">
      <Section title="Kinds of device">
        <div className="grid grid-cols-[auto_minmax(0,1fr)_16rem] items-center gap-x-4 gap-y-2 text-sm">
          <span />
          <span />
          <span className="flex items-center gap-1.5 text-xs whitespace-nowrap text-muted-foreground">
            Role for new devices
            <InfoTip>
              The kind is the role Catalyst Center gives the device. Devices
              that exist keep the role they have.
            </InfoTip>
          </span>
          {groups.map((g) => (
            <Fragment key={g.key}>
              <Checkbox
                checked={g.read}
                aria-label={g.label}
                onCheckedChange={(v) => set(g.key, { read: v === true })}
              />
              <span className="font-medium whitespace-nowrap">{g.label}</span>
              <FormCombobox
                label={`Role of ${g.label}`}
                labelHidden
                value={g.role}
                disabled={!g.read}
                options={roles}
                noneLabel="No role"
                placeholder="No role"
                onChange={(role) => set(g.key, { role })}
              />
            </Fragment>
          ))}
        </div>
      </Section>
      <Section title="Parts">
        <div className="space-y-2.5">
          <PartSwitch
            label="Read interfaces"
            checked={interfaces}
            onChange={onInterfaces}
          >
            Name, description, state, MAC address and MTU. A port the device
            already has under a short name, such as Gi1/0/1, is the same port.
          </PartSwitch>
          <PartSwitch
            label="Read modules"
            checked={modules}
            onChange={onModules}
          >
            Network modules, line cards, power supplies and fans, for device
            types that have module bays. One call per device, so a first sync of
            many switches takes some minutes longer.
          </PartSwitch>
        </div>
      </Section>
    </div>
  )
}

function PartSwitch({
  label,
  checked,
  onChange,
  children,
}: {
  label: string
  checked: boolean
  onChange: (v: boolean) => void
  children: React.ReactNode
}) {
  return (
    <div className="flex items-center gap-3 text-sm">
      <Switch aria-label={label} checked={checked} onCheckedChange={onChange} />
      <span className="font-medium whitespace-nowrap">{label}</span>
      <InfoTip>{children}</InfoTip>
    </div>
  )
}

// ─── Sites ───────────────────────────────────────────────────────────────────

/** The nearest mapped place above ``p``, or "". */
function mappedAbove(
  p: CatalystPlace,
  spots: CatalystSpots,
  byId: Map<string, CatalystPlace>
): string {
  let at = byId.get(p.parent)
  for (let n = 0; at && n < 20; n++) {
    const spot = spots[at.id]
    if (spot) return spot.name
    at = byId.get(at.parent)
  }
  return ""
}

/** The places that hold a mapped one. */
function above(
  spots: CatalystSpots,
  byId: Map<string, CatalystPlace>
): Set<string> {
  const out = new Set<string>()
  for (const id of Object.keys(spots)) {
    let at = byId.get(byId.get(id)?.parent ?? "")
    for (let n = 0; at && n < 20; n++) {
      out.add(at.id)
      at = byId.get(at.parent)
    }
  }
  return out
}

const index = (places: CatalystPlace[]) => new Map(places.map((p) => [p.id, p]))

/** Buildings with devices that neither are a site nor lie in one become new
 * sites. */
function createRest(data: CatalystPlaces, spots: CatalystSpots): CatalystSpots {
  const out = { ...spots }
  const byId = index(data.places)
  for (const p of data.places) {
    if (p.type !== "building" || (data.counted && !p.devices)) continue
    if (out[p.id] || mappedAbove(p, out, byId)) continue
    out[p.id] = { name: p.name, site: null, create: true }
  }
  return out
}

/** A first setup: the sites that match by name or code, and new sites for the
 * other buildings that hold devices. */
export function defaultSpots(data: CatalystPlaces): CatalystSpots {
  const out: CatalystSpots = {}
  for (const p of data.places)
    if (p.match) out[p.id] = { name: p.name, site: p.match.id, create: false }
  return data.counted ? createRest(data, out) : out
}

export function SitesStep({
  data,
  spots,
  onChange,
}: {
  data: CatalystPlaces
  spots: CatalystSpots
  onChange: (v: CatalystSpots) => void
}) {
  const sites = usePickerOptions("sites-picker", "/api/sites/?picker=1")
  const { places, counted } = data
  const byId = useMemo(() => index(places), [places])
  const holding = useMemo(() => above(spots, byId), [spots, byId])
  const columns = useMemo(
    () =>
      buildCatalystPlaceColumns({
        spots,
        sites,
        counted,
        via: (p) => mappedAbove(p, spots, byId),
        split: (p) => holding.has(p.id),
        onSet: (p, spot) => {
          const next = { ...spots }
          if (spot) next[p.id] = { name: p.name, ...spot }
          else delete next[p.id]
          onChange(next)
        },
      }),
    [spots, sites, counted, byId, holding, onChange]
  )
  if (places.length === 0)
    return <EmptyState title="No areas or buildings to read." />
  const used = places.filter(
    (p) => p.type === "building" && (!counted || p.devices > 0)
  )
  const covered = used.filter(
    (p) => spots[p.id] || mappedAbove(p, spots, byId)
  ).length
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="secondary">
          {covered} of {used.length} buildings imported
        </Badge>
        <InfoTip>
          Devices on a floor are at their building&apos;s site. An area can be
          the site instead; its buildings then belong to it. Devices in a
          building that is left out are not imported.
        </InfoTip>
        {data.truncated && <Badge variant="warning">List is cut short</Badge>}
        {data.note && (
          <span className="text-xs text-muted-foreground">
            Devices not counted: {data.note}
          </span>
        )}
        <span className="ml-auto flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={Object.keys(spots).length === 0}
            onClick={() => onChange({})}
          >
            Leave all out
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={covered === used.length}
            onClick={() => onChange(createRest(data, spots))}
          >
            Create sites for the rest
          </Button>
        </span>
      </div>
      <DataTable
        data={places}
        columns={columns}
        flexColumn="path"
        tableId="catalyst-places"
        embedded
        searchable
        searchPlaceholder="Filter places…"
      />
    </div>
  )
}

// ─── Fields ──────────────────────────────────────────────────────────────────

const RULES: { value: CatalystRule; label: string }[] = [
  { value: "danbyte", label: "Keep Danbyte" },
  { value: "catalyst", label: "Use Catalyst Center" },
  { value: "ask", label: "Ask" },
]

export function FieldsStep({
  fields,
  rules,
  off,
  onChange,
}: {
  fields: CatalystSetup["fields"]
  rules: Record<string, CatalystRule>
  /** Fields the setup does not read. */
  off: string[]
  onChange: (v: Record<string, CatalystRule>) => void
}) {
  return (
    <div className="grid max-w-2xl grid-cols-[minmax(0,1fr)_16rem] items-center gap-x-4 gap-y-2 text-sm">
      <span className="text-xs text-muted-foreground">Field</span>
      <span className="flex items-center gap-1.5 text-xs whitespace-nowrap text-muted-foreground">
        When both differ
        <InfoTip>
          A blank in Danbyte, or an empty module bay, is always filled. A
          software version somebody typed by hand is never replaced.
        </InfoTip>
      </span>
      {fields
        .filter((f) => !off.includes(f.field))
        .map((f) => (
          <Fragment key={f.field}>
            <span className="font-medium">{f.label}</span>
            <FormSelect
              label={`Rule for ${f.label}`}
              labelHidden
              value={rules[f.field]}
              options={RULES}
              onChange={(v) =>
                onChange({
                  ...rules,
                  [f.field]:
                    RULES.find((r) => r.value === v)?.value ?? "danbyte",
                })
              }
            />
          </Fragment>
        ))}
    </div>
  )
}

// ─── Preview ─────────────────────────────────────────────────────────────────

export function PreviewStep({
  preview: p,
  onFixSites,
}: {
  preview: CatalystPreview
  onFixSites: () => void
}) {
  const columns = useMemo(() => buildCatalystPreviewColumns(), [])
  const models = useMemo(() => buildCatalystModelColumns(), [])
  const [only, setOnly] = useState<
    CatalystPreview["rows"][number]["kind"] | ""
  >("")
  const rows = useMemo(
    () => (only ? p.rows.filter((r) => r.kind === only) : p.rows),
    [p.rows, only]
  )
  // Those skipped for a reason; what the setup leaves out is counted apart.
  const skipped = Object.values(p.skipped_by).reduce((n, x) => n + x, 0)
  const quiet = p.counts.not_chosen + p.counts.left_out
  const kinds = [
    ["new", p.counts.new],
    ["link", p.counts.link],
    ["update", p.counts.update],
    ["ambiguous", p.counts.ambiguous],
    ["skipped", skipped],
  ] as const
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="num">{p.counts.read.toLocaleString()} read</span>
        {p.sites > 0 && (
          <span className="flex items-center gap-1.5">
            <CatalystKindBadge kind="site" />
            <span className="num">{p.sites}</span>
          </span>
        )}
        {kinds
          .filter(([, n]) => n > 0)
          .map(([k, n]) => (
            <button
              key={k}
              type="button"
              aria-pressed={only === k}
              onClick={() => setOnly((o) => (o === k ? "" : k))}
              className={
                only && only !== k
                  ? "flex items-center gap-1.5 opacity-50"
                  : "flex items-center gap-1.5"
              }
            >
              <CatalystKindBadge kind={k} />
              <span className="num">{n.toLocaleString()}</span>
            </button>
          ))}
        {quiet > 0 && (
          <span className="text-xs text-muted-foreground">
            {quiet.toLocaleString()} left out by the setup
          </span>
        )}
        {p.stopped && <Badge variant="warning">Read in part</Badge>}
        {p.not_read.length > 0 && (
          <Badge variant="warning">{notReadText(p.not_read)}</Badge>
        )}
        <span className="ml-auto flex items-center gap-1.5 text-xs whitespace-nowrap text-muted-foreground">
          Matched by serial number, address, then name
          <InfoTip>
            The serial number decides, then the management address when the
            name, type or MAC address agrees with it, then the name at the same
            site. When two devices fit, the device waits for you to choose.
            Interfaces and the exact stack member numbers are read by the sync,
            not here.
          </InfoTip>
        </span>
      </div>
      {p.no_site > 0 && (
        <div className="flex items-center gap-3 text-sm">
          <Badge variant="warning" className="num">
            {p.no_site}
          </Badge>
          <span>
            {p.no_site === 1 ? "device has" : "devices have"} no site and will
            wait in review
          </span>
          <Button
            variant="outline"
            size="sm"
            className="ml-auto"
            onClick={onFixSites}
          >
            Back to Sites
          </Button>
        </div>
      )}
      {p.rows.length === 0 ? (
        <EmptyState title="Nothing to import." />
      ) : (
        <DataTable
          key={only}
          data={rows}
          columns={columns}
          flexColumn="detail"
          tableId="catalyst-preview"
          embedded
          searchable
          searchPlaceholder="Filter devices…"
        />
      )}
      {p.unmatched_models.length > 0 && (
        <Section
          title="Models without a device type"
          count={p.unmatched_models.length}
        >
          <DataTable
            data={p.unmatched_models}
            columns={models}
            flexColumn="model"
            tableId="catalyst-models"
            embedded
          />
        </Section>
      )}
    </div>
  )
}
