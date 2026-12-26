import { useState } from "react"
import type { KeyboardEvent } from "react"
import { useMutation } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { DeliveryDetail, DeliveryItemRow } from "@/lib/api"
import { rowErrors, useStatusOptions } from "@/lib/site-equipment"
import type { RowErrors } from "@/lib/site-equipment"
import {
  FormFooter,
  FormStatusSelect,
  useFieldErrors,
} from "@/components/forms"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { SimpleTable } from "@/components/ui/simple-table"

type Outcome = "delivered" | "missing" | "damaged"
type Values = {
  outcome: Outcome
  serial_number: string
  asset_tag: string
  note: string
}

const OUTCOMES: { value: Outcome; label: string }[] = [
  { value: "delivered", label: "Delivered" },
  { value: "missing", label: "Missing" },
  { value: "damaged", label: "Damaged" },
]

/** Enter goes to the next box, as a barcode scanner types it. */
function nextOnEnter(e: KeyboardEvent<HTMLInputElement>) {
  if (e.key !== "Enter" || e.ctrlKey || e.metaKey) return
  e.preventDefault()
  const boxes = [
    ...(e.currentTarget.form?.querySelectorAll<HTMLInputElement>(
      "input[data-grid]"
    ) ?? []),
  ]
  boxes[boxes.indexOf(e.currentTarget) + 1]?.focus()
}

/** The Received grid for a delivery: per row Delivered, Missing or Damaged,
 * with serial and asset tag (docs/features/deliveries.md#confirming). */
export function ConfirmDeliveryDialog({
  delivery,
  rows,
  onClose,
  onDone,
}: {
  delivery: DeliveryDetail
  rows: DeliveryItemRow[]
  onClose: () => void
  onDone: () => void
}) {
  const deviceStatuses = useStatusOptions("device").filter((s) => !s.is_planned)
  const partStatuses = useStatusOptions("inventoryitem").filter(
    (s) => !s.is_planned
  )
  const [deviceStatus, setDeviceStatus] = useState<string | null>(null)
  const [partStatus, setPartStatus] = useState<string | null>(null)
  const [values, setValues] = useState<Record<string, Values>>(() =>
    Object.fromEntries(
      rows.map((r) => [
        r.object_id ?? r.id,
        {
          outcome: "delivered",
          serial_number: r.serial_number,
          asset_tag: r.asset_tag,
          note: r.note,
        },
      ])
    )
  )
  const [errors, setErrors] = useState<RowErrors>({})
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const key = (r: DeliveryItemRow) => r.object_id ?? r.id
  const here = rows.filter((r) => values[key(r)].outcome === "delivered")
  // Rows sent with their own status keep it: no status to pick for them.
  const received = here.filter((r) => !r.keeps_status)
  const devices = received.filter((r) => r.kind === "device").length
  const parts = received.length - devices
  // Prefilled where there is one answer, as the Received grid does.
  const pickedDevice =
    deviceStatus ?? (deviceStatuses.length === 1 ? deviceStatuses[0].id : null)
  const pickedPart =
    partStatus ??
    partStatuses.find((s) => s.slug === "in_stock")?.id ??
    (partStatuses.length === 1 ? partStatuses[0].id : null)

  const save = useMutation({
    mutationFn: () =>
      api<{ state: string }>(`/api/deliveries/${delivery.id}/confirm/`, {
        method: "POST",
        body: JSON.stringify({
          status_id: devices ? pickedDevice : null,
          part_status_id: parts ? pickedPart : null,
          rows: rows.map((r) => ({
            id: key(r),
            kind: r.kind,
            ...values[key(r)],
          })),
        }),
      }),
    onSuccess: (r) => {
      toast.success(r.state === "delivered" ? "Delivered" : "Saved, still open")
      onDone()
    },
    onError: (e) => {
      setErrors(rowErrors(e))
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })

  const set = (r: DeliveryItemRow, patch: Partial<Values>) =>
    setValues((prev) => ({ ...prev, [key(r)]: { ...prev[key(r)], ...patch } }))

  const box = (
    r: DeliveryItemRow,
    field: "serial_number" | "asset_tag" | "note",
    label: string
  ) => {
    const error = errors[key(r)]?.[field]
    return (
      <div className="grid gap-1">
        <Input
          data-grid=""
          aria-label={`${label} of ${r.name}`}
          aria-invalid={error ? true : undefined}
          className={`h-8 ${field === "note" ? "w-40" : "w-44 font-mono"} text-xs`}
          autoComplete="off"
          value={values[key(r)][field]}
          disabled={field !== "note" && r.keeps_status}
          onChange={(e) => set(r, { [field]: e.target.value })}
          onKeyDown={nextOnEnter}
        />
        {error && <span className="text-[11px] text-destructive">{error}</span>}
      </div>
    )
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="5xl">
        <DialogHeader>
          <DialogTitle>Confirm delivery</DialogTitle>
          <DialogDescription>
            {delivery.display} from {delivery.from_name}
          </DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            setErrors({})
            reset()
            save.mutate()
          }}
        >
          <div className="max-h-[50vh] overflow-y-auto">
            <SimpleTable
              data={rows}
              getRowKey={(r) => r.id}
              columns={[
                {
                  id: "name",
                  header: "Name",
                  flex: true,
                  cell: (r) => (
                    <div className="grid">
                      <span className="truncate font-medium">{r.name}</span>
                      {errors[key(r)]?.detail && (
                        <span className="text-[11px] text-destructive">
                          {errors[key(r)]?.detail}
                        </span>
                      )}
                    </div>
                  ),
                },
                {
                  id: "outcome",
                  header: "Arrived",
                  cell: (r) => (
                    <Select
                      value={values[key(r)].outcome}
                      onValueChange={(v) => set(r, { outcome: v as Outcome })}
                    >
                      <SelectTrigger
                        className="h-8 w-32 text-xs"
                        aria-label={`Arrived: ${r.name}`}
                      >
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {OUTCOMES.map((o) => (
                          <SelectItem key={o.value} value={o.value}>
                            {o.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  ),
                },
                {
                  id: "serial",
                  header: "Serial",
                  cell: (r) => box(r, "serial_number", "Serial"),
                },
                {
                  id: "asset",
                  header: "Asset tag",
                  cell: (r) => box(r, "asset_tag", "Asset tag"),
                },
                {
                  id: "note",
                  header: "Note",
                  cell: (r) => box(r, "note", "Note"),
                },
              ]}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            {devices > 0 && (
              <FormStatusSelect
                label={parts ? "Device status" : "Status"}
                value={pickedDevice}
                onChange={setDeviceStatus}
                options={deviceStatuses}
                noneLabel="None"
                error={fieldErrors.status_id}
              />
            )}
            {parts > 0 && (
              <FormStatusSelect
                label={devices ? "Part status" : "Status"}
                value={pickedPart}
                onChange={setPartStatus}
                options={partStatuses}
                noneLabel="None"
                error={fieldErrors.part_status_id}
              />
            )}
          </div>
          <FormFooter
            writes="POST /api/deliveries/{}/confirm/"
            onCancel={onClose}
            submitting={save.isPending}
            submitLabel={`Confirm ${rows.length}`}
            submittingLabel="Saving…"
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
