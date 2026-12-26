import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { ApiError, api } from "@/lib/api"
import type {
  BlueprintDeployment,
  BlueprintRemoval,
  BlueprintRemovalItem,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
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
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { KIND_ONE } from "@/components/blueprints/kinds"

// Remove a deployment (docs/features/blueprints.md#removing-a-deployment):
// a review of what goes and what stays, then one permanent delete.

export function RemoveDeploymentDialog({
  deployment: d,
  open,
  onOpenChange,
}: {
  deployment: BlueprintDeployment
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && <Body d={d} onClose={() => onOpenChange(false)} />}
    </Dialog>
  )
}

function Body({ d, onClose }: { d: BlueprintDeployment; onClose: () => void }) {
  const qc = useQueryClient()
  const [include, setInclude] = useState<string[]>([])
  const [moved, setMoved] = useState(false)
  const review = useQuery({
    queryKey: ["blueprint-removal", d.id, include],
    queryFn: () =>
      api<BlueprintRemoval>(
        `/api/blueprint-deployments/${d.id}/removal/?include=${include.join(",")}`
      ),
    placeholderData: (prev) => prev,
  })
  const remove = useMutation({
    mutationFn: () =>
      api<{ deleted: number; kept: number }>(
        `/api/blueprint-deployments/${d.id}/remove/`,
        {
          method: "POST",
          body: JSON.stringify({ token: review.data?.token ?? "", include }),
        }
      ),
    onSuccess: (r) => {
      toast.success(
        `Deleted ${r.deleted} ${r.deleted === 1 ? "object" : "objects"}` +
          (r.kept ? `, kept ${r.kept}` : "")
      )
      qc.invalidateQueries({ queryKey: ["blueprint-deployment", d.id] })
      qc.invalidateQueries({ queryKey: ["blueprint-deployments"] })
      qc.invalidateQueries({ queryKey: ["blueprint-compare", d.id] })
      onClose()
    },
    onError: (err) => {
      // Something changed since the review: show the fresh one.
      if (err instanceof ApiError && err.status === 409) {
        setMoved(true)
        qc.invalidateQueries({ queryKey: ["blueprint-removal", d.id] })
        return
      }
      apiErrorToast(err)
    },
  })

  const r = review.data
  const n = r?.delete.length ?? 0
  const toggle = (key: string, on: boolean) =>
    setInclude((prev) => (on ? [...prev, key] : prev.filter((k) => k !== key)))

  return (
    <DialogContent size="2xl">
      <DialogHeader>
        <DialogTitle>
          Remove {d.blueprint_name} at {d.site.name}?
        </DialogTitle>
        <DialogDescription>
          Deletes what this deployment made. The deployment stays as a record.
        </DialogDescription>
      </DialogHeader>
      <div className="max-h-[28rem] min-h-24 space-y-4 overflow-y-auto">
        {review.isError ? (
          <QueryError error={review.error} />
        ) : !r ? (
          <Loading />
        ) : (
          <>
            {moved && (
              <p className="border-warning/40 bg-warning/10 rounded-md border px-3 py-2 text-sm">
                Something changed since the review. Check it again.
              </p>
            )}
            {r.problem && (
              <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm">
                {r.problem}
              </p>
            )}
            <Group title="Deleted" items={r.delete} onToggle={toggle} />
            <Group title="Kept" items={r.keep} onToggle={toggle} />
            <Group title="Already gone" items={r.gone} />
          </>
        )}
      </div>
      <DialogFooter className="items-center">
        {r?.ok && (
          <p className="mr-auto text-sm text-destructive">
            Permanent. This can't be undone.
          </p>
        )}
        <Button variant="outline" onClick={onClose} disabled={remove.isPending}>
          Cancel
        </Button>
        <Button
          writes="POST /api/blueprint-deployments/{}/remove/"
          variant="destructive"
          disabled={!r?.ok || review.isFetching || remove.isPending}
          onClick={() => {
            setMoved(false)
            remove.mutate()
          }}
        >
          {remove.isPending
            ? "Deleting…"
            : `Delete ${n} ${n === 1 ? "object" : "objects"}`}
        </Button>
      </DialogFooter>
    </DialogContent>
  )
}

function Group({
  title,
  items,
  onToggle,
}: {
  title: string
  items: BlueprintRemovalItem[]
  onToggle?: (key: string, on: boolean) => void
}) {
  if (items.length === 0) return null
  return (
    <section>
      <h3 className="mb-1.5 text-sm font-medium whitespace-nowrap">
        {title} <span className="text-muted-foreground">{items.length}</span>
      </h3>
      <ul className="divide-y divide-border rounded-md border border-border">
        {items.map((o) => (
          <li key={o.key} className="flex items-start gap-3 px-3 py-2 text-sm">
            {onToggle && o.changed ? (
              <Checkbox
                className="mt-0.5"
                checked={o.ticked}
                onCheckedChange={(v) => onToggle(o.key, v === true)}
                aria-label={`Delete ${o.name} anyway`}
              />
            ) : (
              <span className="w-4 shrink-0" aria-hidden />
            )}
            <span className="w-24 shrink-0 whitespace-nowrap text-muted-foreground">
              {KIND_ONE[o.kind] ?? o.kind}
            </span>
            <span className="min-w-0 flex-1">
              <span className="font-medium">{o.name}</span>
              {o.reasons.length > 0 && (
                <span className="block text-[12px] text-muted-foreground">
                  {o.reasons.join(" ")}
                  {o.ticked && " Ticked: deleted anyway."}
                </span>
              )}
            </span>
          </li>
        ))}
      </ul>
    </section>
  )
}
