import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import type { Status } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import { useSaveObject } from "@/lib/save-object"
import { objCan, useMe } from "@/lib/use-me"
import { FormFooter, FormStatusSelect } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

/** Shown while no status offered to devices is marked Planned: devices on
 * their way count as installed until one is. Someone who may change statuses
 * can mark one here; nothing is marked without them picking it. */
export function PlannedStatusNotice({
  className,
  text = "No device status is marked planned, so planned devices count as installed.",
}: {
  className?: string
  text?: string
}) {
  const { canDo } = useMe()
  const [open, setOpen] = useState(false)
  return (
    <div
      className={`flex items-center gap-3 rounded-md border border-border px-3 py-2 text-xs ${className ?? ""}`}
    >
      <span>{text}</span>
      {canDo("status", "change") && (
        <Button
          size="sm"
          variant="outline"
          className="ml-auto shrink-0"
          onClick={() => setOpen(true)}
        >
          Mark a status…
        </Button>
      )}
      {open && <MarkPlannedDialog onClose={() => setOpen(false)} />}
    </div>
  )
}

/** What the tick changes, for the kinds of object the status is used on. */
function effects(status: Status): string[] {
  const on = (kind: string) => status.available_to.includes(kind)
  const arriving = [
    "devices",
    ...(on("rack") ? ["racks"] : []),
    ...(on("inventoryitem") || on("module") ? ["parts"] : []),
  ]
  const named =
    arriving.length > 1
      ? `${arriving.slice(0, -1).join(", ")} and ${arriving.at(-1)}`
      : arriving[0]
  return [
    `Its ${named} count as arriving, not installed`,
    "Its devices draw with their LEDs off in 3D",
    ...(on("cable") ? ["Its cables draw as planned runs on floor plans"] : []),
  ]
}

function MarkPlannedDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const saveObject = useSaveObject()
  const [picked, setPicked] = useState<string | null | undefined>(undefined)
  const q = useQuery({
    queryKey: ["statuses", "device", "full"],
    queryFn: () => apiAll<Status>("/api/statuses/?available_to=device"),
  })
  // What new devices get is what "installed" means: never offered here.
  const options = (q.data?.results ?? []).filter(
    (s) => !s.default_for.includes("device") && objCan(s, "change", true)
  )
  // The built-in one is suggested, shown and changeable.
  const id =
    picked === undefined
      ? (options.find((s) => s.slug === "planned")?.id ?? null)
      : picked
  const status = options.find((s) => s.id === id)
  const mark = useMutation({
    mutationFn: (s: Status) =>
      saveObject<Status>({
        objectType: "api.status",
        endpoint: "/api/statuses/",
        id: s.id,
        payload: { is_planned: true },
      }),
    onSuccess: (s) => {
      toast.success(`${s.name} is marked planned`)
      // Lists, counts and drawings all read the flag.
      void qc.invalidateQueries()
      onClose()
    },
    onError: (e) => apiErrorToast(e, "Couldn't mark the status."),
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Mark a status planned</DialogTitle>
          <DialogDescription className="sr-only">
            The status equipment has until it arrives.
          </DialogDescription>
        </DialogHeader>
        {q.isLoading ? (
          <Loading />
        ) : q.isError ? (
          <QueryError error={q.error} />
        ) : (
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault()
              if (status) mark.mutate(status)
            }}
          >
            <FormStatusSelect
              value={id}
              onChange={setPicked}
              options={options}
              noneLabel="None"
            />
            {status && (
              <div className="grid gap-1.5 text-xs">
                <ul className="list-disc space-y-1 pl-4">
                  {effects(status).map((e) => (
                    <li key={e}>{e}</li>
                  ))}
                </ul>
                <span className="text-muted-foreground">
                  Used by {status.usage_count.toLocaleString()}{" "}
                  {status.usage_count === 1 ? "object" : "objects"}
                </span>
              </div>
            )}
            <FormFooter
              onCancel={onClose}
              submitting={mark.isPending}
              submitLabel="Mark planned"
              submittingLabel="Marking…"
            />
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}
