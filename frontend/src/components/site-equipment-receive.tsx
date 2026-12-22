import { useState } from "react"
import type { KeyboardEvent } from "react"
import { useMutation } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { SiteEquipmentRow } from "@/lib/api"
import {
  rowErrors,
  useEquipmentChanged,
  useStatusOptions,
} from "@/lib/site-equipment"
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
import { SimpleTable } from "@/components/ui/simple-table"

type FieldKey = "serial_number" | "asset_tag"

/** Enter goes to the next box, as a barcode scanner types it; Ctrl+Enter
 * saves (FormFooter). */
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

/** Arriving rows that are here: one grid for serials and asset tags, and the
 * status devices and parts take. */
export function ReceiveDialog({
  siteId,
  siteName,
  rows,
  readyStatuses,
  onClose,
  onDone,
}: {
  siteId: string
  siteName: string
  rows: SiteEquipmentRow[]
  /** The device statuses the tab counts as ready. */
  readyStatuses: string[]
  onClose: () => void
  /** Saved; the status the devices took, when there were any. */
  onDone: (deviceStatus: string | null) => void
}) {
  const changed = useEquipmentChanged()
  const parts = rows.filter((r) => r.kind === "part")
  const devices = rows.length - parts.length
  const deviceStatuses = useStatusOptions("device").filter((s) => !s.is_planned)
  const partStatuses = useStatusOptions("inventoryitem").filter(
    (s) => !s.is_planned
  )
  const [devicePick, setDevicePick] = useState<string | null | undefined>()
  const [partPick, setPartPick] = useState<string | null | undefined>()
  // Prefilled only where there is one answer: the tab's one ready status, and
  // for parts in stock the status the stock pool itself gives them.
  const deviceStatus =
    devicePick !== undefined
      ? devicePick
      : readyStatuses.length === 1
        ? readyStatuses[0]
        : null
  const partStatus =
    partPick !== undefined
      ? partPick
      : parts.every((p) => p.home === "stock")
        ? (partStatuses.find((s) => s.slug === "in_stock")?.id ?? null)
        : null

  const [values, setValues] = useState(() =>
    Object.fromEntries(
      rows.map((r) => [
        r.id,
        { serial_number: r.serial_number, asset_tag: r.asset_tag },
      ])
    )
  )
  const [errors, setErrors] = useState<RowErrors>({})
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const save = useMutation({
    mutationFn: () =>
      api<{ updated: number }>(`/api/sites/${siteId}/equipment/receive/`, {
        method: "POST",
        body: JSON.stringify({
          status_id: devices ? deviceStatus : null,
          part_status_id: parts.length ? partStatus : null,
          rows: rows.map((r) => ({ id: r.id, kind: r.kind, ...values[r.id] })),
        }),
      }),
    onSuccess: (r) => {
      toast.success(`Received ${r.updated}`)
      changed()
      onDone(devices ? deviceStatus : null)
    },
    onError: (e) => {
      setErrors(rowErrors(e))
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })

  const box = (r: SiteEquipmentRow, field: FieldKey, label: string) => {
    const error = errors[r.id]?.[field]
    return (
      <div className="grid gap-1">
        <Input
          data-grid=""
          aria-label={`${label} of ${r.name}`}
          aria-invalid={error ? true : undefined}
          className="h-8 w-52 font-mono text-xs"
          autoComplete="off"
          value={values[r.id][field]}
          onChange={(e) => {
            const v = e.target.value
            setValues((prev) => ({
              ...prev,
              [r.id]: { ...prev[r.id], [field]: v },
            }))
          }}
          onKeyDown={nextOnEnter}
        />
        {error && <span className="text-[11px] text-destructive">{error}</span>}
      </div>
    )
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="4xl">
        <DialogHeader>
          <DialogTitle>Received</DialogTitle>
          <DialogDescription>{siteName}</DialogDescription>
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
                      {errors[r.id]?.detail && (
                        <span className="text-[11px] text-destructive">
                          {errors[r.id]?.detail}
                        </span>
                      )}
                    </div>
                  ),
                },
                {
                  id: "type",
                  header: "Type",
                  cell: (r) => (
                    <span className="text-xs">{r.type?.name || r.part_id}</span>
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
              ]}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            {devices > 0 && (
              <FormStatusSelect
                label={parts.length ? "Device status" : "Status"}
                value={deviceStatus}
                onChange={setDevicePick}
                options={deviceStatuses}
                noneLabel="None"
                error={fieldErrors.status_id}
              />
            )}
            {parts.length > 0 && (
              <FormStatusSelect
                label={devices ? "Part status" : "Status"}
                value={partStatus}
                onChange={setPartPick}
                options={partStatuses}
                noneLabel="None"
                error={fieldErrors.part_status_id}
              />
            )}
          </div>
          <FormFooter
            writes="POST /api/sites/{}/equipment/receive/"
            onCancel={onClose}
            submitting={save.isPending}
            submitLabel={`Receive ${rows.length}`}
            submittingLabel="Saving…"
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
