import { useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Boxes, CalendarClock, Columns3, Eye, MapPin } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  CatalystConnection,
  CatalystPlaces,
  CatalystPreview,
  CatalystRule,
  CatalystSetup,
} from "@/lib/api"
import { ConfirmDialog } from "@/components/confirm-dialog"
import type { CatalystSpots } from "@/components/columns/catalyst-columns"
import { PagerWords } from "@/components/data-table"
import type { PagerWordsValue } from "@/components/data-table"
import { useFieldErrors } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog"
import { WizardSteps } from "@/components/wizard-steps"
import type { WizardStepItem } from "@/components/wizard-steps"
import { refreshCatalyst } from "./refresh"
import { ScheduleFields, scheduleBody, scheduleOf } from "./schedule-fields"
import {
  DevicesStep,
  FieldsStep,
  PreviewStep,
  SitesStep,
  defaultSpots,
} from "./setup-steps"

const STEPS: readonly WizardStepItem[] = [
  { key: "devices", label: "Devices", icon: Boxes },
  { key: "sites", label: "Sites", icon: MapPin },
  { key: "fields", label: "Fields", icon: Columns3 },
  { key: "preview", label: "Preview", icon: Eye },
  { key: "schedule", label: "Schedule", icon: CalendarClock },
]
const SITES = 1
const PREVIEW = 3
const SCHEDULE = 4
const WIZARD_PAGER: PagerWordsValue = { back: "Earlier", forward: "Later" }

/** The steps before a first import: which devices, which buildings are
 * sites, who is right per field, a dry run, and when it runs. */
export function CatalystImportSetupDialog({
  id,
  onClose,
}: {
  id: string
  onClose: () => void
}) {
  const q = useQuery({
    queryKey: ["catalyst-setup", id],
    queryFn: () => api<CatalystSetup>(`/api/catalyst-connections/${id}/setup/`),
    // A draft: a refetch must not replace what is being edited.
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
  })
  const conn = useQuery({
    queryKey: ["catalyst-connection", id],
    queryFn: () => api<CatalystConnection>(`/api/catalyst-connections/${id}/`),
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent
        size="6xl"
        aria-describedby={undefined}
        onInteractOutside={(e) => e.preventDefault()}
        className="h-[min(48rem,calc(100dvh-2rem))] w-[min(78rem,calc(100vw-2rem))] gap-0 overflow-hidden p-0"
      >
        {q.data && conn.data ? (
          <Wizard id={id} setup={q.data} conn={conn.data} onClose={onClose} />
        ) : (
          <div className="flex min-h-0 flex-col p-6">
            <DialogTitle className="text-base font-semibold">
              Import setup
            </DialogTitle>
            <div className="mt-5">
              {q.isError || conn.isError ? (
                <QueryError error={q.error ?? conn.error} />
              ) : (
                <Loading />
              )}
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}

function Wizard({
  id,
  setup,
  conn,
  onClose,
}: {
  id: string
  setup: CatalystSetup
  conn: CatalystConnection
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [step, setStep] = useState(0)
  const [groups, setGroups] = useState(setup.groups)
  const [interfaces, setInterfaces] = useState(setup.read_interfaces)
  const [modules, setModules] = useState(setup.read_modules)
  // Null until edited: a first setup starts from the sites of the same name.
  const [edited, setEdited] = useState<CatalystSpots | null>(null)
  const [rules, setRules] = useState<Record<string, CatalystRule>>(() =>
    Object.fromEntries(setup.fields.map((f) => [f.field, f.rule]))
  )
  const [schedule, setSchedule] = useState(() => scheduleOf(conn))
  const places = useQuery({
    queryKey: ["catalyst-places", id],
    queryFn: () =>
      api<CatalystPlaces>(`/api/catalyst-connections/${id}/places/`),
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
    retry: false,
  })
  const initial = useMemo<CatalystSpots>(
    () =>
      setup.setup_at
        ? Object.fromEntries(
            setup.places.map((p) => [
              p.id,
              {
                name: p.name,
                site: p.site?.id ?? null,
                // The new site was accepted since: it is that site now.
                create: p.create && !p.site,
              },
            ])
          )
        : places.data
          ? defaultSpots(places.data)
          : {},
    [setup, places.data]
  )
  const spots = edited ?? initial
  const read = groups.filter((g) => g.read)

  const payload = () => ({
    groups: read.map(({ key, role }) => ({ key, role })),
    places: Object.entries(spots).map(([ext, p]) => ({ id: ext, ...p })),
    rules,
    read_interfaces: interfaces,
    read_modules: modules,
  })
  const preview = useMutation({
    mutationFn: () =>
      api<CatalystPreview>(`/api/catalyst-connections/${id}/preview/`, {
        method: "POST",
        body: JSON.stringify(payload()),
      }),
  })
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const save = useMutation({
    mutationFn: (sync: boolean) =>
      api<{ queued: boolean }>(`/api/catalyst-connections/${id}/setup/`, {
        method: "PUT",
        body: JSON.stringify({
          ...payload(),
          sync,
          schedule: scheduleBody(schedule),
        }),
      }),
    onSuccess: (r) => {
      reset()
      toast.success(r.queued ? "Saved. Sync started." : "Saved")
      refreshCatalyst(qc)
      void qc.invalidateQueries({ queryKey: ["catalyst-connections"] })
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
    read.length > 0 &&
    (step !== SITES || !places.isPending) &&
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
        <PagerWords.Provider value={WIZARD_PAGER}>
          <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-6 py-5">
            {step === 0 && (
              <DevicesStep
                groups={groups}
                onGroups={setGroups}
                interfaces={interfaces}
                onInterfaces={setInterfaces}
                modules={modules}
                onModules={setModules}
              />
            )}
            {step === SITES &&
              (places.isPending ? (
                <Loading />
              ) : places.isError ? (
                <div className="space-y-3">
                  <QueryError error={places.error} />
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => void places.refetch()}
                  >
                    Retry
                  </Button>
                </div>
              ) : (
                <SitesStep
                  data={places.data}
                  spots={spots}
                  onChange={setEdited}
                />
              ))}
            {step === 2 && (
              <FieldsStep
                fields={setup.fields}
                rules={rules}
                off={[
                  ...(interfaces ? [] : ["interfaces"]),
                  ...(modules ? [] : ["modules"]),
                ]}
                onChange={setRules}
              />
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
              <ScheduleFields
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
                  writes="PUT /api/catalyst-connections/{}/setup/"
                  variant="outline"
                  size="sm"
                  disabled={busy}
                  onClick={() => submit(false)}
                >
                  {busy && !save.variables ? "Saving…" : "Save"}
                </Button>
                <Button
                  writes="PUT /api/catalyst-connections/{}/setup/"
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
        writes="PUT /api/catalyst-connections/{}/setup/"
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
