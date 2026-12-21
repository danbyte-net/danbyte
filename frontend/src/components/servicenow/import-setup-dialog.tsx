import { useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowLeft, ArrowRight, Check } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  ServiceNowAssetCategories,
  ServiceNowAssetCategory,
  ServiceNowFields,
  ServiceNowImportSetup,
  ServiceNowLocations,
  ServiceNowPreview,
  ServiceNowRule,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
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

const STEPS = ["Equipment", "Sites", "Fields", "Preview"] as const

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
            choices: offered.get(m.column)?.choices ?? m.new_choices,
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
  const [confirming, setConfirming] = useState(false)
  const go = (to: number) => {
    setStep(to)
    if (to === 3) preview.mutate()
  }
  const ready = tables.length > 0 && (step !== 1 || !locations.isPending)
  const noSite = step === 3 ? (preview.data?.no_site ?? 0) : 0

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
        <EquipmentStep
          offered={setup.offered_tables}
          tables={tables}
          onTables={setTables}
          categories={categories}
          assets={assets}
          onAssets={setAssets}
        />
      )}
      {step === 1 &&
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
          <PreviewStep preview={preview.data} onFixSites={() => go(1)} />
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
            onClick={() => (noSite > 0 ? setConfirming(true) : save.mutate())}
          >
            {save.isPending ? "Saving…" : "Save and import"}
          </Button>
        )}
      </div>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={`Save with ${noSite} ${noSite === 1 ? "device" : "devices"} without a site?`}
        description="They wait in review until each is accepted with a site."
        confirmLabel="Save and import"
        pendingLabel="Saving…"
        destructive={false}
        pending={save.isPending}
        onConfirm={() => save.mutate()}
      />
    </div>
  )
}
