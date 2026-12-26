import { Fragment, useMemo, useState } from "react"
import type { UseQueryResult } from "@tanstack/react-query"
import { ChevronDown, ChevronRight, Plus } from "lucide-react"

import type {
  ServiceNowAssetCategories,
  ServiceNowAssetCategory,
  ServiceNowFieldColumn,
  ServiceNowFields,
  ServiceNowImportSetup,
  ServiceNowLocation,
  ServiceNowLocations,
  ServiceNowPreview,
  ServiceNowRule,
} from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { InfoTip } from "@/components/ui/info-tip"
import { Section } from "@/components/ui/section"
import { Switch } from "@/components/ui/switch"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { FormCombobox, FormSelect, FormText } from "@/components/forms"
import { QueryError } from "@/components/query-error"
import {
  buildServiceNowModelColumns,
  buildServiceNowPreviewColumns,
  ServiceNowKindBadge,
} from "@/components/columns/servicenow-import-columns"
import {
  SERVICENOW_RULES as RULES,
  addedChoices,
  buildServiceNowFieldMapColumns,
  buildServiceNowFieldPlanColumns,
} from "@/components/columns/servicenow-field-columns"
import type { PickedColumn } from "@/components/columns/servicenow-field-columns"
import { buildServiceNowSiteColumns } from "@/components/columns/servicenow-site-columns"
import type {
  ServiceNowPlace,
  ServiceNowPlaces,
} from "@/components/columns/servicenow-site-columns"
import { usePickerOptions } from "./use-picker-options"

// The bodies of the import setup's steps. The wizard around them owns the
// draft and the navigation.

export type { ServiceNowPlaces as Places }

export interface PickedTable {
  table: string
  label: string
  role: string | null
}
export type Picked = Partial<Record<string, PickedColumn>>

/** A column as a first setup ticks it: the instance's own columns that
 * have values, into the field they most likely are. */
export function suggestedColumn(
  c: ServiceNowFieldColumn,
  fields: ServiceNowFields["custom_fields"]
): PickedColumn {
  const target = fields.find((f) => f.id === c.match)
  return {
    column: c.name,
    label: c.label,
    rule: "danbyte",
    field: target?.id ?? null,
    key: c.key,
    type: target?.type ?? c.guess,
    choices: c.choices,
    tag: false,
    prefix: "",
  }
}

// ─── Equipment ───────────────────────────────────────────────────────────────

/** CI tables, the role their new devices get, and hardware assets. */
export function EquipmentStep({
  offered,
  tables,
  onTables,
  categories,
  assets,
  onAssets,
}: {
  offered: { table: string; label: string }[]
  tables: PickedTable[]
  onTables: (v: PickedTable[]) => void
  categories: UseQueryResult<ServiceNowAssetCategories>
  assets: ServiceNowAssetCategory[]
  onAssets: (v: ServiceNowAssetCategory[]) => void
}) {
  return (
    <div className="space-y-6">
      <TablesPart offered={offered} tables={tables} onChange={onTables} />
      <AssetsPart query={categories} picked={assets} onChange={onAssets} />
    </div>
  )
}

