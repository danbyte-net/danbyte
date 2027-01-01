import { useEffect, useMemo, useState } from "react"
import { Link, useNavigate } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  AlertTriangle,
  Building2,
  Check,
  CircleCheck,
  ClipboardList,
  DraftingCompass,
  SlidersHorizontal,
} from "lucide-react"
import type { LucideIcon } from "lucide-react"

import { toast } from "sonner"

import { ApiError, api } from "@/lib/api"
import type {
  Blueprint,
  BlueprintConflict,
  BlueprintDeployResult,
  BlueprintStageResult,
  BlueprintObjectType,
  BlueprintParameter,
  BlueprintPlan,
  BlueprintPlanObject,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import { OBJECT_DETAIL_ROUTES } from "@/lib/object-routes"
import { useSiteOptions } from "@/lib/use-site-options"
import { useMe } from "@/lib/use-me"
import { useWorkingSite } from "@/lib/use-working-site"
import { cn } from "@/lib/utils"
import { WizardSteps } from "@/components/wizard-steps"
import {
  FormCheckbox,
  FormCombobox,
  FormSelect,
  FormText,
} from "@/components/forms"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { LocalityBadge } from "@/components/locality-badge"
import { QueryError } from "@/components/query-error"
import { KIND_ONE, KIND_TITLE } from "@/components/blueprints/kinds"
import { IncludeGroups } from "@/components/blueprints/include-groups"
import {
  ChecksCard,
  PartsCard,
  partRows,
  warningLines,
} from "@/components/blueprints/parts-card"
import {
  DeployRoleBadge,
  countsText,
} from "@/components/blueprints/deploy-role"
import { DevicePicker } from "@/components/device-picker"
import { PrefixPicker } from "@/components/prefix-picker"
import { VlanPicker } from "@/components/vlan-picker"
import { askPlanDetails } from "@/components/planning/plan-details-store"

// Deploy a blueprint at a site (docs/features/blueprints.md): choose, where,
// settings, review - and apply from the review. The rail and frame are the
// setup wizard's. A step with nothing to ask is left out: a blueprint opened
// from its own page skips Blueprint, one without parameters skips Settings.

export type DeployStep = "blueprint" | "where" | "settings" | "review"

const META: Record<
  DeployStep,
  { label: string; title: string; line: string; icon: LucideIcon }
> = {
  blueprint: {
    label: "Blueprint",
    title: "Choose a blueprint",
    line: "What to build.",
    icon: DraftingCompass,
  },
  where: {
    label: "Where",
    title: "Where does it go?",
    line: "Everything is made at this site.",
    icon: Building2,
  },
  settings: {
    label: "Settings",
    title: "Settings",
    line: "Defaults are filled in.",
    icon: SlidersHorizontal,
  },
  review: {
    label: "Review",
    title: "Review",
    line: "Nothing is made until you apply.",
    icon: ClipboardList,
  },
}

/** The steps to walk: the ones with something to ask. */
export function deploySteps(
  fromBlueprintPage: boolean,
  blueprint: Pick<Blueprint, "parameters"> | undefined
): DeployStep[] {
  const out: DeployStep[] = []
  if (!fromBlueprintPage) out.push("blueprint")
  out.push("where")
  if (!blueprint || blueprint.parameters.length > 0) out.push("settings")
  out.push("review")
  return out
}

/** Values the settings form starts with: each parameter's default. */
export function initialValues(
  params: BlueprintParameter[]
): Record<string, string | boolean> {
  const out: Record<string, string | boolean> = {}
  for (const p of params) {
    if (p.type === "boolean") out[p.name] = p.default === true
    else out[p.name] = p.default == null ? "" : String(p.default)
  }
  return out
}

/** What is sent: empty fields left out, so the server's default applies. */
export function valuesToSend(
  values: Record<string, string | boolean>
): Record<string, string | boolean> {
  return Object.fromEntries(Object.entries(values).filter(([, v]) => v !== ""))
}

/** The plan's objects grouped by kind, in the order they are made. */
export function groupByKind(
  objects: BlueprintPlanObject[]
): [string, BlueprintPlanObject[]][] {
  const out = new Map<string, BlueprintPlanObject[]>()
  for (const o of objects) {
    const list = out.get(o.kind) ?? []
    list.push(o)
    out.set(o.kind, list)
  }
  return [...out.entries()]
}

/** What the form can say before the server does. */
export function localError(
  p: BlueprintParameter,
  v: string | boolean | undefined
): string | undefined {
  if (typeof v !== "string" || v === "") return undefined
  if (p.type === "text" && p.pattern) {
    try {
      if (!new RegExp(`^(?:${p.pattern})$`).test(v))
        return `Doesn't match ${p.pattern}`
    } catch {
      return undefined
    }
  }
  if (p.type === "integer") {
    if (!/^-?\d+$/.test(v.trim())) return "A whole number"
    const n = Number(v)
    if (p.min != null && n < p.min) return `At least ${p.min}`
    if (p.max != null && n > p.max) return `At most ${p.max}`
  }
  return undefined
}

/** The review's own choices sent back on every check and on apply: values
 * typed in place of picks, and clashes adopted, by the row's `where`. */
export interface DeployChoices {
  overrides: Record<string, string>
  adopt: string[]
}

/** The choices with one pick set; an empty value, or the pick itself when
 * it was not typed, drops it so the server picks again. */
export function withOverride(
  c: DeployChoices,
  where: string,
  value: string,
  picked?: BlueprintPlanObject["picked"]
): DeployChoices {
  const overrides = { ...c.overrides }
  const v = value.trim()
  if (!v || (picked && !picked.override && v === picked.value))
    delete overrides[where]
  else overrides[where] = v
  return { ...c, overrides }
}

/** The choices with one row adopted, or no longer adopted. */
export function withAdopt(
  c: DeployChoices,
  where: string,
  on: boolean
): DeployChoices {
  const rest = c.adopt.filter((w) => w !== where)
  return { ...c, adopt: on ? [...rest, where] : rest }
}

const NO_CHOICES: DeployChoices = { overrides: {}, adopt: [] }

const OBJECT_ENDPOINTS: Partial<Record<BlueprintObjectType, string>> = {
  devicetype: "/api/device-types/?picker=1",
  devicerole: "/api/device-roles/?picker=1",
  platform: "/api/platforms/?picker=1",
  rackrole: "/api/rack-roles/",
  racktype: "/api/rack-types/",
  vlangroup: "/api/vlan-groups/",
  vrf: "/api/vrfs/",
  traytype: "/api/tray-types/",
  floorplan: "/api/floor-plans/?picker=1",
}

interface CatalogRow {
  id: string
  name?: string
  model?: string
  manufacturer?: { name: string } | null
  /** A floor plan's: the building it is a floor of, and "view" for a live
   * view, which nothing can be put on. */
  stack_name?: string | null
  kind?: string
}

function rowLabel(r: CatalogRow): string {
  if (r.model)
    return r.manufacturer?.name ? `${r.manufacturer.name} ${r.model}` : r.model
  if (r.stack_name && r.stack_name !== r.name)
    return `${r.stack_name} · ${r.name}`
  return r.name ?? r.id
}

export interface DeployWizardProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Start with this blueprint (from its page): the first step is skipped. */
  blueprintId?: string
  /** Start at this site (from a site page). */
  siteId?: string
}

