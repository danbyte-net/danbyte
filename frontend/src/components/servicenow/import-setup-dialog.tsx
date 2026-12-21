import { Fragment, useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type { UseQueryResult } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { Boxes, CalendarClock, Columns3, Eye, MapPin, Plus } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  ServiceNowAssetCategories,
  ServiceNowAssetCategory,
  ServiceNowConnection,
  ServiceNowCustomField,
  ServiceNowFieldColumn,
  ServiceNowFields,
  ServiceNowImportSetup,
  ServiceNowLocation,
  ServiceNowPreview,
  ServiceNowRule,
} from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Combobox } from "@/components/ui/combobox"
import type { ComboboxOption } from "@/components/ui/combobox"
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog"
import { DataTable, PagerWords } from "@/components/data-table"
import type { PagerWordsValue } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import {
  FormCombobox,
  FormSelect,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Section } from "@/components/ui/section"
import { WizardSteps } from "@/components/wizard-steps"
import type { WizardStepItem } from "@/components/wizard-steps"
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

const STEPS: readonly WizardStepItem[] = [
  { key: "what", label: "What to import", icon: Boxes },
  { key: "sites", label: "Sites", icon: MapPin },
  { key: "fields", label: "Fields", icon: Columns3 },
  { key: "preview", label: "Preview", icon: Eye },
  { key: "schedule", label: "Schedule", icon: CalendarClock },
]
const PREVIEW = 3
const SCHEDULE = 4
const WIZARD_PAGER: PagerWordsValue = { back: "Earlier", forward: "Later" }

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

/** The steps before a first import: what, which locations are sites, who
 * is right per field, a dry run, and when it runs. */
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
  const conn = useQuery({
    queryKey: ["servicenow-connection", id],
    queryFn: () =>
      api<ServiceNowConnection>(`/api/servicenow-connections/${id}/`),
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent
        size="6xl"
        aria-describedby={undefined}
        onInteractOutside={(e) => e.preventDefault()}
        className="h-[min(48rem,calc(100dvh-2rem))] w-[min(78rem,calc(100vw-2rem))] gap-0 overflow-hidden p-0"
      >
        {q.isPending || conn.isPending ? (
          <Shell title="Import setup">
            <Loading />
          </Shell>
        ) : q.isError || conn.isError ? (
          <Shell title="Import setup">
            <QueryError error={q.error ?? conn.error} />
          </Shell>
        ) : (
          <Wizard id={id} setup={q.data} conn={conn.data} onClose={onClose} />
        )}
      </DialogContent>
    </Dialog>
  )
}

/** Loading and errors, before the wizard has its rail. */
function Shell({
  title,
  children,
}: {
  title: string
  children: React.ReactNode
}) {
  return (
    <div className="flex min-h-0 flex-col p-6">
      <DialogTitle className="text-base font-semibold">{title}</DialogTitle>
      <div className="mt-5">{children}</div>
    </div>
  )
}