function TablesPart({
  offered,
  tables,
  onChange,
}: {
  offered: { table: string; label: string }[]
  tables: PickedTable[]
  onChange: (v: PickedTable[]) => void
}) {
  const [extra, setExtra] = useState("")
  const [advanced, setAdvanced] = useState(
    () => !tables.every((t) => offered.some((o) => o.table === t.table))
  )
  const roles = usePickerOptions(
    "device-roles-picker",
    "/api/device-roles/?picker=1",
    true
  )
  const known = [
    ...offered,
    ...tables.filter((t) => !offered.some((o) => o.table === t.table)),
  ]
  const name = extra.trim().toLowerCase()
  const addable =
    /^(cmdb_ci_|u_|x_)[a-z0-9_]+$/.test(name) &&
    !known.some((t) => t.table === name)
  const add = () => {
    if (!addable) return
    onChange([...tables, { table: name, label: name, role: null }])
    setExtra("")
  }
  return (
    <Section title="Devices">
      <div className="space-y-3">
        <div className="grid grid-cols-[auto_minmax(0,1fr)_16rem] items-center gap-x-4 gap-y-2 text-sm">
          <span />
          <span />
          <span className="flex items-center gap-1.5 text-xs whitespace-nowrap text-muted-foreground">
            Role for new devices
            <InfoTip>
              Devices the import creates from these records get this role.
              Devices that exist keep theirs.
            </InfoTip>
          </span>
          {known.map((t) => {
            const on = tables.find((x) => x.table === t.table)
            return (
              <Fragment key={t.table}>
                <Checkbox
                  checked={!!on}
                  aria-label={t.label}
                  onCheckedChange={(v) =>
                    onChange(
                      v === true
                        ? [...tables, { ...t, role: null }]
                        : tables.filter((x) => x.table !== t.table)
                    )
                  }
                />
                <span
                  className={
                    t.label === t.table
                      ? "font-mono text-[12px]"
                      : "font-medium whitespace-nowrap"
                  }
                >
                  {t.label}
                </span>
                <FormCombobox
                  label={`Role of ${t.label}`}
                  labelHidden
                  value={on?.role ?? null}
                  disabled={!on}
                  options={roles}
                  noneLabel="No role"
                  placeholder="No role"
                  onChange={(role) =>
                    onChange(
                      tables.map((x) =>
                        x.table === t.table ? { ...x, role } : x
                      )
                    )
                  }
                />
              </Fragment>
            )
          })}
        </div>
        <button
          type="button"
          className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
          aria-expanded={advanced}
          onClick={() => setAdvanced((a) => !a)}
        >
          {advanced ? (
            <ChevronDown className="size-3.5" />
          ) : (
            <ChevronRight className="size-3.5" />
          )}
          Advanced
        </button>
        {advanced && (
          <form
            className="flex items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              add()
            }}
          >
            <div className="w-80">
              <FormText
                label="Other table"
                value={extra}
                onChange={setExtra}
                mono
                placeholder="cmdb_ci_…"
              />
            </div>
            <Button type="submit" variant="outline" disabled={!addable}>
              <Plus className="size-3.5" /> Add
            </Button>
          </form>
        )}
      </div>
    </Section>
  )
}

const SHOWN_CATEGORIES = 3

/** Hardware assets by model category: on order becomes planned devices, in
 * stock becomes stock, in use links to its device. One switch; the
 * categories are picked from the CI tables and can be changed. */
function AssetsPart({
  query,
  picked,
  onChange,
}: {
  query: UseQueryResult<ServiceNowAssetCategories>
  picked: ServiceNowAssetCategory[]
  onChange: (v: ServiceNowAssetCategory[]) => void
}) {
  const [open, setOpen] = useState(false)
  const offered = query.data?.categories ?? []
  const suggested = offered
    .filter((c) => c.suggested)
    .map(({ sys_id, name, ci_class }) => ({ sys_id, name, ci_class }))
  const on = picked.length > 0
  const names = picked.map((p) => p.name)
  const loading = query.isPending && query.fetchStatus !== "idle"
  return (
    <Section
      title="Hardware assets"
      badge={
        query.data &&
        !query.data.readable && (
          <Badge variant="warning">Categories not readable</Badge>
        )
      }
    >
      <div className="space-y-3">
        <div className="flex items-center gap-3 text-sm">
          <Switch
            aria-label="Read hardware assets"
            checked={on}
            disabled={loading || !!query.error}
            onCheckedChange={(v) => {
              if (!v) return onChange([])
              if (suggested.length) onChange(suggested)
              else setOpen(true)
            }}
          />
          <span className="font-medium whitespace-nowrap">
            Planned and stock equipment
          </span>
          <InfoTip>
            Assets on order become planned devices, assets in stock become stock
            at their site, and assets in use are linked to their device. Picked
            by model category.
          </InfoTip>
          {loading ? (
            <span className="text-xs text-muted-foreground">Loading…</span>
          ) : on ? (
            <span className="truncate text-xs text-muted-foreground">
              {names.slice(0, SHOWN_CATEGORIES).join(", ")}
              {names.length > SHOWN_CATEGORIES &&
                ` +${names.length - SHOWN_CATEGORIES}`}
            </span>
          ) : null}
          {!loading && !query.error && offered.length > 0 && (
            <Button
              variant="ghost"
              size="sm"
              className="ml-auto"
              aria-expanded={open}
              onClick={() => setOpen((o) => !o)}
            >
              {open ? "Done" : "Change"}
            </Button>
          )}
        </div>
        {query.isError && <QueryError error={query.error} />}
        {open && (
          <CategoryList offered={offered} picked={picked} onChange={onChange} />
        )}
      </div>
    </Section>
  )
}

