import { useCallback, useMemo, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  CompliancePack,
  CompliancePackMini,
  CompliancePackRule,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { DataTable } from "@/components/data-table"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { packRuleColumns } from "@/components/columns/compliance-columns"

import { invalidateCompliance } from "./compliance-shared"
import { PlacesForm, WHAT_IS_WHAT, usePlaces } from "./what-is-what"

/** The pack a new tenant is offered. */
export const DATA_QUALITY = "data-quality"

const n = (count: number, one: string) =>
  `${count.toLocaleString()} ${one}${count === 1 ? "" : "s"}`

export const canPick = (r: CompliancePackRule) =>
  r.state !== "added" && (!r.error || !!r.needs?.length)

/** What the user has to say before the ticked rules can be added. */
export const openPlaces = (
  rules: CompliancePackRule[],
  picked: Set<string>
) => [
  ...new Set(
    rules.filter((r) => picked.has(r.key)).flatMap((r) => r.needs ?? [])
  ),
]

/** What is ticked when a pack opens: what the tenant has not decided on. */
export const defaultPicks = (rules: CompliancePackRule[]) =>
  new Set(
    rules
      .filter((r) => r.state === "new" && r.suggested !== false && canPick(r))
      .map((r) => r.key)
  )

/** The button's words: "Add 14 rules", "Update 2 rules", "Add 1, update 2". */
export function applyLabel(add: number, update: number): string {
  if (add && update) return `Add ${add}, update ${update}`
  if (update) return `Update ${n(update, "rule")}`
  if (!add) return "Add rules"
  return `Add ${n(add, "rule")}`
}

/** The packs, with how many of their rules have something new. */
export function useRulePacks(enabled = true) {
  return useQuery({
    queryKey: ["compliance-packs"],
    queryFn: () =>
      api<{ packs: CompliancePackMini[] }>("/api/compliance/packs/"),
    enabled,
    staleTime: 60_000,
  })
}

/** One pack with its counts, what is ticked, and the write. */
function useRulePack(key: string, onDone?: () => void) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const mayAdd = canDo("compliancerule", "add")
  const mayChange = canDo("compliancerule", "change")
  const q = useQuery({
    queryKey: ["compliance-pack", key],
    queryFn: () => api<CompliancePack>(`/api/compliance/packs/${key}/`),
    refetchOnWindowFocus: false,
  })
  const rules = q.data?.rules
  // Null until someone ticks: the defaults follow the data.
  const [ticked, setTicked] = useState<Set<string> | null>(null)
  const picked = useMemo(
    () => (mayAdd ? (ticked ?? defaultPicks(rules ?? [])) : new Set<string>()),
    [ticked, rules, mayAdd]
  )
  const updates = mayChange ? (rules ?? []).filter((r) => r.update).length : 0

  const save = useMutation({
    mutationFn: () =>
      api<{ added: number; updated: number; kept: number }>(
        `/api/compliance/packs/${key}/`,
        {
          method: "POST",
          body: JSON.stringify({ add: [...picked], update: updates > 0 }),
        }
      ),
    onSuccess: (d) => {
      const did = [
        d.added && `Added ${n(d.added, "rule")}`,
        d.updated && `Updated ${n(d.updated, "rule")}`,
        d.kept && `Kept ${n(d.kept, "edit")}`,
      ].filter(Boolean)
      toast.success(did.join(" · ") || "Nothing to change")
      void qc.invalidateQueries({ queryKey: ["compliance-rules"] })
      void qc.invalidateQueries({ queryKey: ["compliance-rule"] })
      void qc.invalidateQueries({ queryKey: ["setup-checklist"] })
      invalidateCompliance(qc)
      setTicked(null)
      onDone?.()
    },
    onError: (e) => apiErrorToast(e),
  })
  // The step "What is what", for these places. Null: the list of rules.
  const [step, setStep] = useState<string[] | null>(null)
  const needs = openPlaces(rules ?? [], picked)
  const places = usePlaces({
    only: step ?? [],
    enabled: step !== null,
    onSaved: () => setStep(null),
  })
  const leave = () => {
    places.reset()
    setStep(null)
  }
  /** The step for one rule, which is ticked with it. */
  const choose = useCallback(
    (r: CompliancePackRule) => {
      if (r.needs?.length) setTicked(new Set([...picked, r.key]))
      setStep(r.places ?? [])
    },
    [picked]
  )
  const label = needs.length ? "Next" : applyLabel(picked.size, updates)
  return {
    q,
    rules,
    picked,
    setTicked,
    mayAdd,
    updates,
    save,
    places: step === null ? null : places,
    choose,
    submit: step ? (
      <>
        <Button variant="outline" onClick={leave}>
          Back
        </Button>
        {places.submit}
      </>
    ) : needs.length ? (
      <Button onClick={() => setStep(needs)}>{label}</Button>
    ) : (
      <Button
        writes="POST /api/compliance/packs/{}/"
        disabled={save.isPending || (!picked.size && !updates)}
        onClick={() => save.mutate()}
      >
        {save.isPending ? "Saving…" : label}
      </Button>
    ),
  }
}

