import { useRef, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import type { IoDevice, IoDeviceWritePayload, IoSystem } from "@/lib/api"
import {
  PROFIBUS_MAX,
  invalidateIoViews,
  ioFieldLabels,
  nextIoNumber,
} from "@/lib/io-systems"
import { useOpened } from "@/lib/edit-conflict"
import { useSaveObject } from "@/lib/save-object"
import { DevicePicker } from "@/components/device-picker"
import { FormFooter, FormText, useFieldErrors } from "@/components/forms"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

const text = (n: number | null) => (n != null ? String(n) : "")

/** Add a device to an I/O system, or change its number and name there
 * (#570). A new one starts at the next free number, and "Add another" keeps
 * the dialog open for the one after. Mount it only while it is open. */
export function IoDeviceDialog({
  system,
  item,
  rows,
  onClose,
}: {
  system: IoSystem
  item?: IoDevice
  /** The system's devices, for the next free number. */
  rows: IoDevice[]
  onClose: () => void
}) {
  const qc = useQueryClient()
  const opened = useOpened(item, "/api/io-devices/")
  const saveObject = useSaveObject()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const labels = ioFieldLabels(system.protocol)
  // Numbers added while the dialog stays open; `rows` may not hold them yet.
  const added = useRef<(number | null)[]>([])
  const suggest = () =>
    text(
      nextIoNumber(system.protocol, [
        ...rows.map((r) => r.device_number),
        ...added.current,
      ])
    )
  const [device, setDevice] = useState<string | null>(item?.device?.id ?? null)
  const [number, setNumber] = useState(() =>
    item
      ? text(item.device_number)
      : text(
          nextIoNumber(
            system.protocol,
            rows.map((r) => r.device_number)
          )
        )
  )
  const [name, setName] = useState(item?.device_name ?? "")
  const [description, setDescription] = useState(item?.description ?? "")

  const mutation = useMutation({
    mutationFn: (_another: boolean) => {
      const payload: IoDeviceWritePayload = {
        device_number: number.trim() === "" ? null : Number(number),
        device_name: name.trim(),
        description: description.trim(),
      }
      if (!item) payload.io_system_id = system.id
      if (device && device !== item?.device?.id) payload.device_id = device
      return saveObject<IoDevice>({
        objectType: "api.iodevice",
        endpoint: "/api/io-devices/",
        id: item?.id,
        base: opened,
        payload,
      })
    },
    onSuccess: (saved, another) => {
      invalidateIoViews(qc)
      const what = saved.device?.name ?? "I/O device"
      toast.success(
        item ? `Updated ${what}` : `Added ${what} to ${system.name}`
      )
      if (!another) return onClose()
      added.current.push(saved.device_number)
      reset()
      setDevice(null)
      setNumber(suggest())
      setName("")
      setDescription("")
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })
  // A device the person may not view keeps its place in an edit.
  const ready = !!device || !!item
  // One save at a time: a second submit can come before `isPending` renders.
  const saving = useRef(false)
  const submit = (another: boolean) => {
    if (!ready || saving.current) return
    saving.current = true
    mutation.mutate(another, { onSettled: () => (saving.current = false) })
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="xl">
        <DialogHeader>
          <DialogTitle>
            {item
              ? `Edit ${item.device?.name ?? "I/O device"}`
              : `Add I/O device to ${system.name}`}
          </DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            submit(false)
          }}
          className="grid gap-4"
        >
          <DevicePicker
            required
            siteId={system.site?.id}
            value={device}
            onChange={setDevice}
            info="A remote station joins by its interface module."
            error={fieldErrors.device_id || fieldErrors.io_system_id}
          />
          <div className="grid grid-cols-2 gap-3">
            <FormText
              label={labels.number}
              type="number"
              inputMode="numeric"
              min={0}
              max={system.protocol === "profibus" ? PROFIBUS_MAX : undefined}
              value={number}
              onChange={setNumber}
              error={fieldErrors.device_number}
            />
            <FormText
              label={labels.name}
              mono
              value={name}
              onChange={setName}
              placeholder={
                system.protocol === "profinet" ? "et200sp-line2" : undefined
              }
              info={
                system.protocol === "profinet"
                  ? "Lowercase letters, digits, hyphens and dots, as the device is named on the network."
                  : undefined
              }
              error={fieldErrors.device_name}
            />
          </div>
          <FormText
            label="Description"
            value={description}
            onChange={setDescription}
            error={fieldErrors.description}
          />
          <FormFooter
            onCancel={onClose}
            submitting={mutation.isPending}
            disabled={!ready}
            submitLabel={item ? "Save changes" : "Add"}
            secondary={
              !item && (
                <Button
                  type="button"
                  variant="outline"
                  disabled={!ready || mutation.isPending}
                  onClick={() => submit(true)}
                >
                  Add another
                </Button>
              )
            }
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