export function DeployBlueprintWizard(props: DeployWizardProps) {
  // Mounted only while open, so every opening starts clean.
  return (
    <Dialog open={props.open} onOpenChange={props.onOpenChange}>
      {props.open && <WizardBody {...props} />}
    </Dialog>
  )
}

function WizardBody({ onOpenChange, blueprintId, siteId }: DeployWizardProps) {
  const qc = useQueryClient()
  const sites = useSiteOptions()
  const { site: workingSite } = useWorkingSite()

  const [pick, setPick] = useState<string | null>(blueprintId ?? null)
  const [site, setSite] = useState<string | null>(siteId ?? null)
  const [location, setLocation] = useState<string | null>(null)
  const [values, setValues] = useState<Record<string, string | boolean>>({})
  const [step, setStep] = useState<DeployStep>(
    blueprintId ? "where" : "blueprint"
  )
  const [plan, setPlan] = useState<BlueprintPlan | null>(null)
  const [choices, setChoices] = useState<DeployChoices>(NO_CHOICES)
  const [conflict, setConflict] = useState<string | null>(null)
  const [done, setDone] = useState<BlueprintDeployResult | null>(null)
  // The rack warnings of the review, confirmed once before apply.
  const [confirming, setConfirming] = useState(false)

  const blueprint = useQuery({
    queryKey: ["blueprint", pick],
    queryFn: () => api<Blueprint>(`/api/blueprints/${pick}/`),
    enabled: !!pick,
  })
  const b = blueprint.data?.id === pick ? blueprint.data : undefined

  // Prefill the blueprint's defaults once it is known, and the site: the
  // page's, else the blueprint's own, else the only one the user may write
  // to, else the working site, else the only site there is.
  useEffect(() => {
    if (b) setValues(initialValues(b.parameters))
  }, [b])
  useEffect(() => {
    if (site) return
    const working =
      workingSite && sites.options.some((s) => s.id === workingSite.id)
        ? workingSite.id
        : null
    const fallback =
      b?.owning_site?.id ??
      sites.lockedId ??
      working ??
      (sites.options.length === 1 ? sites.options[0].id : null)
    if (fallback) setSite(fallback)
  }, [site, b, sites.lockedId, sites.options, workingSite])

  const steps = useMemo(() => deploySteps(!!blueprintId, b), [blueprintId, b])
  const index = steps.indexOf(step)

  const target = (c: DeployChoices = choices) => ({
    site_id: site,
    location_id: location,
    values: valuesToSend(values),
    ...c,
  })

  const review = useMutation({
    mutationFn: (c?: DeployChoices) =>
      api<BlueprintPlan>(`/api/blueprints/${pick}/plan/`, {
        method: "POST",
        body: JSON.stringify(target(c)),
      }),
    onSuccess: (p) => {
      setPlan(p)
      // A setting the server refused: back to the form, the error on its field.
      const refused = Object.keys(p.value_errors).length > 0
      setStep(refused && steps.includes("settings") ? "settings" : "review")
    },
    onError: (err) => apiErrorToast(err),
  })

  const apply = useMutation({
    mutationFn: () =>
      api<BlueprintDeployResult>(`/api/blueprints/${pick}/deploy/`, {
        method: "POST",
        body: JSON.stringify({ ...target(), token: plan?.token ?? "" }),
      }),
    onSuccess: (r) => {
      setDone(r)
      qc.invalidateQueries({ queryKey: ["blueprints"] })
      qc.invalidateQueries({ queryKey: ["blueprint", pick] })
      qc.invalidateQueries({ queryKey: ["blueprint-deployments"] })
    },
    onError: (err) => {
      // Something changed since the review: say what, and show the fresh
      // review - apply that, or fix what it names.
      if (err instanceof ApiError && err.status === 409) {
        const body = err.body as BlueprintConflict
        setPlan(body.plan)
        setConflict(body.reason)
        return
      }
      apiErrorToast(err)
    },
  })

  // Stage as planned: one planned change that makes the objects when it is
  // applied (docs/features/blueprints.md#staging-a-deployment).
  const navigate = useNavigate()
  const { canDo } = useMe()
  const canStage = canDo("plannedchange", "add")
  const stage = useMutation({
    mutationFn: async () => {
      const details = await askPlanDetails({})
      if (!details) return null
      return api<BlueprintStageResult>(`/api/blueprints/${pick}/stage/`, {
        method: "POST",
        body: JSON.stringify({
          ...target(),
          token: plan?.token ?? "",
          task: details.taskId,
          title: details.title,
          planned_for: details.plannedFor || null,
          responsible: details.responsible,
        }),
      })
    },
    onSuccess: (r) => {
      if (!r) return
      toast.success("Planned - nothing made yet")
      qc.invalidateQueries({ queryKey: ["blueprint-deployments"] })
      qc.invalidateQueries({ queryKey: ["planned"] })
      qc.invalidateQueries({ queryKey: ["planning-tasks"] })
      onOpenChange(false)
      void navigate({
        to: "/blueprint-deployments/$id",
        params: { id: r.deployment.id },
      })
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 409) {
        const body = err.body as BlueprintConflict
        setPlan(body.plan)
        setConflict(body.reason)
        return
      }
      apiErrorToast(err)
    },
  })

  const busy = review.isPending || apply.isPending || stage.isPending
  const next = () => {
    setConflict(null)
    const following = steps.at(index + 1)
    // Picks and adoptions belong to one review: other settings start over.
    if (following === "review") {
      setChoices(NO_CHOICES)
      review.mutate(NO_CHOICES)
    } else if (following) setStep(following)
  }
  const choose = (c: DeployChoices) => {
    setConflict(null)
    setChoices(c)
    review.mutate(c)
  }
  const back = () => {
    setConflict(null)
    if (index > 0) setStep(steps[index - 1])
  }

  const meta = META[step]
  const warnings = plan?.ok ? warningLines(plan.checks) : []
  const siteName = sites.options.find((s) => s.id === site)?.name
  const blocked =
    (step === "blueprint" && !pick) ||
    (step === "where" && !site) ||
    (step !== "blueprint" && !b)

  return (
    <DialogContent
      size="4xl"
      onInteractOutside={(e) => e.preventDefault()}
      className="h-[min(40rem,calc(100dvh-2rem))] w-[min(60rem,calc(100vw-2rem))] gap-0 overflow-hidden p-0"
    >
      <div className="grid h-full min-h-0 grid-cols-[13rem_minmax(0,1fr)]">
        <Rail
          blueprint={b ? `${b.name} v${b.version}` : undefined}
          steps={steps}
          index={done ? steps.length : index}
          go={(i) => {
            setConflict(null)
            setStep(steps[i])
          }}
          busy={busy}
          locked={!!done}
        />
        <div className="flex min-h-0 min-w-0 flex-col">
          <header className="space-y-1 px-6 pt-6 pr-12">
            <DialogTitle className="text-base font-semibold">
              {done ? "Deployed" : meta.title}
            </DialogTitle>
            <DialogDescription className="text-sm">
              {done
                ? `${done.deployment.blueprint_name} at ${done.deployment.site.name}.`
                : step === "review" && b
                  ? `${b.name} v${b.version} at ${siteName ?? "the site"}. Nothing is made until you apply.`
                  : meta.line}
            </DialogDescription>
          </header>
          <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
            {done ? (
              <DoneStep result={done} onLeave={() => onOpenChange(false)} />
            ) : step === "blueprint" ? (
              <BlueprintStep
                value={pick}
                siteId={siteId}
                onChange={(id) => {
                  setPick(id)
                  setPlan(null)
                }}
                onPicked={(id) => {
                  setPick(id)
                  setPlan(null)
                  setStep("where")
                }}
              />
            ) : blueprint.isError ? (
              <QueryError error={blueprint.error} />
            ) : !b ? (
              <Loading />
            ) : step === "where" ? (
              <WhereStep
                blueprint={b}
                site={site}
                setSite={(v) => {
                  setSite(v)
                  setLocation(null)
                }}
                location={location}
                setLocation={setLocation}
              />
            ) : step === "settings" ? (
              <SettingsStep
                site={site}
                params={b.parameters}
                values={values}
                setValues={setValues}
                errors={plan?.value_errors ?? {}}
              />
            ) : plan ? (
              <ReviewStep
                plan={plan}
                conflict={conflict}
                choices={choices}
                choose={choose}
                busy={busy}
                filename={`${b.slug}-parts`}
              />
            ) : (
              <Loading />
            )}
          </div>
          <footer className="flex items-center gap-2 border-t border-border px-6 py-3">
            {done ? (
              <div className="ml-auto flex items-center gap-2">
                <Button variant="outline" size="sm" asChild>
                  <Link
                    to="/blueprint-deployments/$id"
                    params={{ id: done.deployment.id }}
                    onClick={() => onOpenChange(false)}
                  >
                    Open deployment
                  </Link>
                </Button>
                <Button size="sm" onClick={() => onOpenChange(false)}>
                  Done
                </Button>
              </div>
            ) : (
              <>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => onOpenChange(false)}
                >
                  Cancel
                </Button>
                <div className="ml-auto flex items-center gap-2">
                  {index > 0 && (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={busy}
                      onClick={back}
                    >
                      Back
                    </Button>
                  )}
                  {step === "review" ? (
                    <>
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={busy}
                        onClick={() => {
                          setConflict(null)
                          review.mutate(choices)
                        }}
                      >
                        {review.isPending ? "Checking…" : "Check again"}
                      </Button>
                      {canStage && (
                        <Button
                          writes="POST /api/blueprints/{}/stage/"
                          variant="outline"
                          size="sm"
                          disabled={!plan?.ok || busy}
                          onClick={() => stage.mutate()}
                        >
                          {stage.isPending ? "Planning…" : "Stage as planned"}
                        </Button>
                      )}
                      <Button
                        writes="POST /api/blueprints/{}/deploy/"
                        size="sm"
                        disabled={!plan?.ok || busy}
                        onClick={() =>
                          warnings.length > 0
                            ? setConfirming(true)
                            : apply.mutate()
                        }
                      >
                        {apply.isPending ? "Applying…" : "Apply"}
                      </Button>
                      <ConfirmDialog
                        writes="POST /api/blueprints/{}/deploy/"
                        open={confirming}
                        onOpenChange={setConfirming}
                        title="Apply with warnings?"
                        confirmLabel="Apply"
                        pendingLabel="Applying…"
                        destructive={false}
                        onConfirm={() => {
                          setConfirming(false)
                          apply.mutate()
                        }}
                      >
                        <ul className="space-y-1 text-sm">
                          {warnings.map((w) => (
                            <li key={w}>{w}</li>
                          ))}
                        </ul>
                      </ConfirmDialog>
                    </>
                  ) : (
                    <Button size="sm" disabled={blocked || busy} onClick={next}>
                      {review.isPending
                        ? "Checking…"
                        : steps[index + 1] === "review"
                          ? "Review"
                          : "Continue"}
                    </Button>
                  )}
                </div>
              </>
            )}
          </footer>
        </div>
      </div>
    </DialogContent>
  )
}

