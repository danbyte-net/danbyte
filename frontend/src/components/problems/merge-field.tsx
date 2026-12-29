import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"

import { api } from "@/lib/api"
import type { BackgroundRun, ChangeSet, ChangeSetChanges } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { followRun } from "@/lib/follow-run"
import type { ProblemSet } from "@/lib/problems"
import { useMe } from "@/lib/use-me"
import { usePlannedTime } from "@/components/change-sets/approvals"
import { countsText } from "@/components/change-sets/parts"
import { Field } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import { Combobox } from "@/components/ui/combobox"
import { NoFieldControl } from "@/components/ui/field-control"
import { SetLink } from "./change-sets"

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`

/** What the set is waiting for, or that it can go live: as its own page
 * decides, in the words of the merge. */
export function standing(
  data: ChangeSetChanges,
  planned: string
): { ready: boolean; review?: boolean; says: string } {
  const { review, approval, hidden, changes } = data
  const no = (says: string) => ({ ready: false, says })
  if (hidden)
    return no(`${hidden} more you can't see, so you can't merge this set.`)
  if (!changes.length) return no("No changes yet.")
  if (data.run) return no("It is being reviewed.")
  if (!review || review.stale)
    return {
      ...no(data.outdated ? "Changed since the review." : "Not reviewed yet."),
      review: true,
    }
  if (!review.ok) {
    const n = review.counts.problems
    return no(
      n ? `${plural(n, "change")} can't go live.` : review.errors.join(" ")
    )
  }
  if (approval.required && !approval.met)
    return no("A second person must approve this change set first.")
  if (review.rules?.blocked)
    return no("A rule that blocks merging would newly fail.")
  if (approval.outside) return no(`It is approved for ${planned}.`)
  const failing = review.rules?.failing.length ?? 0
  return {
    ready: true,
    says: failing ? `${plural(failing, "rule")} would newly fail.` : "",
  }
}

export function useStanding(id: string | null) {
  const set = useQuery({
    queryKey: ["change-set", id],
    queryFn: () => api<ChangeSet>(`/api/change-sets/${id}/`),
    enabled: !!id,
  })
  const changes = useQuery({
    queryKey: ["change-set", id, "changes"],
    queryFn: () => api<ChangeSetChanges>(`/api/change-sets/${id}/changes/`),
    enabled: !!id,
  })
  return {
    set: set.data,
    data: changes.data,
    error: set.error ?? changes.error,
  }
}

/** The change set that goes live when the problem is solved. */
export function MergeField({
  sets,
  value,
  onChange,
  disabled,
}: {
  sets: ProblemSet[]
  value: string
  onChange: (id: string) => void
  disabled: boolean
}) {
  const { set, data, error } = useStanding(value)
  return (
    <Field
      label="Change set"
      hint="Merging changes what Danbyte has recorded, not the devices."
      group
    >
      <div className="grid gap-1.5 text-[13px]">
        <NoFieldControl>
          {sets.length > 1 ? (
            <Combobox
              aria-label="Change set"
              value={value}
              onChange={(v) => v && onChange(v)}
              disabled={disabled}
              options={sets.map((s) => ({ value: s.id, label: s.name }))}
            />
          ) : (
            <SetLink set={sets[0]} />
          )}
        </NoFieldControl>
        {error ? (
          <QueryError error={error} />
        ) : !set || !data ? (
          <Loading />
        ) : (
          <Stands key={value} set={set} data={data} open={sets.length > 1} />
        )}
      </div>
    </Field>
  )
}

function Stands({
  set,
  data,
  open,
}: {
  set: ChangeSet
  data: ChangeSetChanges
  /** With a link to the set, when its name isn't one. */
  open: boolean
}) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const stands = standing(data, usePlannedTime(set))
  const reviewing = useMutation({
    mutationFn: async () => {
      const out = await api<ChangeSetChanges | { run: BackgroundRun }>(
        `/api/change-sets/${set.id}/review/`,
        { method: "POST", body: JSON.stringify({ background: true }) }
      )
      if ("changes" in out) return
      const run = await followRun(out.run)
      if (run.state !== "done") throw new Error(run.detail)
    },
    onError: (e) => apiErrorToast(e),
    onSettled: () => qc.invalidateQueries({ queryKey: ["change-set", set.id] }),
  })
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span className="num text-muted-foreground">
        {[data.changes.length > 0 && countsText(set.counts), stands.says]
          .filter(Boolean)
          .join(". ")}
      </span>
      {open && (
        <Link to="/change-sets/$id" params={{ id: set.id }} className="link">
          Open change set
        </Link>
      )}
      {stands.review && canDo("changeset", "change") && (
        <Button
          type="button"
          size="xs"
          variant="outline"
          disabled={reviewing.isPending}
          onClick={() => reviewing.mutate()}
        >
          {reviewing.isPending ? "Reviewing…" : "Review"}
        </Button>
      )}
    </div>
  )
}
