import { Fragment, useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type { UseQueryResult } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { ArrowLeft, ArrowRight, Check, Plus } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  ServiceNowAssetCategories,
  ServiceNowAssetCategory,
  ServiceNowCustomField,
  ServiceNowFieldColumn,
  ServiceNowFields,
  ServiceNowImportSetup,
  ServiceNowLocation,
  ServiceNowPreview,
  ServiceNowRule,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { cn } from "@/lib/utils"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Combobox } from "@/components/ui/combobox"
import type { ComboboxOption } from "@/components/ui/combobox"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { FormCombobox, FormSelect, FormText } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Section } from "@/components/ui/section"
import {
  ServiceNowKindBadge,
  buildServiceNowModelColumns,
  buildServiceNowPreviewColumns,
} from "@/components/columns/servicenow-import-columns"
import {
  SERVICENOW_RULES as RULES,
  addedChoices,
  buildServiceNowFieldMapColumns,
  buildServiceNowFieldPlanColumns,
} from "@/components/columns/servicenow-field-columns"
import type { PickedColumn } from "@/components/columns/servicenow-field-columns"
import { refreshServiceNow } from "./change-dialog"
import { usePickerOptions } from "./use-picker-options"

const STEPS = ["What to import", "Sites", "Fields", "Preview"] as const

interface PickedTable {
  table: string
  label: string
  role: string | null
}
/** What a location becomes: a site that exists, or a new one. */
interface Place {
  name: string
  site: string | null
  create: boolean
}
type Places = Partial<Record<string, Place>>
type Picked = Partial<Record<string, PickedColumn>>

/** A column as a first setup ticks it: the instance's own columns that
 * have values, into the field they most likely are. */