function Rail({
  blueprint,
  steps,
  index,
  go,
  busy,
  locked,
}: {
  blueprint?: string
  steps: DeployStep[]
  index: number
  go: (i: number) => void
  busy: boolean
  locked: boolean
}) {
  return (
    <aside className="flex min-h-0 flex-col border-r border-border bg-muted/40 p-5">
      <p className="text-sm font-semibold whitespace-nowrap">
        Deploy a blueprint
      </p>
      {blueprint && (
        <p className="mt-0.5 truncate text-[12px] text-muted-foreground">
          {blueprint}
        </p>
      )}
      <WizardSteps
        className="mt-6"
        label="Deploy steps"
        steps={steps.map((s) => ({ key: s, ...META[s] }))}
        index={index}
        onGo={go}
        // Going back is free; going ahead goes through Continue.
        disabled={busy || locked}
      />
    </aside>
  )
}

// ─── Steps ──────────────────────────────────────────────────────────────

function BlueprintStep({
  value,
  siteId,
  onChange,
  onPicked,
}: {
  value: string | null
  siteId?: string
  onChange: (id: string) => void
  /** Double-click: pick and go on. */
  onPicked: (id: string) => void
}) {
  const [q, setQ] = useState("")
  const list = useQuery({
    queryKey: ["blueprints", "deploy", siteId ?? ""],
    queryFn: () =>
      apiAll<Blueprint>(
        siteId ? `/api/blueprints/?site=${siteId}` : "/api/blueprints/"
      ),
  })
  // One blueprint to choose from: it is chosen.
  const only = list.data?.results.length === 1 ? list.data.results[0].id : null
  useEffect(() => {
    if (only && !value) onChange(only)
  }, [only, value, onChange])
  if (list.isLoading) return <Loading />
  if (list.isError) return <QueryError error={list.error} />
  const all = list.data?.results ?? []
  if (all.length === 0)
    return (
      <EmptyState title="No blueprints yet">
        <Link to="/blueprints/new" className="link text-sm">
          Add a blueprint
        </Link>
      </EmptyState>
    )
  const needle = q.trim().toLowerCase()
  const rows = needle
    ? all.filter(
        (b) =>
          b.name.toLowerCase().includes(needle) ||
          b.description.toLowerCase().includes(needle)
      )
    : all
  return (
    <div className="space-y-3">
      {all.length > 6 && (
        <Input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Filter blueprints…"
          aria-label="Filter blueprints"
          autoFocus
        />
      )}
      <div role="radiogroup" aria-label="Blueprints" className="grid gap-2">
        {rows.map((b) => {
          const selected = value === b.id
          return (
            <button
              key={b.id}
              type="button"
              role="radio"
              aria-checked={selected}
              onClick={() => onChange(b.id)}
              onDoubleClick={() => onPicked(b.id)}
              className={cn(
                "flex w-full items-start gap-3 rounded-lg border p-3 text-left transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring",
                selected
                  ? "border-primary bg-muted/50"
                  : "border-border hover:bg-muted/30"
              )}
            >
              <DraftingCompass className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
              <div className="min-w-0 flex-1 space-y-0.5">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-medium">{b.name}</span>
                  <span className="text-[12px] text-muted-foreground">
                    v{b.version}
                  </span>
                  <LocalityBadge owningSite={b.owning_site} />
                </div>
                <div className="text-[12px] text-muted-foreground">
                  {b.summary_text || "Makes nothing yet"}
                </div>
                {b.description && (
                  <div className="line-clamp-2 text-[12px] text-muted-foreground">
                    {b.description}
                  </div>
                )}
              </div>
              {selected && (
                <Check className="mt-0.5 size-4 shrink-0 text-primary" />
              )}
            </button>
          )
        })}
        {rows.length === 0 && (
          <p className="text-sm text-muted-foreground">No match.</p>
        )}
      </div>
    </div>
  )
}

