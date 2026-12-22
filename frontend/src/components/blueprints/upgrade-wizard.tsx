import { useEffect, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { AlertTriangle, ClipboardList, SlidersHorizontal } from "lucide-react"
import type { LucideIcon } from "lucide-react"
import { toast } from "sonner"

import { ApiError, api } from "@/lib/api"
import type {
  BlueprintParameter,
  BlueprintUpgradeConflict,
  BlueprintUpgradePlan,
  BlueprintUpgradeRow,
  BlueprintUpgradeState,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { WizardSteps } from "@/components/wizard-steps"
import { FormCheckbox } from "@/components/forms"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/ui/dialog"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { KIND_ONE } from "@/components/blueprints/kinds"
import {
  ChecksCard,
  PartsCard,
  partRows,
  warningLines,
} from "@/components/blueprints/parts-card"
import { DeployRoleBadge } from "@/components/blueprints/deploy-role"
import {
  PicksSection,
  SettingsStep,
  initialValues,
  valuesToSend,
  withAdopt,
} from "@/components/blueprints/deploy-wizard"
import type { DeployChoices } from "@/components/blueprints/deploy-wizard"
import { askPlanDetails } from "@/components/planning/plan-details-store"

// Upgrade a deployment to a newer version of its blueprint
// (docs/features/blueprints.md#upgrading-a-deployment): new settings, then a
// review of every row - new, changed, conflicts, gone, same - and apply or
// stage. Every default is the safe one: a hand edit is kept, nothing gone
// is deleted, until a row is ticked.

export type UpgradeStep = "settings" | "review"

const META: Record<
  UpgradeStep,
  { label: string; title: string; icon: LucideIcon }
> = {
  settings: {
    label: "Settings",
    title: "New settings",
    icon: SlidersHorizontal,
  },
  review: { label: "Review", title: "Review", icon: ClipboardList },
}

/** The review's choices: picks typed over, clashes adopted, conflicts to
 * overwrite and gone rows to delete. All empty to begin with. */
export interface UpgradeChoices extends DeployChoices {
  overwrite: string[]
  remove: string[]
}

export const NO_UPGRADE_CHOICES: UpgradeChoices = {
  overrides: {},
  adopt: [],
  overwrite: [],
  remove: [],
}

/** The steps to walk: Settings only when the new version asks for one. */
export function upgradeSteps(
  plan: Pick<BlueprintUpgradePlan, "parameters"> | null
): UpgradeStep[] {
  return plan && plan.parameters.length > 0
    ? ["settings", "review"]
    : ["review"]
}

/** The settings form: a kept value where there is one, else the default. */
export function upgradeInitialValues(
  params: BlueprintParameter[],
  kept: Record<string, unknown>
): Record<string, string | boolean> {
  const out = initialValues(params)
  for (const p of params) {
    const v = kept[p.name]
    if (v === undefined || v === null) continue
    out[p.name] = p.type === "boolean" ? v === true : String(v)
  }
  return out
}

/** A list of keys with one ticked or unticked. */
export function withTick(list: string[], key: string, on: boolean): string[] {
  const rest = list.filter((k) => k !== key)
  return on ? [...rest, key] : rest
}

const ORDER: BlueprintUpgradeState[] = [
  "new",
  "changed",
  "conflict",
  "gone",
  "same",
]

const TITLE: Record<BlueprintUpgradeState, string> = {
  new: "New",
  changed: "Changed",
  conflict: "Conflicts",
  gone: "Gone from the blueprint",
  same: "Same",
}

/** The rows by state, in review order, empty groups left out. */
export function upgradeGroups(
  rows: BlueprintUpgradeRow[]
): [BlueprintUpgradeState, BlueprintUpgradeRow[]][] {
  return ORDER.map(
    (s) =>
      [s, rows.filter((r) => r.state === s)] as [
        BlueprintUpgradeState,
        BlueprintUpgradeRow[],
      ]
  ).filter(([, list]) => list.length > 0)
}

/** What applying will delete: the gone rows ticked and allowed. */
export function removals(plan: BlueprintUpgradePlan | null): string[] {
  return (plan?.rows ?? [])
    .filter((r) => r.state === "gone" && r.remove)
    .map((r) => r.name)
}

export interface UpgradeWizardProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  deploymentId: string
  /** What the header names: "Branch at Amsterdam". */
  label: string
}

export function UpgradeDeploymentWizard(props: UpgradeWizardProps) {
  // Mounted only while open, so every opening starts clean.
  return (
    <Dialog open={props.open} onOpenChange={props.onOpenChange}>
      {props.open && <WizardBody {...props} />}
    </Dialog>
  )
}

function WizardBody({ onOpenChange, deploymentId, label }: UpgradeWizardProps) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const canStage = canDo("plannedchange", "add")
  const [step, setStep] = useState<UpgradeStep>("review")
  const [plan, setPlan] = useState<BlueprintUpgradePlan | null>(null)
  const [params, setParams] = useState<BlueprintParameter[]>([])
  const [values, setValues] = useState<Record<string, string | boolean>>({})
  const [choices, setChoices] = useState<UpgradeChoices>(NO_UPGRADE_CHOICES)
  const [conflict, setConflict] = useState<string | null>(null)
  const [confirming, setConfirming] = useState(false)

  const body = (c: UpgradeChoices, v = values) => ({
    values: valuesToSend(v),
    ...c,
  })
  const url = `/api/blueprint-deployments/${deploymentId}`

  const review = useMutation({
    mutationFn: (args: {
      c: UpgradeChoices
      v?: Record<string, string | boolean>
    }) =>
      api<BlueprintUpgradePlan>(`${url}/upgrade-plan/`, {
        method: "POST",
        body: JSON.stringify(body(args.c, args.v)),
      }),
    onSuccess: (p, args) => {
      setPlan(p)
      // The first look decides whether there are settings to ask for.
      if (!args.v && p.parameters.length > 0 && params.length === 0) {
        setParams(p.parameters)
        setValues(upgradeInitialValues(p.parameters, p.values))
        setStep("settings")
        return
      }
      const refused = Object.keys(p.value_errors).length > 0
      if (refused) {
        // A kept setting the new version refuses is asked for too.
        setParams(p.parameters)
        setValues((prev) => ({
          ...upgradeInitialValues(p.parameters, p.values),
          ...prev,
        }))
        setStep("settings")
      } else setStep("review")
    },
    onError: (err) => apiErrorToast(err),
  })

  // The first review, with no new settings given: it names them.
  useEffect(() => {
    review.mutate({ c: NO_UPGRADE_CHOICES })
  }, [])

  const onConflict = (err: unknown) => {
    if (err instanceof ApiError && err.status === 409) {
      const b = err.body as BlueprintUpgradeConflict
      setPlan(b.plan)
      setConflict(b.reason)
      return
    }
    apiErrorToast(err)
  }

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["blueprint-deployment", deploymentId] })
    qc.invalidateQueries({ queryKey: ["blueprint-deployments"] })
    qc.invalidateQueries({ queryKey: ["blueprint-drift"] })
  }

  const apply = useMutation({
    mutationFn: () =>
      api<BlueprintUpgradePlan>(`${url}/upgrade/`, {
        method: "POST",
        body: JSON.stringify({ ...body(choices), token: plan?.token ?? "" }),
      }),
    onSuccess: (r) => {
      toast.success(`Upgraded to v${r.to_version}`)
      invalidate()
      onOpenChange(false)
    },
    onError: onConflict,
  })

  const stage = useMutation({
    mutationFn: async () => {
      const details = await askPlanDetails({})
      if (!details) return null
      return api<{ planned_change: { id: string } }>(`${url}/stage-upgrade/`, {
        method: "POST",
        body: JSON.stringify({
          ...body(choices),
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
      toast.success("Planned - nothing changed yet")
      invalidate()
      qc.invalidateQueries({ queryKey: ["planned"] })
      qc.invalidateQueries({ queryKey: ["planning-tasks"] })
      onOpenChange(false)
    },
    onError: onConflict,
  })

  const busy = review.isPending || apply.isPending || stage.isPending
  const steps = upgradeSteps({ parameters: params })
  const index = steps.indexOf(step)
  const choose = (c: UpgradeChoices) => {
    setConflict(null)
    setChoices(c)
    review.mutate({ c, v: values })
  }
  const warnings = plan?.ok ? warningLines(plan.checks) : []
  const deleting = removals(plan)
  const version = plan ? `v${plan.from_version} → v${plan.to_version}` : ""

  return (
    <DialogContent
      size="4xl"
      onInteractOutside={(e) => e.preventDefault()}
      className="h-[min(40rem,calc(100dvh-2rem))] w-[min(60rem,calc(100vw-2rem))] gap-0 overflow-hidden p-0"
    >
      <div className="grid h-full min-h-0 grid-cols-[13rem_minmax(0,1fr)]">
        <aside className="flex min-h-0 flex-col border-r border-border bg-muted/40 p-5">
          <p className="text-sm font-semibold whitespace-nowrap">
            Upgrade deployment
          </p>
          <p className="mt-0.5 truncate text-[12px] text-muted-foreground">
            {label}
          </p>
          {version && (
            <p className="text-[12px] whitespace-nowrap text-muted-foreground">
              {version}
            </p>
          )}
          <WizardSteps
            className="mt-6"
            label="Upgrade steps"
            steps={steps.map((s) => ({ key: s, ...META[s] }))}
            index={index}
            onGo={(i) => {
              setConflict(null)
              setStep(steps[i])
            }}
            disabled={busy}
          />
        </aside>
        <div className="flex min-h-0 min-w-0 flex-col">
          <header className="space-y-1 px-6 pt-6 pr-12">
            <DialogTitle className="text-base font-semibold">
              {META[step].title}
            </DialogTitle>
            <DialogDescription className="text-sm">
              {step === "settings"
                ? "Defaults are filled in. The other settings are kept."
                : "Nothing changes until you apply."}
            </DialogDescription>
          </header>
          <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
            {!plan && review.isError ? (
              <QueryError error={review.error} />
            ) : !plan ? (
              <Loading />
            ) : step === "settings" ? (
              <SettingsStep
                site={null}
                params={params}
                values={values}
                setValues={setValues}
                errors={plan.value_errors}
              />
            ) : (
              <UpgradeReview
                plan={plan}
                conflict={conflict}
                choices={choices}
                choose={choose}
                busy={busy}
              />
            )}
          </div>
          <footer className="flex items-center gap-2 border-t border-border px-6 py-3">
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
                  onClick={() => {
                    setConflict(null)
                    setStep(steps[index - 1])
                  }}
                >
                  Back
                </Button>
              )}
              {step === "settings" ? (
                <Button
                  writes="POST /api/blueprint-deployments/{}/upgrade-plan/"
                  size="sm"
                  disabled={busy || !plan}
                  onClick={() => {
                    setConflict(null)
                    setChoices(NO_UPGRADE_CHOICES)
                    review.mutate({ c: NO_UPGRADE_CHOICES, v: values })
                  }}
                >
                  {review.isPending ? "Checking…" : "Review"}
                </Button>
              ) : (
                <>
                  <Button
                    writes="POST /api/blueprint-deployments/{}/upgrade-plan/"
                    variant="outline"
                    size="sm"
                    disabled={busy || !plan}
                    onClick={() => {
                      setConflict(null)
                      review.mutate({ c: choices, v: values })
                    }}
                  >
                    {review.isPending ? "Checking…" : "Check again"}
                  </Button>
                  {canStage && (
                    <Button
                      writes="POST /api/blueprint-deployments/{}/stage-upgrade/"
                      variant="outline"
                      size="sm"
                      disabled={!plan?.ok || busy}
                      onClick={() => stage.mutate()}
                    >
                      {stage.isPending ? "Planning…" : "Stage as planned"}
                    </Button>
                  )}
                  <Button
                    writes="POST /api/blueprint-deployments/{}/upgrade/"
                    size="sm"
                    disabled={!plan?.ok || busy}
                    onClick={() =>
                      warnings.length > 0 || deleting.length > 0
                        ? setConfirming(true)
                        : apply.mutate()
                    }
                  >
                    {apply.isPending ? "Applying…" : "Apply"}
                  </Button>
                  <ConfirmDialog
                    writes="POST /api/blueprint-deployments/{}/upgrade/"
                    open={confirming}
                    onOpenChange={setConfirming}
                    title={
                      deleting.length > 0
                        ? `Delete ${deleting.length} ${deleting.length === 1 ? "object" : "objects"}?`
                        : "Apply with warnings?"
                    }
                    confirmLabel="Apply"
                    pendingLabel="Applying…"
                    destructive={deleting.length > 0}
                    onConfirm={() => {
                      setConfirming(false)
                      apply.mutate()
                    }}
                  >
                    <ul className="space-y-1 text-sm">
                      {deleting.map((n) => (
                        <li key={`d-${n}`}>Delete {n}</li>
                      ))}
                      {warnings.map((w) => (
                        <li key={w}>{w}</li>
                      ))}
                    </ul>
                  </ConfirmDialog>
                </>
              )}
            </div>
          </footer>
        </div>
      </div>
    </DialogContent>
  )
}

function UpgradeReview({
  plan,
  conflict,
  choices,
  choose,
  busy,
}: {
  plan: BlueprintUpgradePlan
  conflict: string | null
  choices: UpgradeChoices
  choose: (c: UpgradeChoices) => void
  busy: boolean
}) {
  const problems =
    plan.errors.length + plan.rows.filter((r) => r.errors.length).length
  const picks = plan.rows.filter((r) => r.state === "new" && r.picked)
  const counts = ORDER.filter((s) => s !== "same" && plan.counts[s])
    .map((s) => `${plan.counts[s]} ${TITLE[s].toLowerCase()}`)
    .join(" · ")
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
              Nothing was changed. The review below is fresh.
            </div>
          </div>
        </div>
      )}
      <div className="flex items-center gap-2 text-sm">
        <span className="font-medium whitespace-nowrap">
          v{plan.from_version} → v{plan.to_version}
        </span>
        <span className="text-muted-foreground">
          {plan.problem || counts || "Nothing changes"}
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
      {plan.ok && partRows(plan.parts).length > 0 && (
        <PartsCard parts={plan.parts} filename="upgrade-parts" />
      )}
      {picks.length > 0 && (
        <PicksSection
          picks={picks}
          choices={choices}
          choose={(c) => choose({ ...choices, ...c })}
          busy={busy}
        />
      )}
      {upgradeGroups(plan.rows).map(([state, rows]) =>
        state === "same" ? (
          <details key={state} className="space-y-1.5">
            <summary className="cursor-pointer text-[11px] font-medium tracking-[0.06em] whitespace-nowrap text-muted-foreground uppercase">
              {TITLE[state]} · {rows.length}
            </summary>
            <RowList
              rows={rows}
              choices={choices}
              choose={choose}
              busy={busy}
            />
          </details>
        ) : (
          <section key={state} className="space-y-1.5">
            <h3 className="text-[11px] font-medium tracking-[0.06em] whitespace-nowrap text-muted-foreground uppercase">
              {TITLE[state]} · {rows.length}
            </h3>
            <RowList
              rows={rows}
              choices={choices}
              choose={choose}
              busy={busy}
            />
          </section>
        )
      )}
      {plan.others.length > 0 && (
        <section className="space-y-1.5">
          <h3 className="text-[11px] font-medium tracking-[0.06em] whitespace-nowrap text-muted-foreground uppercase">
            Existing objects · {plan.others.length}
          </h3>
          <ul className="divide-y divide-border rounded-lg border border-border">
            {plan.others.map((o) => (
              <li key={o.where} className="px-3 py-2 text-[13px]">
                <div className="flex items-baseline gap-3">
                  <span className="font-medium whitespace-nowrap">
                    {o.name}
                  </span>
                  <DeployRoleBadge role={o.role} />
                </div>
                {o.notes.map((n) => (
                  <p
                    key={n}
                    className="mt-0.5 text-[12px] text-muted-foreground"
                  >
                    {n}
                  </p>
                ))}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}

function RowList({
  rows,
  choices,
  choose,
  busy,
}: {
  rows: BlueprintUpgradeRow[]
  choices: UpgradeChoices
  choose: (c: UpgradeChoices) => void
  busy: boolean
}) {
  return (
    <ul className="divide-y divide-border rounded-lg border border-border">
      {rows.map((r) => (
        <UpgradeRowItem
          key={r.key}
          row={r}
          choices={choices}
          choose={choose}
          busy={busy}
        />
      ))}
    </ul>
  )
}

function UpgradeRowItem({
  row: r,
  choices,
  choose,
  busy,
}: {
  row: BlueprintUpgradeRow
  choices: UpgradeChoices
  choose: (c: UpgradeChoices) => void
  busy: boolean
}) {
  const adopted = choices.adopt.includes(r.where)
  return (
    <li className="space-y-0.5 px-3 py-2 text-[13px]">
      <div className="flex items-baseline gap-3">
        <span className="w-20 shrink-0 whitespace-nowrap text-muted-foreground">
          {KIND_ONE[r.kind] ?? r.kind}
        </span>
        <span className="font-medium whitespace-nowrap">{r.name}</span>
        {r.include && (
          <span className="font-mono text-[12px] whitespace-nowrap text-muted-foreground">
            {r.include}
          </span>
        )}
        {r.state === "new" && r.role === "adopted" && (
          <DeployRoleBadge role="adopted" />
        )}
        {r.match && (
          <Badge variant="secondary">
            {r.match === "name" ? "By name" : "By position"}
          </Badge>
        )}
        <span className="min-w-0 flex-1 break-words text-muted-foreground">
          {r.detail.map(([k, v]) => `${k} ${v}`).join(" · ")}
        </span>
        {r.state === "new" && (r.adoptable || adopted) && (
          <Button
            variant="outline"
            size="xs"
            className="shrink-0 self-center"
            disabled={busy}
            onClick={() =>
              choose({ ...choices, ...withAdopt(choices, r.where, !adopted) })
            }
          >
            {adopted ? "Don't adopt" : "Adopt"}
          </Button>
        )}
      </div>
      {r.fields.map((f) => (
        <p key={f.field} className="text-[12px]">
          <span className="mr-1.5 text-muted-foreground">{f.label}</span>
          {f.from ? (
            <span className="line-through">{f.from}</span>
          ) : (
            <span className="text-muted-foreground">empty</span>
          )}{" "}
          → {f.to || <span className="text-muted-foreground">empty</span>}
        </p>
      ))}
      {r.conflicts.map((f) => (
        <p key={f.field} className="text-[12px]">
          <span className="text-muted-foreground">{f.label}</span> edited by
          hand to <span className="font-medium">{f.from || "-"}</span>; was{" "}
          {f.was || "-"}, now {f.to || "-"}
        </p>
      ))}
      {r.state === "conflict" && (
        <FormCheckbox
          label="Overwrite the hand edit"
          checked={choices.overwrite.includes(r.key)}
          disabled={busy}
          onChange={(on: boolean) =>
            choose({
              ...choices,
              overwrite: withTick(choices.overwrite, r.key, on),
            })
          }
        />
      )}
      {r.state === "gone" && r.removable && (
        <FormCheckbox
          label="Delete it"
          checked={choices.remove.includes(r.key)}
          disabled={busy}
          onChange={(on: boolean) =>
            choose({ ...choices, remove: withTick(choices.remove, r.key, on) })
          }
        />
      )}
      {r.state === "gone" && !r.removable && !r.deleted && (
        <p className="text-[12px] text-muted-foreground">Kept.</p>
      )}
      {[...(r.reasons ?? []), ...r.notes].map((n) => (
        <p key={n} className="text-[12px] text-muted-foreground">
          {n}
        </p>
      ))}
      {r.errors.map((e) => (
        <p key={e} className="text-[12px] text-destructive">
          {e}
        </p>
      ))}
    </li>
  )
}
