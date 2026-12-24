import { useMemo, useState } from "react"
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  CompliancePlace,
  CompliancePlaceChoice,
  CompliancePlacesResult,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { RefPills } from "@/components/filter-expression"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

import { invalidateCompliance } from "./compliance-shared"

// "What is what" (#580): which of the tenant's own roles and statuses the rule
// packs mean. A step of the pack's dialog while a ticked rule waits for an
// answer, and a dialog of its own to change it later.

const URL = "/api/compliance/places/"

type Draft = Record<string, CompliancePlaceChoice>

const sameIds = (a: string[], b: string[]) =>
  a.length === b.length && a.every((v) => b.includes(v))

/** What a save sends: the answers that differ from what is kept. A guess the
 * user has been shown is an answer once it is saved. */
export function answers(places: CompliancePlace[], draft: Draft): Draft {
  const out: Draft = {}
  for (const p of places) {
    const d = Object.hasOwn(draft, p.key)
      ? draft[p.key]
      : { ids: p.ids, none: p.state === "none" }
    if (!d.none && d.ids.length === 0) continue
    const kept =
      d.none === (p.state === "none") && (d.none || sameIds(d.ids, p.ids))
    if (kept && !(p.ask && p.state === "guess")) continue
    out[p.key] = d.none ? { ids: [], none: true } : d
  }
  return out
}

/** Whether every place has an answer. */
export const answered = (places: CompliancePlace[], draft: Draft) =>
  places.every((p) => {
    if (!Object.hasOwn(draft, p.key))
      return p.ids.length > 0 || p.state === "none"
    return draft[p.key].none || draft[p.key].ids.length > 0
  })

/** The places, the answers so far, what they would change, and the write.
 * `only`: these places, and an answer for each. */
export function usePlaces({
  only,
  enabled = true,
  onSaved,
}: {
  only?: string[]
  enabled?: boolean
  onSaved: () => void
}) {
  const qc = useQueryClient()
  const [draft, setDraft] = useState<Draft>({})
  const q = useQuery({
    queryKey: ["compliance-places"],
    queryFn: () => api<{ places: CompliancePlace[] }>(URL),
    enabled,
    refetchOnWindowFocus: false,
  })
  const wanted = only?.join(" ")
  const places = useMemo(
    () =>
      (q.data?.places ?? []).filter(
        (p) => !wanted || wanted.split(" ").includes(p.key)
      ),
    [q.data, wanted]
  )
  const send = answers(places, draft)
  const put = (dry_run: boolean) =>
    api<CompliancePlacesResult>(URL, {
      method: "PUT",
      body: JSON.stringify({ places: send, dry_run }),
    })
  const check = useQuery({
    queryKey: ["compliance-places", "check", JSON.stringify(send)],
    queryFn: () => put(true),
    enabled: enabled && Object.keys(send).length > 0,
    placeholderData: keepPreviousData,
  })
  const checked = Object.keys(send).length > 0 ? check.data : undefined
  const save = useMutation({
    mutationFn: () => put(false),
    onSuccess: (d) => {
      const n = d.changes.filter((c) => c.changed).length
      toast.success(
        n ? `Saved. ${n} ${n === 1 ? "rule" : "rules"} changed` : "Saved"
      )
      setDraft({})
      void qc.invalidateQueries({ queryKey: ["compliance-places"] })
      void qc.invalidateQueries({ queryKey: ["compliance-rules"] })
      void qc.invalidateQueries({ queryKey: ["compliance-rule"] })
      invalidateCompliance(qc)
      onSaved()
    },
    onError: (e) => apiErrorToast(e),
  })
  const clash = Object.keys(checked?.clashes ?? {}).length > 0
  return {
    q,
    places,
    draft,
    set: (key: string, choice: CompliancePlaceChoice) =>
      setDraft((d) => ({ ...d, [key]: choice })),
    reset: () => setDraft({}),
    result: checked,
    submit: (
      <Button
        writes="PUT /api/compliance/places/"
        disabled={
          save.isPending ||
          clash ||
          Object.keys(send).length === 0 ||
          (!!only && !answered(places, draft))
        }
        onClick={() => save.mutate()}
      >
        {save.isPending ? "Saving…" : "Save"}
      </Button>
    ),
  }
}