function WhereStep({
  blueprint,
  site,
  setSite,
  location,
  setLocation,
}: {
  blueprint: Blueprint
  site: string | null
  setSite: (v: string | null) => void
  location: string | null
  setLocation: (v: string | null) => void
}) {
  const sites = useSiteOptions()
  const locations = useQuery({
    queryKey: ["locations", "site", site],
    queryFn: () =>
      apiAll<{ id: string; name: string }>(`/api/locations/?site=${site}`),
    enabled: !!site,
  })
  const local = blueprint.owning_site
  const options = sites.options
    .filter((s) => !local || s.id === local.id)
    .map((s) => ({ value: s.id, label: s.name }))
  return (
    <div className="max-w-md space-y-4">
      <FormCombobox
        label="Site"
        required
        value={site}
        onChange={setSite}
        options={options}
        placeholder="Choose a site"
        disabled={!!site && options.length === 1}
        hint={local ? `Local to ${local.name}` : undefined}
        emptyText="No site you may build at"
      />
      <FormCombobox
        label="Location"
        value={location}
        onChange={setLocation}
        options={(locations.data?.results ?? []).map((l) => ({
          value: l.id,
          label: l.name,
        }))}
        noneLabel="No location"
        placeholder="No location"
        disabled={!site}
      />
    </div>
  )
}

