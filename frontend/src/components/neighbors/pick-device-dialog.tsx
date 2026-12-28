import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { KnownNeighbor } from "@/lib/api"
import { DevicePicker } from "@/components/device-picker"
import { FormCombobox, useFieldErrors } from "@/components/forms"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { invalidateNeighbors } from "@/lib/neighbors"

/** Say which device a neighbour is: one of those that fit, or any. */
export function PickDeviceDialog({
  neighbor,
  onClose,
}: {
  neighbor: KnownNeighbor
  onClose: () => void
}) {
  const qc = useQueryClient()
  const { fieldErrors, handleApiError } = useFieldErrors()
  const [device, setDevice] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: () =>
      api(`/api/monitoring/neighbors/${neighbor.id}/match/`, {
        method: "POST",
        body: JSON.stringify({ device }),
      }),
    onSuccess: () => {
      toast.success("Saved")
      invalidateNeighbors(qc)
      onClose()
    },
    onError: (e) => {
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>Which device is {neighbor.label}?</DialogTitle>
        </DialogHeader>
        {neighbor.candidates.length > 0 ? (
          <FormCombobox
            label="Device"
            required
            placeholder="Select a device…"
            value={device}
            onChange={setDevice}
            options={neighbor.candidates.map((c) => ({
              value: c.id,
              label: c.name,
            }))}
            searchPlaceholder="Search devices…"
            emptyText="No devices."
            error={fieldErrors.device}
          />
        ) : (
          <DevicePicker
            value={device}
            onChange={setDevice}
            error={fieldErrors.device}
          />
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            writes="POST /api/monitoring/neighbors/{}/match/"
            onClick={() => save.mutate()}
            disabled={!device || save.isPending}
          >
            {save.isPending ? "Saving…" : "Save"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