export function PlacesForm({ state }: { state: ReturnType<typeof usePlaces> }) {
  const { q, places, draft, set, result } = state
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data) return <Loading />
  const changes = result?.changes ?? []
  return (
    <div className="min-w-0 space-y-4 px-0.5">
      <div className="divide-y divide-border rounded-lg border border-border">
        {places.map((p) => (
          <PlaceRow
            key={p.key}
            place={p}
            choice={
              Object.hasOwn(draft, p.key)
                ? draft[p.key]
                : { ids: p.ids, none: p.state === "none" }
            }
            // Counted for what is chosen now; the saved count until then.
            count={
              result?.places.find((x) => x.key === p.key)?.count ?? p.count
            }
            clash={result?.clashes[p.key]}
            onChange={(c) => set(p.key, c)}
          />
        ))}
      </div>
      {changes.length > 0 && (
        <div className="text-xs">
          <p className="font-medium">Rules that use this</p>
          <ul className="mt-1 space-y-0.5 text-muted-foreground">
            {changes.map((c) => (
              <li key={c.id}>
                <span className="text-foreground">{c.name}</span>{" "}
                {c.reason
                  ? "stays as it is. Delete it if you don't need it."
                  : c.changed
                    ? "changes with it"
                    : "stays as it is"}
                {c.kept.length > 0 &&
                  `. You edited ${c.kept.join(" and ")}, so that stays`}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

const COUNTED = {
  device: ["device", "devices"],
  address: ["address", "addresses"],
}

function PlaceRow({
  place: p,
  choice,
  count,
  clash,
  onChange,
}: {
  place: CompliancePlace
  choice: CompliancePlaceChoice
  count: CompliancePlace["count"]
  clash?: string
  onChange: (next: CompliancePlaceChoice) => void
}) {
  const guess =
    p.ask &&
    p.state === "guess" &&
    !choice.none &&
    choice.ids.length > 0 &&
    sameIds(choice.ids, p.ids)
  return (
    <div className="grid gap-x-6 gap-y-2 p-3 sm:grid-cols-[15rem_1fr]">
      <div>
        <p className="text-sm font-medium">{p.name}</p>
        <p className="text-xs text-muted-foreground">{p.about}</p>
      </div>
      <div className="min-w-0 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          {!choice.none && (
            <RefPills
              source={p.ref}
              values={choice.ids}
              onChange={(ids) => onChange({ ids, none: false })}
              refs={p.refs}
            />
          )}
          {guess && <Badge variant="outline">Guessed by name</Badge>}
          {count && !choice.none && choice.ids.length > 0 && (
            <span className="num text-xs text-muted-foreground">
              {count.n.toLocaleString()}{" "}
              {COUNTED[count.of][count.n === 1 ? 0 : 1]}
            </span>
          )}
        </div>
        {clash && <p className="text-xs text-destructive">{clash}</p>}
        {p.can_lack && (
          <label className="flex w-fit cursor-pointer items-center gap-2 text-xs text-muted-foreground">
            <Checkbox
              checked={choice.none}
              onCheckedChange={(on) =>
                onChange({ ids: on ? [] : p.ids, none: on === true })
              }
            />
            I don't have this
          </label>
        )}
      </div>
    </div>
  )
}

export const WHAT_IS_WHAT =
  "Everyone names roles in their own way. Say what yours are, once for all rule packs."

/** The Rules tab's button, to change an answer later. */
export function WhatIsWhatButton() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
        What is what
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent size="3xl">
          <WhatIsWhatBody onDone={() => setOpen(false)} />
        </DialogContent>
      </Dialog>
    </>
  )
}

function WhatIsWhatBody({ onDone }: { onDone: () => void }) {
  const state = usePlaces({ onSaved: onDone })
  return (
    <>
      <DialogHeader>
        <DialogTitle>What is what</DialogTitle>
        <DialogDescription>{WHAT_IS_WHAT}</DialogDescription>
      </DialogHeader>
      <div className="max-h-[65vh] min-w-0 overflow-y-auto">
        <PlacesForm state={state} />
      </div>
      <DialogFooter>
        <Button variant="outline" onClick={onDone}>
          Close
        </Button>
        {state.submit}
      </DialogFooter>
    </>
  )
}