export function SettingsStep({
  site,
  params,
  values,
  setValues,
  errors,
}: {
  site: string | null
  params: BlueprintParameter[]
  values: Record<string, string | boolean>
  setValues: (v: Record<string, string | boolean>) => void
  errors: Record<string, string>
}) {
  const set = (name: string, v: string | boolean) =>
    setValues({ ...values, [name]: v })
  return (
    <div className="max-w-md space-y-4">
      {params.map((p) => (
        <ParameterField
          key={p.name}
          param={p}
          site={site}
          value={values[p.name] ?? (p.type === "boolean" ? false : "")}
          help={fillHelp(p.help, values, params)}
          onChange={(v) => set(p.name, v)}
          error={localError(p, values[p.name]) ?? errors[p.name]}
        />
      ))}
    </div>
  )
}

/** A setting's help with `{{ name }}` filled from the current settings, so
 * "Network 10.{{ base }}.0.0/16" reads 10.5.0.0/16 as it is typed. A picked
 * object, an empty or unknown setting shows `…`. */
export function fillHelp(
  help: string | undefined,
  values: Record<string, string | boolean>,
  params: BlueprintParameter[]
): string {
  if (!help) return ""
  const types = new Map(params.map((p) => [p.name, p.type]))
  return help.replace(
    /\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}/g,
    (_, name: string) => {
      const v = values[name] as string | boolean | undefined
      if (!types.has(name) || types.get(name) === "object") return "…"
      if (typeof v === "boolean") return v ? "yes" : "no"
      return v === undefined || v === "" ? "…" : v
    }
  )
}