function RulePackTable({ pack }: { pack: ReturnType<typeof useRulePack> }) {
  const { q, rules, picked, setTicked, mayAdd, choose } = pack
  const columns = useMemo(
    () =>
      packRuleColumns({
        picked,
        canPick: (r) => mayAdd && canPick(r),
        pickable: mayAdd ? (rules ?? []).filter(canPick) : [],
        onPick: setTicked,
        onChoose: mayAdd ? choose : undefined,
      }),
    [picked, rules, mayAdd, setTicked, choose]
  )
  if (pack.places) return <PlacesForm state={pack.places} />
  if (q.isError) return <QueryError error={q.error} />
  if (!rules) return <Loading />
  return (
    <DataTable<CompliancePackRule>
      data={rules}
      columns={columns}
      flexColumn="result"
      embedded
      unpaged
      pinnable={false}
    />
  )
}

/** The Compliance page of a tenant with no rules: the pack, tried on its own
 * inventory. */
export function RulePackStart() {
  const pack = useRulePack(DATA_QUALITY)
  return (
    <Card className="mx-auto max-w-5xl">
      <CardHeader>
        <CardTitle>
          {pack.places ? "What is what" : "Start with these rules"}
        </CardTitle>
        <CardDescription>
          {pack.places
            ? WHAT_IS_WHAT
            : "Counted on your inventory. Nothing is added until you choose."}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <RulePackTable pack={pack} />
      </CardContent>
      <CardFooter className="justify-end gap-2">
        {!pack.places && (
          <Button variant="outline" asChild>
            <Link to="/compliance-rules/new">Build your own</Link>
          </Button>
        )}
        {pack.submit}
      </CardFooter>
    </Card>
  )
}

/** The pack's rules, to add from or to update. */
export function RulePackDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (o: boolean) => void
}) {
  const packs = useRulePacks(open)
  const pack = packs.data?.packs.find((p) => p.key === DATA_QUALITY)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="5xl">
        {pack ? (
          <RulePackDialogBody
            title={pack.name}
            description={pack.description}
            onDone={() => onOpenChange(false)}
          />
        ) : (
          <>
            <DialogHeader>
              <DialogTitle>Rule pack</DialogTitle>
              <DialogDescription className="sr-only">
                Checks to add
              </DialogDescription>
            </DialogHeader>
            {packs.isError ? <QueryError error={packs.error} /> : <Loading />}
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}

function RulePackDialogBody({
  title,
  description,
  onDone,
}: {
  title: string
  description: string
  onDone: () => void
}) {
  const pack = useRulePack(DATA_QUALITY, onDone)
  return (
    <>
      <DialogHeader>
        <DialogTitle>{pack.places ? "What is what" : title}</DialogTitle>
        <DialogDescription>
          {pack.places ? WHAT_IS_WHAT : description}
        </DialogDescription>
      </DialogHeader>
      <div className="max-h-[65vh] min-w-0 overflow-y-auto">
        <RulePackTable pack={pack} />
      </div>
      <DialogFooter>
        {!pack.places && (
          <Button variant="outline" onClick={onDone}>
            Close
          </Button>
        )}
        {pack.submit}
      </DialogFooter>
    </>
  )
}
