import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import type { QueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"

import { api } from "@/lib/api"
import type { ChangeSet, ChangeSetField, ChangeSetState } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { workIn } from "@/lib/change-set"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { FormText, FormTextarea, useFieldErrors } from "@/components/forms"
import { PlanFields, planBody, planOf } from "@/components/change-sets/plan"

const STATE: Record<
  ChangeSetState,
  "info" | "warning" | "success" | "secondary"
> = {
  open: "info",
  submitted: "warning",
  approved: "success",
  merged: "success",
  undone: "secondary",
  closed: "secondary",
}

export function ChangeSetStateBadge({
  set,
}: {
  set: Pick<ChangeSet, "state" | "state_label">
}) {
  return <Badge variant={STATE[set.state]}>{set.state_label}</Badge>
}

/** Whether a set went live, undone since or not. */
export function wasMerged(set: Pick<ChangeSet, "state">): boolean {
  return set.state === "merged" || set.state === "undone"
}

/** Whether a set is still worked on, and so takes changes. */
export function isLive(state: ChangeSetState): boolean {
  return state === "open" || state === "submitted" || state === "approved"
}

export function changeCount(set: Pick<ChangeSet, "counts">): number {
  const { create, update, delete: gone, restore, kept } = set.counts
  return create + update + gone + restore + kept
}

/** "65 added · 3 changed · 1 deleted". */
export function countsText(counts: ChangeSet["counts"]): string {
  return (
    [
      counts.create ? `${counts.create} added` : "",
      counts.update ? `${counts.update} changed` : "",
      counts.delete ? `${counts.delete} deleted` : "",
      counts.restore ? `${counts.restore} brought back` : "",
      counts.kept ? `${counts.kept} kept` : "",
    ]
      .filter(Boolean)
      .join(" · ") || "No changes yet"
  )
}

/** Everything a change set's own screens read. */
export function invalidateChangeSets(qc: QueryClient): void {
  for (const key of ["change-sets", "change-set", "change-set-marks"])
    void qc.invalidateQueries({ queryKey: [key] })
}

/** Start or stop working in a set. Lists and pickers read before the switch
 * hold the other side's answers, so all of them are read again. */
export function useWorkIn() {
  const refresh = useFreshPages()
  return (set: { id: string; name: string } | null) => {
    workIn(set ? { id: set.id, name: set.name } : null)
    refresh()
  }
}

/** After what the pages show has changed. The open page starts over, so no
 * number of the other side stays on it while the new ones come. */
export function useFreshPages() {
  const qc = useQueryClient()
  return () => {
    qc.removeQueries({ type: "inactive", predicate: isData })
    void qc.resetQueries({ predicate: isData })
  }
}

/** All but what is about the person or the app itself. */
export const isData = (q: { queryKey: readonly unknown[] }) =>
  q.queryKey[0] !== "me" && q.queryKey[0] !== "change-set-types"

/** Name a new set and start working in it, or edit one's name and text. */
export function ChangeSetDialog({
  set,
  initialName = "",
  plan = false,
  needed = [],
  then,
  onOpenChange,
}: {
  /** Present = edit. */
  set?: ChangeSet
  initialName?: string
  /** Also the risk, the planned time and what else approvers go by. */
  plan?: boolean
  /** What has to be filled in before it can be submitted. */
  needed?: ChangeSetField[]
  /** What saving goes on to: submitting it. */
  then?: { label: string; pending: string; run: () => Promise<unknown> }
  onOpenChange: (open: boolean) => void
}) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const work = useWorkIn()
  const [name, setName] = useState(set?.name ?? initialName)
  const [description, setDescription] = useState(set?.description ?? "")
  const [fields, setFields] = useState(() => planOf(set))
  const { fieldErrors, handleApiError } = useFieldErrors()
  const save = useMutation({
    mutationFn: async () => {
      const saved = await api<ChangeSet>(
        set ? `/api/change-sets/${set.id}/` : "/api/change-sets/",
        {
          method: set ? "PATCH" : "POST",
          body: JSON.stringify({
            name: name.trim(),
            description: description.trim(),
            ...(plan ? planBody(fields) : {}),
          }),
        }
      )
      await then?.run()
      return saved
    },
    onSuccess: (saved) => {
      invalidateChangeSets(qc)
      onOpenChange(false)
      if (set) return
      work(saved)
      void nav({ to: "/change-sets/$id", params: { id: saved.id } })
    },
    onError: (e) => {
      if (!handleApiError(e)) return
      apiErrorToast(e)
    },
  })
  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent size={plan ? "lg" : "md"}>
        <DialogHeader>
          <DialogTitle>
            {then
              ? `${then.label}: ${set?.name}`
              : set
                ? "Edit change set"
                : "New change set"}
          </DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault()
            if (name.trim() && !save.isPending) save.mutate()
          }}
        >
          {!then && (
            <FormText
              label="Name"
              value={name}
              onChange={setName}
              required
              placeholder="Office Utrecht"
              error={fieldErrors.name}
            />
          )}
          <FormTextarea
            label="Description"
            value={description}
            onChange={setDescription}
            required={needed.includes("description")}
            error={fieldErrors.description}
          />
          {plan && (
            <PlanFields
              value={fields}
              onChange={setFields}
              needed={needed}
              errors={fieldErrors}
            />
          )}
          {/* Not FormFooter: this saves the set itself, in any mode. */}
          <div className="mt-2 flex justify-end gap-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => onOpenChange(false)}
              disabled={save.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={!name.trim() || save.isPending}>
              {save.isPending
                ? (then?.pending ?? "Saving…")
                : (then?.label ?? (set ? "Save" : "Create"))}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