function ParameterField({
  param: p,
  site,
  value,
  help,
  onChange,
  error,
}: {
  param: BlueprintParameter
  site: string | null
  value: string | boolean
  help: string
  onChange: (v: string | boolean) => void
  error?: string
}) {
  const hint = help || undefined
  if (p.type === "boolean")
    return (
      <FormCheckbox
        label={p.label}
        checked={value === true}
        onChange={(c: boolean) => onChange(c)}
        hint={hint}
      />
    )
  if (p.type === "choice")
    return (
      <FormSelect
        label={p.label}
        required={p.required}
        value={(value as string) || null}
        onChange={(v) => onChange(v ?? "")}
        options={(p.choices ?? []).map((c) => ({ value: c, label: c }))}
        hint={hint}
        error={error}
      />
    )
  if (p.type === "object")
    return (
      <ObjectParameter
        param={p}
        site={site}
        help={help}
        value={value as string}
        onChange={onChange}
        error={error}
      />
    )
  return (
    <FormText
      label={p.label}
      required={p.required}
      value={value as string}
      onChange={onChange}
      type={p.type === "integer" ? "number" : "text"}
      min={p.min ?? undefined}
      max={p.max ?? undefined}
      mono={p.type === "prefix" || p.type === "ip"}
      placeholder={
        p.type === "prefix"
          ? "10.0.0.0/24"
          : p.type === "ip"
            ? "10.0.0.1/24"
            : undefined
      }
      hint={hint}
      error={error}
    />
  )
}

function ObjectParameter({
  param: p,
  site,
  help,
  value,
  onChange,
  error,
}: {
  param: BlueprintParameter
  site: string | null
  help: string
  value: string
  onChange: (v: string) => void
  error?: string
}) {
  // An object at the target site: the shared pickers, narrowed to the site
  // (VLANs and prefixes without a site are offered too).
  const pickerProps = {
    label: p.label,
    required: true,
    value: value || null,
    onChange: (v: string | null) => onChange(v ?? ""),
    hint: help || undefined,
    error,
  }
  if (p.object === "device")
    return <DevicePicker {...pickerProps} siteId={site} allSites />
  if (p.object === "vlan" || p.object === "prefix") {
    const near = site
      ? { initialFilters: { site }, preferQuery: `site=${site}` }
      : {}
    return p.object === "vlan" ? (
      <VlanPicker {...pickerProps} {...near} allSites />
    ) : (
      <PrefixPicker {...pickerProps} {...near} allSites />
    )
  }
  return (
    <CatalogParameter
      param={p}
      site={p.object === "floorplan" ? site : null}
      help={help}
      value={value}
      onChange={onChange}
      error={error}
    />
  )
}

