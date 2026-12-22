import { useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Boxes, CalendarClock, Columns3, Eye, MapPin } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  ServiceNowAssetCategories,
  ServiceNowAssetCategory,
  ServiceNowConnection,
  ServiceNowFields,
  ServiceNowImportSetup,
  ServiceNowLocations,
  ServiceNowPreview,
  ServiceNowRule,
} from "@/lib/api"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { PagerWords } from "@/components/data-table"
import type { PagerWordsValue } from "@/components/data-table"
import {
  FormCombobox,
  FormSelect,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { WizardSteps } from "@/components/wizard-steps"
import type { WizardStepItem } from "@/components/wizard-steps"
import { refreshServiceNow } from "./change-dialog"
import {
  CustomFieldsStep,
  EquipmentStep,
  FieldsStep,
  PreviewStep,
  SitesStep,
  defaultPlaces,
  suggestedColumn,
} from "./setup-steps"
import type { Picked, PickedTable, Places } from "./setup-steps"
import { usePickerOptions } from "./use-picker-options"

const STEPS: readonly WizardStepItem[] = [
  { key: "equipment", label: "Equipment", icon: Boxes },
  { key: "sites", label: "Sites", icon: MapPin },
  { key: "fields", label: "Fields", icon: Columns3 },
  { key: "preview", label: "Preview", icon: Eye },
  { key: "schedule", label: "Schedule", icon: CalendarClock },
]
const SITES = 1
const PREVIEW = 3
const SCHEDULE = 4
const WIZARD_PAGER: PagerWordsValue = { back: "Earlier", forward: "Later" }

/** The steps before a first import: what, which locations are sites, who
 * is right per field, a dry run, and when it runs. */

/** The choices a column starts with: what the instance offers, else what
 * runs met. A new choice field with neither starts from the samples. */
export function startChoices(
  m: ServiceNowImportSetup["columns"][number],
  offered: ServiceNowFields["columns"][number] | undefined
): string[] {
  const base = offered?.choices ?? m.new_choices
  const type = m.custom_field?.type ?? offered?.guess ?? "text"
  if (type === "select" && !m.custom_field && base.length === 0)
    return offered?.samples ?? []
  return base
}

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
  const tableNames = tables.map((t) => t.table)
  // Counted per chosen table, so read once the tables are settled.
  const locations = useQuery({
    queryKey: ["servicenow-locations", id, tableNames],
    queryFn: () =>
      api<ServiceNowLocations>(
        `/api/servicenow-connections/${id}/locations/?${new URLSearchParams(
          tableNames.map((t) => ["table", t])
        )}`
      ),
    enabled: step >= 1 && tableNames.length > 0,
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
        : locations.data
          ? defaultPlaces(locations.data)
          : {},
    [setup, locations.data]
  )
  const places = edited ?? initial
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
            choices: startChoices(m, offered.get(m.column)),
            tag: m.tag,
            prefix: m.prefix,
          },
        ])
      )
    return Object.fromEntries(
      [...offered.values()]
        .filter((c) => c.name.startsWith("u_") && c.samples.length > 0)
        .map((c) => [
          c.name,
          suggestedColumn(c, fieldsQ.data?.custom_fields ?? []),
        ])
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
  // Saving with devices that have no site sends them to review: ask first.
  const [confirming, setConfirming] = useState<boolean | null>(null)
  const go = (to: number) => {
    setStep(to)
    if (to === PREVIEW) preview.mutate()
  }
  const ready =
    tables.length > 0 &&
    (step !== SITES || !locations.isPending) &&
    // The no-site check on save reads the preview: no leaving without one.
    (step !== PREVIEW || (!preview.isPending && !!preview.data))
  const noSite = step === SCHEDULE ? (preview.data?.no_site ?? 0) : 0
  const busy = save.isPending
  const submit = (sync: boolean) =>
    noSite > 0 ? setConfirming(sync) : save.mutate(sync)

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
              <EquipmentStep
                offered={setup.offered_tables}
                tables={tables}
                onTables={setTables}
                categories={categories}
                assets={assets}
                onAssets={setAssets}
              />
            )}
            {step === SITES &&
              (locations.isPending ? (
                <Loading />
              ) : locations.isError ? (
                <QueryError error={locations.error} />
              ) : (
                <SitesStep
                  data={locations.data}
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
            {step === PREVIEW &&
              (preview.isError ? (
                <div className="space-y-3">
                  <QueryError error={preview.error} />
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => preview.mutate()}
                  >
                    Retry
                  </Button>
                </div>
              ) : preview.data ? (
                <PreviewStep
                  preview={preview.data}
                  onFixSites={() => go(SITES)}
                />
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
                  writes="PUT /api/servicenow-connections/{}/setup/"
                  variant="outline"
                  size="sm"
                  disabled={busy}
                  onClick={() => submit(false)}
                >
                  {busy && !save.variables ? "Saving…" : "Save"}
                </Button>
                <Button
                  writes="PUT /api/servicenow-connections/{}/setup/"
                  size="sm"
                  disabled={busy}
                  onClick={() => submit(true)}
                >
                  {busy && save.variables ? "Saving…" : "Save and sync now"}
                </Button>
              </>
            )}
          </div>
        </footer>
      </div>
      <ConfirmDialog
        writes="PUT /api/servicenow-connections/{}/setup/"
        open={confirming !== null}
        onOpenChange={(o) => !o && setConfirming(null)}
        title={`Save with ${noSite} ${noSite === 1 ? "device" : "devices"} without a site?`}
        description="They wait in review until each is accepted with a site."
        confirmLabel={confirming ? "Save and sync now" : "Save"}
        pendingLabel="Saving…"
        destructive={false}
        pending={busy}
        onConfirm={() =>
          save.mutate(!!confirming, { onSettled: () => setConfirming(null) })
        }
      />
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