function CategoryList({
  offered,
  picked,
  onChange,
}: {
  offered: ServiceNowAssetCategories["categories"]
  picked: ServiceNowAssetCategory[]
  onChange: (v: ServiceNowAssetCategory[]) => void
}) {
  const [filter, setFilter] = useState("")
  // Ticked categories the instance no longer lists stay, to be unticked.
  const rows = [
    ...picked.filter((p) => !offered.some((o) => o.sys_id === p.sys_id)),
    ...offered,
  ]
  const f = filter.trim().toLowerCase()
  const shown = f ? rows.filter((c) => c.name.toLowerCase().includes(f)) : rows
  const on = new Set(picked.map((p) => p.sys_id))
  return (
    <div className="space-y-2 rounded-md border border-border p-3">
      <Input
        aria-label="Filter categories"
        placeholder="Filter categories…"
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
        className="h-8 w-64"
      />
      {shown.length === 0 ? (
        <EmptyState title="No asset categories." />
      ) : (
        <div className="grid max-h-56 grid-cols-3 gap-x-4 gap-y-1.5 overflow-y-auto text-sm">
          {shown.map((c) => (
            <label
              key={c.sys_id}
              className="flex min-w-0 items-center gap-2 whitespace-nowrap"
            >
              <Checkbox
                checked={on.has(c.sys_id)}
                aria-label={c.name}
                onCheckedChange={(v) =>
                  onChange(
                    v === true
                      ? [
                          ...picked,
                          {
                            sys_id: c.sys_id,
                            name: c.name,
                            ci_class: c.ci_class,
                          },
                        ]
                      : picked.filter((p) => p.sys_id !== c.sys_id)
                  )
                }
              />
              <span className="truncate">{c.name}</span>
            </label>
          ))}
        </div>
      )}
    </div>
  )
}

// ─── Sites ───────────────────────────────────────────────────────────────────

function parents(locations: ServiceNowLocation[]) {
  return new Map(locations.map((l) => [l.sys_id, l]))
}

/** The nearest mapped location above ``l``, or "". */
function mappedAbove(
  l: ServiceNowLocation,
  places: ServiceNowPlaces,
  byId: Map<string, ServiceNowLocation>
): string {
  let at = byId.get(l.parent)
  for (let n = 0; at && n < 20; n++) {
    const p = places[at.sys_id]
    if (p) return p.name
    at = byId.get(at.parent)
  }
  return ""
}

/** Locations in use that neither are a site nor lie in one become new
 * sites; parents before children, so a building covers its rooms. */
function createRest(
  rows: ServiceNowLocation[],
  places: ServiceNowPlaces,
  byId: Map<string, ServiceNowLocation>
): ServiceNowPlaces {
  const out = { ...places }
  for (const l of [...rows].sort((a, b) => a.depth - b.depth)) {
    if (out[l.sys_id] || mappedAbove(l, out, byId)) continue
    out[l.sys_id] = { name: l.name, site: null, create: true }
  }
  return out
}

/** A first setup: the sites that match by name or code, and new sites for
 * the other locations that hold records. */