function CatalogParameter({
  param: p,
  site,
  help,
  value,
  onChange,
  error,
}: {
  param: BlueprintParameter
  /** Only what is at this site. */
  site: string | null
  help: string
  value: string
  onChange: (v: string) => void
  error?: string
}) {
  const endpoint = p.object ? OBJECT_ENDPOINTS[p.object] : undefined
  const rows = useQuery({
    queryKey: ["blueprint-object-options", p.object, site],
    queryFn: () =>
      apiAll<CatalogRow>(`${endpoint}${site ? `&site=${site}` : ""}`),
    enabled: !!endpoint,
    staleTime: 5 * 60_000,
  })
  return (
    <FormCombobox
      label={p.label}
      required
      value={value || null}
      onChange={(v) => onChange(v ?? "")}
      options={(rows.data?.results ?? [])
        .filter((r) => p.object !== "floorplan" || r.kind !== "view")
        .map((r) => ({ value: r.id, label: rowLabel(r) }))}
      placeholder="Choose…"
      hint={help || undefined}
      error={error}
    />
  )
}

function ReviewStep({
  plan,
  conflict,
  choices,
  choose,
  busy,
  filename,
}: {
  plan: BlueprintPlan
  conflict: string | null
  choices: DeployChoices
  choose: (c: DeployChoices) => void
  busy: boolean
  /** The parts CSV's download name. */
  filename: string
}) {
  const problems =
    plan.errors.length + plan.objects.filter((o) => o.errors.length).length
  const picks = plan.objects.filter((o) => o.picked)
  const also = countsText(plan.counts)
  return (
    <div className="space-y-4">
      {conflict && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-md border border-border bg-muted/40 px-3 py-2 text-[13px]"
        >
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-600 dark:text-amber-300" />
          <div>
            <div className="font-medium">{conflict}</div>
            <div className="text-muted-foreground">
              {plan.ok
                ? "Nothing was made. The review below is fresh."
                : "Nothing was made. Fix what the fresh review below names."}
            </div>
          </div>
        </div>
      )}
      <div className="flex items-center gap-2 text-sm">
        <span className="font-medium">Makes</span>
        <span className="text-muted-foreground">
          {plan.summary_text || "nothing new"}
          {also && ` · ${also.toLowerCase()}`}
        </span>
        {problems > 0 && (
          <Badge variant="destructive" className="ml-auto">
            {problems} {problems === 1 ? "problem" : "problems"}
          </Badge>
        )}
      </div>
      {plan.errors.map((e) => (
        <p key={`${e.where}${e.message}`} className="text-sm text-destructive">
          {e.where}: {e.message}
        </p>
      ))}
      {plan.ok && <ChecksCard checks={plan.checks} />}
      {picks.length > 0 && (
        <PicksSection
          picks={picks}
          choices={choices}
          choose={choose}
          busy={busy}
        />
      )}
      <IncludeGroups objects={plan.objects} includes={plan.includes}>
        {(grouped) =>
          groupByKind(grouped).map(([kind, rows]) => (
            <section key={kind} className="space-y-1.5">
              <h3 className="text-[11px] font-medium tracking-[0.06em] whitespace-nowrap text-muted-foreground uppercase">
                {KIND_TITLE[kind] ?? kind} · {rows.length}
              </h3>
              <ul className="divide-y divide-border rounded-lg border border-border">
                {rows.map((o) => {
                  const chosen = choices.adopt.includes(o.where)
                  return (
                    <li key={o.where} className="px-3 py-2 text-[13px]">
                      <div className="flex items-baseline gap-3">
                        <span className="font-medium whitespace-nowrap">
                          {o.name}
                        </span>
                        <DeployRoleBadge role={o.role} />
                        <span className="min-w-0 flex-1 break-words text-muted-foreground">
                          {o.detail.map(([k, v]) => `${k} ${v}`).join(" · ")}
                        </span>
                        {(o.adoptable || chosen) && (
                          <Button
                            variant="outline"
                            size="xs"
                            className="shrink-0 self-center"
                            disabled={busy}
                            onClick={() =>
                              choose(withAdopt(choices, o.where, !chosen))
                            }
                          >
                            {chosen ? "Don't adopt" : "Adopt"}
                          </Button>
                        )}
                      </div>
                      {o.notes.map((n) => (
                        <p
                          key={n}
                          className="mt-0.5 text-[12px] text-muted-foreground"
                        >
                          {n}
                        </p>
                      ))}
                      {o.errors.map((e) => (
                        <p
                          key={e}
                          className="mt-0.5 text-[12px] text-destructive"
                        >
                          {e}
                        </p>
                      ))}
                    </li>
                  )
                })}
              </ul>
            </section>
          ))
        }
      </IncludeGroups>
      {plan.ok && partRows(plan.parts).length > 0 && (
        <PartsCard parts={plan.parts} filename={filename} />
      )}
    </div>
  )
}

