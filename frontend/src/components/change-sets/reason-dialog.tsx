import { useState } from "react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { FormTextarea } from "@/components/forms"

/** A step on a change set that needs words: what has to change when it goes
 * back, why it goes live without a second person. */
export function ReasonDialog({
  title,
  label,
  note,
  optional = false,
  confirmLabel,
  pendingLabel,
  pending,
  onConfirm,
  onClose,
}: {
  title: string
  label: string
  note?: string
  /** It can be left empty. */
  optional?: boolean
  confirmLabel: string
  pendingLabel: string
  pending: boolean
  onConfirm: (text: string) => void
  onClose: () => void
}) {
  const [text, setText] = useState("")
  return (
    <Dialog open onOpenChange={(o) => !o && !pending && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault()
            if ((optional || text.trim()) && !pending) onConfirm(text.trim())
          }}
        >
          <FormTextarea
            label={label}
            value={text}
            onChange={setText}
            required={!optional}
          />
          {note && <p className="text-[13px] text-muted-foreground">{note}</p>}
          <div className="mt-2 flex justify-end gap-2">
            <Button
              type="button"
              variant="ghost"
              onClick={onClose}
              disabled={pending}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={(!optional && !text.trim()) || pending}
            >
              {pending ? pendingLabel : confirmLabel}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
