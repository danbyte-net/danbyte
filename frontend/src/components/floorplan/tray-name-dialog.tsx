import { useState } from "react"

import type { FloorPlanTrayWritePayload, TrayType } from "@/lib/api"
import { typeValues, useDefaultTrayType } from "@/lib/tray-types"
import { Button } from "@/components/ui/button"
import { ColorPicker } from "@/components/ui/color-picker"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Field } from "@/components/forms"
import { Loading } from "@/components/loading"
import { TrayTypeSelect } from "@/components/tray-type-select"

const COLOR = "#71717a"

/** Name a freshly-drawn tray, then create it. */
export function TrayNameDialog({
  points,
  planId,
  site,
  onCancel,
  onCreate,
}: {
  points: [number, number][] | null
  planId: string
  /** The plan's site. */
  site?: string | null
  onCancel: () => void
  onCreate: (payload: FloorPlanTrayWritePayload) => void
}) {
  const standard = useDefaultTrayType(planId, points !== null)
  return (
    <Dialog open={points !== null} onOpenChange={(o) => !o && onCancel()}>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>Name this tray</DialogTitle>
        </DialogHeader>
        {points &&
          (standard.isLoading ? (
            <Loading />
          ) : (
            <TrayForm
              points={points}
              standard={standard.data ?? null}
              site={site}
              onCancel={onCancel}
              onCreate={onCreate}
            />
          ))}
      </DialogContent>
    </Dialog>
  )
}

function TrayForm({
  points,
  standard,
  site,
  onCancel,
  onCreate,
}: {
  points: [number, number][]
  standard: TrayType | null
  site?: string | null
  onCancel: () => void
  onCreate: (payload: FloorPlanTrayWritePayload) => void
}) {
  const [name, setName] = useState("")
  const [type, setType] = useState(standard)
  const [kind, setKind] = useState(standard?.kind ?? "")
  const [color, setColor] = useState(standard?.color || COLOR)
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault()
        if (!name.trim()) return
        onCreate({
          ...(type
            ? {
                ...typeValues(type),
                tray_type: { id: type.id, name: type.name },
              }
            : {}),
          name: name.trim(),
          kind,
          color,
          points,
        })
      }}
    >
      <Field label="Name" hint="What the builder sees">
        <Input
          autoFocus
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Tray A · North corridor"
          className="h-9"
        />
      </Field>
      <TrayTypeSelect
        value={type}
        site={site}
        onPick={(t) => {
          setType(t)
          if (t?.kind) setKind(t.kind)
          if (t?.color) setColor(t.color)
        }}
      />
      <Field label="Kind" hint="tray, conduit, ladder…">
        <Input
          value={kind}
          onChange={(e) => setKind(e.target.value)}
          placeholder="Optional"
          className="h-9"
        />
      </Field>
      <Field label="Color">
        <ColorPicker value={color} onChange={setColor} allowEmpty={false} />
      </Field>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" disabled={!name.trim()}>
          Create tray
        </Button>
      </div>
    </form>
  )
}