export function defaultPlaces(data: ServiceNowLocations): ServiceNowPlaces {
  const out: ServiceNowPlaces = {}
  for (const l of data.locations)
    if (l.match)
      out[l.sys_id] = { name: l.name, site: l.match.id, create: false }
  if (!data.counted) return out
  return createRest(
    data.locations.filter((l) => l.records > 0),
    out,
    parents(data.locations)
  )
}

export function SitesStep({
  data,
  places,
  onChange,
}: {
  data: ServiceNowLocations
  places: ServiceNowPlaces
  onChange: (v: ServiceNowPlaces) => void
}) {
  const sites = usePickerOptions("sites-picker", "/api/sites/?picker=1")
  const { locations, counted } = data
  const used = useMemo(
    () =>
      locations
        .filter((l) => l.records > 0)
        .sort((a, b) => b.records - a.records),
    [locations]
  )
  const [all, setAll] = useState(!counted || used.length === 0)
  const byId = useMemo(() => parents(locations), [locations])
  const rows = all ? locations : used
  const columns = useMemo(
    () =>
      buildServiceNowSiteColumns({
        places,
        sites,
        counted,
        via: (l) => mappedAbove(l, places, byId),
        onSet: (l, p: Omit<ServiceNowPlace, "name"> | null) => {
          const next = { ...places }
          if (p) next[l.sys_id] = { name: l.name, ...p }
          else delete next[l.sys_id]
          onChange(next)
        },
      }),
    [places, sites, counted, byId, onChange]
  )
  if (locations.length === 0)
    return <EmptyState title="No readable locations." />
  const open = rows.filter((l) => !places[l.sys_id])
  const matchable = open.filter((l) => l.match)
  const rest = open.filter((l) => !l.match && !mappedAbove(l, places, byId))
  const covered = used.filter(
    (l) => places[l.sys_id] || mappedAbove(l, places, byId)
  ).length
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        {counted ? (
          <Badge variant={covered < used.length ? "warning" : "secondary"}>
            {covered} of {used.length} in use have a site
          </Badge>
        ) : (
          <Badge variant="secondary">
            {Object.keys(places).length} of {locations.length} are sites
          </Badge>
        )}
        {data.truncated && <Badge variant="warning">List is cut short</Badge>}
        {counted && !data.counts_complete && (
          <Badge variant="warning">Counted in part</Badge>
        )}
        {data.note && <Badge variant="warning">{data.note}</Badge>}
        <span className="ml-auto flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={matchable.length === 0}
            onClick={() => {
              const next = { ...places }
              for (const l of matchable)
                next[l.sys_id] = {
                  name: l.name,
                  site: l.match!.id,
                  create: false,
                }
              onChange(next)
            }}
          >
            Match by name
          </Button>
          <InfoTip>
            Same name, else the site&apos;s short name, case ignored. Only sites
            you may see.
          </InfoTip>
          <Button
            variant="outline"
            size="sm"
            disabled={rest.length === 0}
            onClick={() => onChange(createRest(rest, places, byId))}
          >
            Create sites for the rest
          </Button>
          {counted && used.length > 0 && (
            <Button variant="ghost" size="sm" onClick={() => setAll((a) => !a)}>
              {all
                ? "Only locations in use"
                : `Show all ${locations.length.toLocaleString()} locations`}
            </Button>
          )}
        </span>
      </div>
      <DataTable
        data={rows}
        columns={columns}
        flexColumn="path"
        tableId="servicenow-locations"
        embedded
        searchable
        searchPlaceholder="Filter locations…"
      />
    </div>
  )
}

// ─── Fields ──────────────────────────────────────────────────────────────────

