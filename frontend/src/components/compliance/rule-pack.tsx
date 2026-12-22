import { useMemo, useState } from "react"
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
import { Badge } from "@/components/ui/badge"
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

/** The pack a new tenant is offered. */
export const DATA_QUALITY = "data-quality"

const n = (count: number, one: string) =>
  `${count.toLocaleString()} ${one}${count === 1 ? "" : "s"}`

export const canPick = (r: CompliancePackRule) =>
  r.state !== "added" && !r.error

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

/** The packs, for the Rules tab's button. */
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
  const label = applyLabel(picked.size, updates)
  return {
    q,
    rules,
    picked,
    setTicked,
    mayAdd,
    updates,
    save,
    submit: (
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
  const { q, rules, picked, setTicked, mayAdd } = pack
  const columns = useMemo(
    () =>
      packRuleColumns({
        picked,
        canPick: (r) => mayAdd && canPick(r),
        pickable: mayAdd ? (rules ?? []).filter(canPick) : [],
        onPick: setTicked,
      }),
    [picked, rules, mayAdd, setTicked]
  )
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
        <CardTitle>Start with these rules</CardTitle>
        <CardDescription>
          Counted on your inventory. Nothing is added until you choose.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <RulePackTable pack={pack} />
      </CardContent>
      <CardFooter className="justify-end gap-2">
        <Button variant="outline" asChild>
          <Link to="/compliance-rules/new">Build your own</Link>
        </Button>
        {pack.submit}
      </CardFooter>
    </Card>
  )
}

/** The Rules tab's button: the pack's rules, with a count when the pack has
 * something new. */
export function RulePackButton() {
  const [open, setOpen] = useState(false)
  const packs = useRulePacks()
  const pack = packs.data?.packs.find((p) => p.key === DATA_QUALITY)
  if (!pack) return null
  return (
    <>
      <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
        Rule pack
        {pack.updates > 0 && (
          <Badge variant="secondary">{n(pack.updates, "update")}</Badge>
        )}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent size="5xl">
          <RulePackDialogBody
            title={pack.name}
            description={pack.description}
            onDone={() => setOpen(false)}
          />
        </DialogContent>
      </Dialog>
    </>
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
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription>{description}</DialogDescription>
      </DialogHeader>
      <div className="max-h-[65vh] min-w-0 overflow-y-auto">
        <RulePackTable pack={pack} />
      </div>
      <DialogFooter>
        <Button variant="outline" onClick={onDone}>
          Close
        </Button>
        {pack.submit}
      </DialogFooter>
    </>
  )
}
