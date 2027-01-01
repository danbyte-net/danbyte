import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import type { TrayType, TrayTypeWritePayload } from "@/lib/api"
import { PlanStaged, useSaveObject } from "@/lib/save-object"
import { invalidateTrayTypes } from "@/lib/tray-types"
import { FormText, useFieldErrors } from "@/components/forms"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

/** The tray in the lane editor as a new tray type, by its name. */
export function SaveTrayTypeDialog({
  values,
  onClose,
}: {
  /** What the type gets; null: closed. */
  values: Omit<TrayTypeWritePayload, "name"> | null
  onClose: () => void
}) {
  const qc = useQueryClient()
  const saveObject = useSaveObject({ stay: true })
  const [name, setName] = useState("")
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const close = () => {
    setName("")
    reset()
    onClose()
  }
  const save = useMutation({
    mutationFn: () =>
      saveObject<TrayType>({
        objectType: "api.traytype",
        endpoint: "/api/tray-types/",
        payload: { ...values, name: name.trim() },
      }),
    onSuccess: (t) => {
      invalidateTrayTypes(qc)
      toast.success(`Created ${t.name}`)
      close()
    },
    onError: (err) => {
      if (err instanceof PlanStaged && err.recorded) return close()
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })
  return (
    <Dialog open={!!values} onOpenChange={(o) => !o && close()}>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>Save as tray type</DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            e.stopPropagation()
            if (name.trim()) save.mutate()
          }}
        >
          <FormText
            label="Name"
            info="The type gets the lanes, size, kind, color, level and capacity of this tray."
            required
            autoFocus
            value={name}
            onChange={setName}
            placeholder="Overhead basket 300"
            error={fieldErrors.name}
          />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={close}>
              Cancel
            </Button>
            <Button type="submit" disabled={!name.trim() || save.isPending}>
              {save.isPending ? "Saving…" : "Save"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