/** The values picked for you - next free prefixes, addresses, VIDs - each
 * one editable: type a free value of your own and the review checks it. */
export function PicksSection({
  picks,
  choices,
  choose,
  busy,
}: {
  picks: BlueprintPlanObject[]
  choices: DeployChoices
  choose: (c: DeployChoices) => void
  busy: boolean
}) {
  return (
    <section className="space-y-1.5">
      <h3 className="text-[11px] font-medium tracking-[0.06em] whitespace-nowrap text-muted-foreground uppercase">
        Picked for you · {picks.length}
      </h3>
      <ul className="divide-y divide-border rounded-lg border border-border">
        {picks.map((o) => (
          <PickRow
            // A fresh review starts the field over at its new value.
            key={`${o.where}:${o.picked?.value}`}
            row={o}
            disabled={busy}
            onSet={(v) => choose(withOverride(choices, o.where, v, o.picked))}
          />
        ))}
      </ul>
    </section>
  )
}

function PickRow({
  row,
  disabled,
  onSet,
}: {
  row: BlueprintPlanObject
  disabled: boolean
  onSet: (v: string) => void
}) {
  const picked = row.picked!
  const [draft, setDraft] = useState(picked.value)
  const commit = () => {
    if (draft.trim() !== picked.value) onSet(draft)
  }
  return (
    <li className="flex items-center gap-3 px-3 py-1.5 text-[13px]">
      <span className="w-28 shrink-0 whitespace-nowrap text-muted-foreground">
        {KIND_ONE[row.kind] ?? row.kind}
      </span>
      <Input
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur()
        }}
        disabled={disabled}
        aria-label={`Value for ${row.where}`}
        className="h-7 w-44 font-mono text-[12px]"
      />
      <span className="min-w-0 truncate text-muted-foreground">
        {picked.override
          ? picked.within
            ? `Your value, in ${picked.within}`
            : "Your value"
          : `Next free in ${picked.within}`}
      </span>
      {picked.override && (
        <Button
          variant="ghost"
          size="xs"
          className="ml-auto shrink-0"
          disabled={disabled}
          onClick={() => onSet("")}
        >
          Pick for me
        </Button>
      )}
    </li>
  )
}

function DoneStep({
  result,
  onLeave,
}: {
  result: BlueprintDeployResult
  onLeave: () => void
}) {
  return (
    <div className="space-y-4">
      <div className="flex items-start gap-3 rounded-lg border border-border p-4">
        <CircleCheck className="mt-0.5 size-5 shrink-0 text-emerald-600 dark:text-emerald-400" />
        <div className="space-y-0.5 text-[13px]">
          <div className="font-medium">Made {result.summary_text}</div>
          <div className="text-muted-foreground">
            Change log: “{result.deployment.cause}”
          </div>
        </div>
      </div>
      {groupByKind(result.objects).map(([kind, rows]) => (
        <section key={kind} className="space-y-1.5">
          <h3 className="text-[11px] font-medium tracking-[0.06em] whitespace-nowrap text-muted-foreground uppercase">
            {KIND_TITLE[kind] ?? kind} · {rows.length}
          </h3>
          <div className="flex flex-wrap gap-x-3 gap-y-1 text-[13px]">
            {rows.map((o) => {
              const route = OBJECT_DETAIL_ROUTES[o.object_type]
              return route && o.id ? (
                <Link
                  key={o.id}
                  to={route}
                  params={{ id: o.id }}
                  onClick={onLeave}
                  className="link whitespace-nowrap"
                >
                  {o.name}
                </Link>
              ) : (
                <span key={o.where} className="whitespace-nowrap">
                  {o.name}
                </span>
              )
            })}
          </div>
        </section>
      ))}
    </div>
  )
}