export function FieldsStep({
  fields,
  rules,
  onChange,
  children,
}: {
  fields: ServiceNowImportSetup["fields"]
  rules: Record<string, ServiceNowRule>
  onChange: (v: Record<string, ServiceNowRule>) => void
  children: React.ReactNode
}) {
  return (
    <div className="space-y-5">
      <Section title="Device fields">
        <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_14rem] items-center gap-x-4 gap-y-2 text-sm">
          <span className="text-xs text-muted-foreground">Field</span>
          <span className="text-xs text-muted-foreground">From ServiceNow</span>
          <span className="text-xs whitespace-nowrap text-muted-foreground">
            When both differ
          </span>
          {fields.map((f) => (
            <Fragment key={f.field}>
              <span className="font-medium">{f.label}</span>
              <span className="text-muted-foreground">
                {f.column_label || f.column}
              </span>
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
      </Section>
      {children}
    </div>
  )
}

export function CustomFieldsStep({
  data,
  picked,
  onChange,
}: {
  data: ServiceNowFields
  picked: Picked
  onChange: (v: Picked) => void
}) {
  const [all, setAll] = useState(false)
  // Ticked columns the tables no longer offer stay listed, to be unticked.
  const every = useMemo<ServiceNowFieldColumn[]>(() => {
    const known = new Set(data.columns.map((c) => c.name))
    const gone = Object.values(picked)
      .filter((p) => !known.has(p!.column))
      .map((p) => ({
        name: p!.column,
        label: p!.label || p!.column,
        type: "-",
        reference: "",
        tables: [],
        samples: [],
        choices: p!.choices,
        guess: p!.type,
        key: p!.key,
        match: p!.field,
        suggested: false,
      }))
    return [...gone, ...data.columns]
  }, [data, picked])
  // Ticked and suggested columns; empty ones only under "Show all".
  const short = useMemo(
    () => every.filter((c) => picked[c.name] || c.suggested),
    [every, picked]
  )
  const rows = all ? every : short
  const columns = useMemo(
    () =>
      buildServiceNowFieldMapColumns({
        picked,
        fields: data.custom_fields,
        types: data.types,
        onPick: (c, on) => {
          const next = { ...picked }
          if (on) next[c.name] = suggestedColumn(c, data.custom_fields)
          else delete next[c.name]
          onChange(next)
        },
        onChange: (column, patch) => {
          const p = picked[column]
          if (p) onChange({ ...picked, [column]: { ...p, ...patch } })
        },
      }),
    [picked, data, onChange]
  )
  const ticked = Object.values(picked)
  const made = ticked.filter((p) => !p!.field && !p!.tag).length
  const choices = ticked.reduce(
    (n, p) => n + (p!.field ? addedChoices(p!, data.custom_fields).length : 0),
    0
  )
  return (
    <Section
      title="Custom fields"
      count={ticked.length}
      badge={
        <span className="flex items-center gap-1.5">
          {made > 0 && (
            <Badge variant="secondary">
              {made} new {made === 1 ? "field" : "fields"}
            </Badge>
          )}
          {choices > 0 && (
            <Badge variant="secondary">
              {choices} new {choices === 1 ? "choice" : "choices"}
            </Badge>
          )}
          {!data.definitions_read && (
            <Badge variant="warning">Definitions not readable</Badge>
          )}
          {data.unreadable.length > 0 && (
            <Badge variant="warning">
              Not readable: {data.unreadable.join(", ")}
            </Badge>
          )}
        </span>
      }
      actions={
        every.length > short.length && (
          <span className="flex items-center gap-1.5">
            {!all && (
              <InfoTip>
                Ticked columns, and the instance&apos;s own and commonly used
                columns that have values in the sampled records.
              </InfoTip>
            )}
            <Button variant="ghost" size="sm" onClick={() => setAll((a) => !a)}>
              {all ? "Suggested only" : `Show all ${every.length}`}
            </Button>
          </span>
        )
      }
    >
      {rows.length === 0 ? (
        <EmptyState
          title={every.length === 0 ? "No columns." : "Nothing suggested."}
        />
      ) : (
        <DataTable
          data={rows}
          columns={columns}
          flexColumn="samples"
          tableId="servicenow-field-map"
          embedded
          searchable
          searchPlaceholder="Filter columns…"
        />
      )}
    </Section>
  )
}

// ─── Preview ─────────────────────────────────────────────────────────────────

export function PreviewStep({
  preview: p,
  onFixSites,
}: {
  preview: ServiceNowPreview
  onFixSites: () => void
}) {
  const columns = useMemo(() => buildServiceNowPreviewColumns(), [])
  const models = useMemo(() => buildServiceNowModelColumns(), [])
  const plan = useMemo(
    () => buildServiceNowFieldPlanColumns(p.new_choices, p.may_add_tags),
    [p.new_choices, p.may_add_tags]
  )
  const unclear = useMemo(
    () => p.rows.filter((r) => r.kind === "ambiguous"),
    [p.rows]
  )
  const rows = useMemo(
    () => p.rows.filter((r) => r.kind !== "ambiguous"),
    [p.rows]
  )
  const kinds = ["new", "link", "ambiguous", "skipped"] as const
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="num">{p.counts.read} read</span>
        {p.sites > 0 && (
          <span className="flex items-center gap-1.5">
            <ServiceNowKindBadge kind="site" />
            <span className="num">{p.sites}</span>
          </span>
        )}
        {[...kinds, "update" as const]
          .filter((k) => p.counts[k] > 0)
          .map((k) => (
            <span key={k} className="flex items-center gap-1.5">
              <ServiceNowKindBadge kind={k} />
              <span className="num">{p.counts[k]}</span>
            </span>
          ))}
        {p.hidden > 0 && !p.stopped && (
          <Badge variant="warning">{p.hidden} hidden by ServiceNow</Badge>
        )}
        {p.stopped && (
          <Badge variant="warning">
            First {p.counts.read} of {p.total}
          </Badge>
        )}
        <span className="ml-auto flex items-center gap-1.5 text-xs whitespace-nowrap text-muted-foreground">
          Matched by link, serial number, asset tag, then name
          <InfoTip>
            A record keeps the device it is linked to. Otherwise the serial
            number decides, then the asset tag, then the exact name at the same
            site. Blank and placeholder values match nothing. When two devices
            fit, or two records share a serial number or name, the record waits
            under Could not match: Danbyte never picks one.
          </InfoTip>
        </span>
      </div>
      {p.no_site > 0 && (
        <div className="border-warning/40 bg-warning/10 flex items-center gap-3 rounded-md border px-3 py-2 text-sm">
          <span>
            <span className="num">{p.no_site}</span>{" "}
            {p.no_site === 1 ? "device has" : "devices have"} no site, so{" "}
            {p.no_site === 1 ? "it waits" : "they wait"} in review.
          </span>
          <Button
            variant="outline"
            size="sm"
            className="ml-auto"
            onClick={onFixSites}
          >
            Fix in Sites
          </Button>
        </div>
      )}
      {rows.length === 0 ? (
        <EmptyState title="Nothing to import." />
      ) : (
        <DataTable
          data={rows}
          columns={columns}
          flexColumn="detail"
          tableId="servicenow-preview"
          embedded
          searchable
          searchPlaceholder="Filter records…"
        />
      )}
      {unclear.length > 0 && (
        <Section title="Could not match" count={p.counts.ambiguous}>
          <DataTable
            data={unclear}
            columns={columns}
            flexColumn="detail"
            tableId="servicenow-unmatched"
            embedded
          />
        </Section>
      )}
      {p.custom_fields.length > 0 && (
        <Section title="Custom fields" count={p.custom_fields.length}>
          <DataTable
            data={p.custom_fields}
            columns={plan}
            flexColumn="detail"
            tableId="servicenow-field-plan"
            embedded
          />
        </Section>
      )}
      {p.unmatched_models.length > 0 && (
        <Section title="Unmatched models" count={p.unmatched_models.length}>
          <DataTable
            data={p.unmatched_models}
            columns={models}
            flexColumn="model"
            tableId="servicenow-models"
            embedded
          />
        </Section>
      )}
    </div>
  )
}