function suggested(
  c: ServiceNowFieldColumn,
  fields: ServiceNowCustomField[]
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

/** The four steps before a first import: what, which locations are sites,
 * who is right per field, and a dry run. */
export function ServiceNowImportSetupDialog({
  id,
  onClose,
}: {
  id: string
  onClose: () => void
}) {
  const q = useQuery({
    queryKey: ["servicenow-setup", id],
    queryFn: () =>
      api<ServiceNowImportSetup>(`/api/servicenow-connections/${id}/setup/`),
    // A draft: a refetch must not replace what is being edited.
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="5xl" aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>Import setup</DialogTitle>
        </DialogHeader>
        {q.isPending ? (
          <Loading />
        ) : q.isError ? (
          <QueryError error={q.error} />
        ) : (
          <Wizard id={id} setup={q.data} onClose={onClose} />
        )}
      </DialogContent>
    </Dialog>
  )
}

function Wizard({
  id,
  setup,
  onClose,
}: {
  id: string
  setup: ServiceNowImportSetup
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [step, setStep] = useState(0)
  const [tables, setTables] = useState<PickedTable[]>(() =>
    setup.setup_at
      ? setup.tables
      : setup.offered_tables.map((t) => ({ ...t, role: null }))
  )
  // Null until edited: a first setup starts from the sites of the same name.
  const [edited, setEdited] = useState<Places | null>(null)
  const [rules, setRules] = useState<Record<string, ServiceNowRule>>(() =>
    Object.fromEntries(setup.fields.map((f) => [f.field, f.rule]))
  )
  const locations = useQuery({
    queryKey: ["servicenow-locations", id],
    queryFn: () =>
      api<{ locations: ServiceNowLocation[]; truncated: boolean }>(
        `/api/servicenow-connections/${id}/locations/`
      ),
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
    retry: false,
  })
  const initial = useMemo<Places>(
    () =>
      setup.setup_at
        ? Object.fromEntries(
            setup.locations.map((l) => [
              l.sys_id,
              { name: l.name, site: l.site?.id ?? null, create: l.create },
            ])
          )
        : Object.fromEntries(
            (locations.data?.locations ?? [])
              .filter((l) => l.match)
              .map((l) => [
                l.sys_id,
                { name: l.name, site: l.match!.id, create: false },
              ])
          ),
    [setup, locations.data]
  )
  const places = edited ?? initial

  const tableNames = tables.map((t) => t.table)
  // Null until edited: a first setup ticks the categories of the CI tables.
  const [editedAssets, setAssets] = useState<ServiceNowAssetCategory[] | null>(
    () => (setup.setup_at ? setup.assets : null)
  )
  const categories = useQuery({
    queryKey: ["servicenow-asset-categories", id, tableNames],
    queryFn: () =>
      api<ServiceNowAssetCategories>(
        `/api/servicenow-connections/${id}/asset-categories/?${new URLSearchParams(
          tableNames.map((t) => ["table", t])
        )}`
      ),
    enabled: step === 0 && tableNames.length > 0,
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
    retry: false,
  })
  const assets =
    editedAssets ??
    (categories.data?.categories ?? [])
      .filter((c) => c.suggested)
      .map(({ sys_id, name, ci_class }) => ({ sys_id, name, ci_class }))
  const fieldsQ = useQuery({
    queryKey: ["servicenow-fields", id, tableNames],
    queryFn: () =>
      api<ServiceNowFields>(
        `/api/servicenow-connections/${id}/fields/?${new URLSearchParams(
          tableNames.map((t) => ["table", t])
        )}`
      ),
    enabled: step >= 2 && tableNames.length > 0,
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
    retry: false,
  })
  const [editedCols, setEditedCols] = useState<Picked | null>(null)
  const initialCols = useMemo<Picked>(() => {
    const offered = new Map(
      (fieldsQ.data?.columns ?? []).map((c) => [c.name, c])
    )
    if (setup.setup_at)
      return Object.fromEntries(
        setup.columns.map((m) => [
          m.column,
          {
            column: m.column,
            label: m.label,
            rule: m.rule,
            field: m.custom_field?.id ?? null,
            key: m.custom_field?.key ?? offered.get(m.column)?.key ?? "",
            type:
              m.custom_field?.type ?? offered.get(m.column)?.guess ?? "text",
            choices: offered.get(m.column)?.choices ?? m.new_choices,
            tag: m.tag,
            prefix: m.prefix,
          },
        ])
      )
    return Object.fromEntries(
      [...offered.values()]
        .filter((c) => c.name.startsWith("u_") && c.samples.length > 0)
        .map((c) => [c.name, suggested(c, fieldsQ.data?.custom_fields ?? [])])
    )
  }, [setup, fieldsQ.data])
  const picked = editedCols ?? initialCols

  const body = () =>
    JSON.stringify({
      tables,
      assets,
      locations: Object.entries(places).map(([sys_id, p]) => ({
        sys_id,
        ...p,
      })),
      rules,
      columns: Object.values(picked).map((p) =>
        p!.tag
          ? { column: p!.column, label: p!.label, tag: true, prefix: p!.prefix }
          : {
              column: p!.column,
              label: p!.label,
              rule: p!.rule,
              choices: p!.choices,
              ...(p!.field
                ? { custom_field: p!.field }
                : { create: { key: p!.key, label: p!.label, type: p!.type } }),
            }
      ),
    })

  const preview = useMutation({
    mutationFn: () =>
      api<ServiceNowPreview>(`/api/servicenow-connections/${id}/preview/`, {
        method: "POST",
        body: body(),
      }),
  })
  const save = useMutation({
    mutationFn: () =>
      api<{ queued: boolean }>(`/api/servicenow-connections/${id}/setup/`, {
        method: "PUT",
        body: body(),
      }),
    onSuccess: (r) => {
      toast.success(r.queued ? "Saved. Import started." : "Saved")
      refreshServiceNow(qc)
      onClose()
    },
    onError: (e) => apiErrorToast(e),
  })
  const go = (to: number) => {
    setStep(to)
    if (to === 3) preview.mutate()
  }
  const ready = tables.length > 0 && (step !== 1 || !locations.isPending)

  return (
    <div className="space-y-5">
      <ol className="flex items-center gap-2 text-[13px]">
        {STEPS.map((label, i) => (
          <li
            key={label}
            aria-current={i === step ? "step" : undefined}
            className="flex items-center gap-2 whitespace-nowrap"
          >
            <span
              className={cn(
                "flex size-5 items-center justify-center rounded-full border text-[11px]",
                i < step && "border-primary bg-primary text-primary-foreground",
                i === step && "border-primary text-foreground",
                i > step && "border-border text-muted-foreground"
              )}
            >
              {i < step ? <Check className="size-3" /> : i + 1}
            </span>
            <span
              className={
                i === step
                  ? "font-medium text-foreground"
                  : "text-muted-foreground"
              }
            >
              {label}
            </span>
            {i < STEPS.length - 1 && (
              <span className="mx-1 h-px w-6 bg-border" />
            )}
          </li>
        ))}
      </ol>

      {step === 0 && (
        <div className="space-y-5">
          <TablesStep
            offered={setup.offered_tables}
            tables={tables}
            onChange={setTables}
          />
          <AssetsStep query={categories} picked={assets} onChange={setAssets} />
        </div>
      )}
      {step === 1 &&
        (locations.isPending ? (
          <Loading />
        ) : locations.isError ? (
          <QueryError error={locations.error} />
        ) : (
          <SitesStep
            locations={locations.data.locations}
            truncated={locations.data.truncated}
            places={places}
            onChange={setEdited}
          />
        ))}
      {step === 2 && (
        <FieldsStep fields={setup.fields} rules={rules} onChange={setRules}>
          {fieldsQ.isPending ? (
            <Loading />
          ) : fieldsQ.isError ? (
            <QueryError error={fieldsQ.error} />
          ) : (
            <CustomFieldsStep
              data={fieldsQ.data}
              picked={picked}
              onChange={setEditedCols}
            />
          )}
        </FieldsStep>
      )}
      {step === 3 &&
        (preview.isError ? (
          <QueryError error={preview.error} />
        ) : preview.data ? (
          <PreviewStep preview={preview.data} />
        ) : (
          <Loading />
        ))}

      <div className="flex items-center justify-between border-t border-border pt-3">
        <Button
          variant="ghost"
          size="sm"
          disabled={save.isPending}
          onClick={() => (step === 0 ? onClose() : go(step - 1))}
        >
          {step === 0 ? (
            "Cancel"
          ) : (
            <>
              <ArrowLeft className="size-3.5" /> Back
            </>
          )}
        </Button>
        {step < 3 ? (
          <Button size="sm" disabled={!ready} onClick={() => go(step + 1)}>
            Next <ArrowRight className="size-3.5" />
          </Button>
        ) : (
          <Button
            size="sm"
            disabled={save.isPending || preview.isPending}
            onClick={() => save.mutate()}
          >
            {save.isPending ? "Saving…" : "Save and import"}
          </Button>
        )}
      </div>
    </div>
  )
}

function TablesStep({
  offered,
  tables,
  onChange,
}: {
  offered: { table: string; label: string }[]
  tables: PickedTable[]
  onChange: (v: PickedTable[]) => void
}) {
  const [extra, setExtra] = useState("")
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
    <div className="space-y-4">
      <div className="grid grid-cols-[auto_minmax(0,1fr)_16rem] items-center gap-x-4 gap-y-2 text-sm">
        <span />
        <span className="text-xs text-muted-foreground">Records</span>
        <span className="text-xs text-muted-foreground">
          Role of new devices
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
              <span className="flex items-center gap-2">
                <span className="font-medium">{t.label}</span>
                {t.label !== t.table && (
                  <span className="font-mono text-[11px] text-muted-foreground">
                    {t.table}
                  </span>
                )}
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
    </div>
  )
}

/** Hardware assets by model category: on order becomes planned devices, in
 * stock becomes stock, in use links to its device. */
function AssetsStep({
  query,
  picked,
  onChange,
}: {
  query: UseQueryResult<ServiceNowAssetCategories>
  picked: ServiceNowAssetCategory[]
  onChange: (v: ServiceNowAssetCategory[]) => void
}) {
  const offered = query.data?.categories ?? []
  // Ticked categories the instance no longer lists stay, to be unticked.
  const rows = [
    ...picked.filter((p) => !offered.some((o) => o.sys_id === p.sys_id)),
    ...offered,
  ]
  const on = new Set(picked.map((p) => p.sys_id))
  return (
    <Section
      title="Hardware assets"
      count={picked.length}
      badge={
        query.data &&
        !query.data.readable && (
          <Badge variant="warning">Categories not readable</Badge>
        )
      }
    >
      {query.isPending && query.fetchStatus !== "idle" ? (
        <Loading />
      ) : query.isError ? (
        <QueryError error={query.error} />
      ) : rows.length === 0 ? (
        <EmptyState title="No asset categories." />
      ) : (
        <div className="grid max-h-56 grid-cols-[auto_minmax(0,1fr)] items-center gap-x-4 gap-y-2 overflow-y-auto text-sm">
          {rows.map((c) => (
            <Fragment key={c.sys_id}>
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
              <span className="flex items-center gap-2 whitespace-nowrap">
                <span className="font-medium">{c.name}</span>
                {c.ci_class && (
                  <span className="font-mono text-[11px] text-muted-foreground">
                    {c.ci_class}
                  </span>
                )}
              </span>
            </Fragment>
          ))}
        </div>
      )}
    </Section>
  )
}

function SitesStep({
  locations,
  truncated,
  places,
  onChange,
}: {
  locations: ServiceNowLocation[]
  truncated: boolean
  places: Places
  onChange: (v: Places) => void
}) {
  const sites = usePickerOptions("sites-picker", "/api/sites/?picker=1")
  const columns = useMemo(
    () => siteColumns(places, sites, onChange),
    [places, sites, onChange]
  )
  if (locations.length === 0)
    return <EmptyState title="No readable locations." />
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <Badge variant="secondary">
          {Object.keys(places).length} of {locations.length} are sites
        </Badge>
        {truncated && <Badge variant="warning">List is cut short</Badge>}
      </div>
      <DataTable
        data={locations}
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

function siteColumns(
  places: Places,
  sites: ComboboxOption[],
  onChange: (v: Places) => void
): ColumnDef<ServiceNowLocation, unknown>[] {
  const set = (l: ServiceNowLocation, p: Omit<Place, "name"> | null) => {
    const next = { ...places }
    if (p) next[l.sys_id] = { name: l.name, ...p }
    else delete next[l.sys_id]
    onChange(next)
  }
  return [
    {
      id: "path",
      accessorKey: "path",
      header: "Location",
      cell: ({ row }) => {
        const above = row.original.path.slice(0, -row.original.name.length)
        return (
          <span>
            <span className="text-muted-foreground">{above}</span>
            <span className="font-medium">{row.original.name}</span>
          </span>
        )
      },
    },
    {
      id: "site",
      accessorFn: (l) => places[l.sys_id]?.site ?? "",
      header: "Site",
      enableSorting: false,
      cell: ({ row }) => (
        <div className="w-56">
          <Combobox
            aria-label={`Site of ${row.original.name}`}
            value={places[row.original.sys_id]?.site ?? null}
            onChange={(v) =>
              set(row.original, v ? { site: v, create: false } : null)
            }
            options={sites}
            noneLabel="Not a site"
            placeholder="Not a site"
          />
        </div>
      ),
    },
    {
      id: "create",
      header: "Create site",
      enableSorting: false,
      cell: ({ row }) => (
        <Checkbox
          aria-label={`Create site ${row.original.name}`}
          checked={places[row.original.sys_id]?.create ?? false}
          onCheckedChange={(v) =>
            set(row.original, v === true ? { site: null, create: true } : null)
          }
        />
      ),
    },
  ]
}

function FieldsStep({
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
        <DeviceFields fields={fields} rules={rules} onChange={onChange} />
      </Section>
      {children}
    </div>
  )
}

function CustomFieldsStep({
  data,
  picked,
  onChange,
}: {
  data: ServiceNowFields
  picked: Picked
  onChange: (v: Picked) => void
}) {
  // Ticked columns the tables no longer offer stay listed, to be unticked.
  const rows = useMemo<ServiceNowFieldColumn[]>(() => {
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
      }))
    return [...gone, ...data.columns]
  }, [data, picked])
  const columns = useMemo(
    () =>
      buildServiceNowFieldMapColumns({
        picked,
        fields: data.custom_fields,
        types: data.types,
        onPick: (c, on) => {
          const next = { ...picked }
          if (on) next[c.name] = suggested(c, data.custom_fields)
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
    >
      {rows.length === 0 ? (
        <EmptyState title="No columns." />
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

function DeviceFields({
  fields,
  rules,
  onChange,
}: {
  fields: ServiceNowImportSetup["fields"]
  rules: Record<string, ServiceNowRule>
  onChange: (v: Record<string, ServiceNowRule>) => void
}) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_14rem] items-center gap-x-4 gap-y-2 text-sm">
      <span className="text-xs text-muted-foreground">Field</span>
      <span className="text-xs text-muted-foreground">ServiceNow column</span>
      <span className="text-xs text-muted-foreground">When both differ</span>
      {fields.map((f) => (
        <Fragment key={f.field}>
          <span className="font-medium">{f.label}</span>
          <span className="font-mono text-[11px] text-muted-foreground">
            {f.column}
          </span>
          <FormSelect
            label={`Rule for ${f.label}`}
            labelHidden
            value={rules[f.field]}
            options={RULES}
            onChange={(v) =>
              onChange({
                ...rules,
                [f.field]: RULES.find((r) => r.value === v)?.value ?? "danbyte",
              })
            }
          />
        </Fragment>
      ))}
    </div>
  )
}

function PreviewStep({ preview: p }: { preview: ServiceNowPreview }) {
  const columns = useMemo(() => buildServiceNowPreviewColumns(), [])
  const models = useMemo(() => buildServiceNowModelColumns(), [])
  const plan = useMemo(
    () => buildServiceNowFieldPlanColumns(p.new_choices, p.may_add_tags),
    [p.new_choices, p.may_add_tags]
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
      </div>
      {p.rows.length === 0 ? (
        <EmptyState title="Nothing to import." />
      ) : (
        <DataTable
          data={p.rows}
          columns={columns}
          flexColumn="detail"
          tableId="servicenow-preview"
          embedded
          searchable
          searchPlaceholder="Filter records…"
        />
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