function Wizard({
  id,
  setup,
  conn,
  onClose,
}: {
  id: string
  setup: ServiceNowImportSetup
  conn: ServiceNowConnection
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

  const payload = () => ({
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
  const body = () => JSON.stringify(payload())

  const preview = useMutation({
    mutationFn: () =>
      api<ServiceNowPreview>(`/api/servicenow-connections/${id}/preview/`, {
        method: "POST",
        body: body(),
      }),
  })
  const [schedule, setSchedule] = useState<Schedule>(() => ({
    sync_mode: conn.sync_mode,
    poll_interval_minutes: String(conn.poll_interval_minutes),
    grace_days: String(conn.grace_days),
    vrf_id: conn.vrf_id ?? null,
    vrf_mode: conn.vrf_mode,
  }))
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const save = useMutation({
    mutationFn: (sync: boolean) =>
      api<{ queued: boolean }>(`/api/servicenow-connections/${id}/setup/`, {
        method: "PUT",
        body: JSON.stringify({
          ...payload(),
          sync,
          schedule: {
            ...schedule,
            poll_interval_minutes: Number(schedule.poll_interval_minutes) || 60,
            grace_days: Number(schedule.grace_days) || 0,
          },
        }),
      }),
    onSuccess: (r, sync) => {
      reset()
      toast.success(
        !sync ? "Saved" : r.queued ? "Saved. Sync started." : "Saved"
      )
      refreshServiceNow(qc)
      void qc.invalidateQueries({ queryKey: ["servicenow-connections"] })
      void qc.invalidateQueries({ queryKey: ["servicenow-connection"] })
      onClose()
    },
    onError: (e) => {
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })
  const go = (to: number) => {
    setStep(to)
    if (to === PREVIEW) preview.mutate()
  }
  const ready = tables.length > 0 && (step !== 1 || !locations.isPending)
  const busy = save.isPending

  return (
    <div className="grid h-full min-h-0 grid-cols-[12rem_minmax(0,1fr)]">
      <aside className="flex min-h-0 flex-col border-r border-border bg-muted/40 p-5">
        <p className="text-sm font-semibold whitespace-nowrap">Import setup</p>
        <p className="mt-0.5 truncate text-[12px] text-muted-foreground">
          {conn.name}
        </p>
        <WizardSteps
          className="mt-6"
          label="Import steps"
          steps={STEPS}
          index={step}
          onGo={go}
          disabled={busy}
        />
      </aside>
      <div className="flex min-h-0 min-w-0 flex-col">
        <header className="px-6 pt-6 pr-12">
          <DialogTitle className="text-base font-semibold">
            {STEPS[step].label}
          </DialogTitle>
        </header>
        {/* The tables' own pagers say Earlier/Later here: Back and
            Continue in the footer are the wizard's. */}
        <PagerWords.Provider value={WIZARD_PAGER}>
          <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-6 py-5">
            {step === 0 && (
              <div className="space-y-5">
                <TablesStep
                  offered={setup.offered_tables}
                  tables={tables}
                  onChange={setTables}
                />
                <AssetsStep
                  query={categories}
                  picked={assets}
                  onChange={setAssets}
                />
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
              <FieldsStep
                fields={setup.fields}
                rules={rules}
                onChange={setRules}
              >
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

            {step === SCHEDULE && (
              <ScheduleStep
                value={schedule}
                onChange={setSchedule}
                errors={fieldErrors}
              />
            )}
          </div>
        </PagerWords.Provider>
        <footer className="flex items-center gap-2 border-t border-border px-6 py-3">
          <Button variant="ghost" size="sm" disabled={busy} onClick={onClose}>
            Cancel
          </Button>
          <div className="ml-auto flex items-center gap-2">
            {step > 0 && (
              <Button
                variant="outline"
                size="sm"
                disabled={busy}
                onClick={() => go(step - 1)}
              >
                Back
              </Button>
            )}
            {step < SCHEDULE ? (
              <Button size="sm" disabled={!ready} onClick={() => go(step + 1)}>
                Continue to {STEPS[step + 1].label}
              </Button>
            ) : (
              <>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={busy}
                  onClick={() => save.mutate(false)}
                >
                  {busy && !save.variables ? "Saving…" : "Save"}
                </Button>
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={() => save.mutate(true)}
                >
                  {busy && save.variables ? "Saving…" : "Save and sync now"}
                </Button>
              </>
            )}
          </div>
        </footer>
      </div>
    </div>
  )
}

interface Schedule {
  sync_mode: ServiceNowConnection["sync_mode"]
  poll_interval_minutes: string
  grace_days: string
  vrf_id: string | null
  vrf_mode: ServiceNowConnection["vrf_mode"]
}

/** When the import runs and where its addresses go. Stored with the setup. */
function ScheduleStep({
  value: v,
  onChange,
  errors,
}: {
  value: Schedule
  onChange: (v: Schedule) => void
  errors: Record<string, string | undefined>
}) {
  const vrfs = usePickerOptions("vrfs-picker", "/api/vrfs/?picker=1")
  const set = (patch: Partial<Schedule>) => onChange({ ...v, ...patch })
  return (
    <div className="grid max-w-3xl gap-3 sm:grid-cols-3">
      <FormSelect
        label="Mode"
        value={v.sync_mode}
        onChange={(m) =>
          set({ sync_mode: m === "auto" || m === "manual" ? m : "review" })
        }
        options={[
          { value: "review", label: "Review" },
          { value: "auto", label: "Automatic" },
          { value: "manual", label: "Manual" },
        ]}
        info="Review: each run proposes changes for a person to accept. Automatic: clear changes apply by themselves; unclear ones still wait. Manual: runs only on Sync now."
        error={errors.sync_mode}
      />
      <FormText
        label="Interval in minutes"
        type="number"
        value={v.poll_interval_minutes}
        onChange={(x) => set({ poll_interval_minutes: x })}
        disabled={v.sync_mode === "manual"}
        error={errors.poll_interval_minutes}
      />
      <FormText
        label="Missing after days"
        type="number"
        value={v.grace_days}
        onChange={(x) => set({ grace_days: x })}
        info="A linked record gone from ServiceNow this long is flagged as missing."
        error={errors.grace_days}
      />
      <FormCombobox
        label="Address VRF"
        value={v.vrf_id}
        onChange={(x) => set({ vrf_id: x })}
        noneLabel="Global"
        placeholder="Global"
        options={vrfs}
        error={errors.vrf_id}
      />
      <FormSelect
        label="Address outside it"
        value={v.vrf_mode}
        onChange={(x) =>
          set({ vrf_mode: x === "search" ? "search" : "pinned" })
        }
        options={[
          { value: "pinned", label: "Skip" },
          { value: "search", label: "Look in other VRFs" },
        ]}
        info="What to do with a management address that has no prefix in the VRF."
        error={errors.vrf_mode}
      />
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
