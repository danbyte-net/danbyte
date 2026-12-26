import { useState } from "react"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { CatalystChange, CatalystModuleModel } from "@/lib/api"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { InfoTip } from "@/components/ui/info-tip"
import { ModuleModels, choicesBody, startChoices } from "./module-choices"
import type { ModuleChoices } from "./module-choices"

export type AcceptModules = Record<string, Record<string, string>> | undefined

/** Confirms an accept, and asks once per device model which modules sit in
 * its bays. Leaving them all empty is fine. */
export function CatalystAcceptDialog({
  rows,
  description,
  onClose,
  onAccept,
}: {
  rows: CatalystChange[]
  description: string
  onClose: () => void
  onAccept: (modules: AcceptModules) => void
}) {
  // Null until edited: starts from what is known.
  const [edited, setEdited] = useState<ModuleChoices | null>(null)
  const ids = rows.filter((r) => !r.needs_choice).map((r) => r.id)
  const q = useQuery({
    queryKey: ["catalyst-changes", "module-models", ids],
    queryFn: () =>
      api<{ models: CatalystModuleModel[] }>(
        "/api/catalyst-changes/module-models/",
        { method: "POST", body: JSON.stringify({ ids }) }
      ),
    enabled: ids.length > 0,
    gcTime: 0,
    refetchOnWindowFocus: false,
    retry: false,
  })
  const models = q.data?.models ?? []
  const choices = edited ?? startChoices(models)
  const loading = q.isPending && ids.length > 0
  const many = `${rows.length.toLocaleString()} ${rows.length === 1 ? "change" : "changes"}`
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent
        size={models.length > 0 ? "4xl" : "md"}
        className="max-h-[calc(100dvh-4rem)] grid-rows-[auto_minmax(0,1fr)_auto]"
      >
        <DialogHeader>
          <DialogTitle>Accept {many}?</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <div className="min-h-0 overflow-y-auto">
          {loading ? (
            <Loading />
          ) : q.isError ? (
            <QueryError error={q.error} />
          ) : models.length > 0 ? (
            <div className="space-y-4">
              <p className="flex items-center gap-1.5 text-sm font-medium">
                Modules
                <InfoTip>
                  What Catalyst Center reports, or the ports prove, is installed
                  as it is. Your choice is for the other devices of the model
                  and is offered again next time. Empty is fine: modules can be
                  added later on the device.
                </InfoTip>
              </p>
              <ModuleModels
                models={models}
                value={choices}
                onChange={setEdited}
              />
            </div>
          ) : null}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button
            writes="POST /api/catalyst-changes/module-models/"
            autoFocus
            disabled={loading}
            onClick={() =>
              onAccept(models.length ? choicesBody(models, choices) : undefined)
            }
          >
            Accept
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
