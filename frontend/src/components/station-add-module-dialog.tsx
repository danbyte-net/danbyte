import { useDeferredValue, useEffect, useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  Device,
  DeviceRoleOption,
  Paginated,
  Station,
  StationAddModuleResult,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { invalidateStationViews, moduleName, nextSlot } from "@/lib/stations"
import { SaveStopped } from "@/lib/edit-conflict"
import { useSaveObject } from "@/lib/save-object"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { DevicePicker } from "@/components/device-picker"
import { DeviceTypePicker } from "@/components/device-type-picker"
import {
  FormCombobox,
  FormFooter,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { SegmentedTabs } from "@/components/segmented-tabs"

type Mode = "new" | "existing"

export interface StationAddModuleDialogProps {
  station: Station
  open: boolean
  onOpenChange: (open: boolean) => void
}

/**
 * Add a module in the station's next free slot: a new device of a type
 * that fits the station's rail - made at the controller's site and, when the
 * modules hang on one rail, placed on it right of the last one - or a device
 * that exists already. Everything is prefilled: type and Enter is enough.
 */
export function StationAddModuleDialog({
  station,
  open,
  onOpenChange,
}: StationAddModuleDialogProps) {
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const [mode, setMode] = useState<Mode>("new")
  const [typeId, setTypeId] = useState<string | null>(null)
  const [deviceId, setDeviceId] = useState<string | null>(null)
  const [name, setName] = useState("")
  const [roleId, setRoleId] = useState<string | null>(null)
  const [slot, setSlot] = useState("")

  const members = useMemo(() => station.members ?? [], [station.members])
  const profile = station.layout?.rail?.profile ?? null
  // The role the last module has: a station's I/O are mostly alike.
  const lastRole = useMemo(
    () =>
      [...members].reverse().find((m) => !m.is_controller && m.role)?.role
        ?.id ?? null,
    [members]
  )
  const lastType = useMemo(
    () =>
      [...members].reverse().find((m) => !m.is_controller && m.device_type)
        ?.device_type?.id ?? null,
    [members]
  )

  // A fresh, prefilled form every time it opens.
  useEffect(() => {
    if (!open) return
    const next = nextSlot(station)
    setMode("new")
    setTypeId(lastType)
    setDeviceId(null)
    setSlot(String(next))
    setName(moduleName(station, next))
    setRoleId(lastRole)
    reset()
  }, [open, station, lastRole, lastType, reset])

  const roles = useQuery({
    queryKey: ["device-roles-picker"],
    queryFn: () => apiAll<DeviceRoleOption>("/api/device-roles/?picker=1"),
    enabled: open,
    staleTime: 5 * 60_000,
  })

  // Warn about a taken name while it is typed, not after Add.
  const typed = useDeferredValue(name.trim())
  const clash = useQuery({
    queryKey: ["devices-picker", "name", typed],
    queryFn: () =>
      api<Paginated<{ id: string; name: string }>>(
        `/api/devices/?picker=1&search=${encodeURIComponent(typed)}&page_size=20`
      ),
    enabled: open && mode === "new" && typed.length > 0,
    staleTime: 10_000,
  })
  const taken =
    mode === "new" && clash.data?.results.some((d) => d.name === typed)
      ? `A device is called ${typed} already.`
      : undefined

  const slotNumber = slot.trim() === "" ? null : Number(slot)
  const slotHolder = members.find((m) => m.slot === slotNumber)
  const slotError =
    slotHolder != null
      ? `Taken by ${slotHolder.name}.`
      : slotNumber != null && slotNumber < station.first_slot
        ? `Slots start at ${station.first_slot}.`
        : undefined

  const done = (title: string, warn?: string) => {
    invalidateStationViews(qc)
    if (warn) toast.warning(title, { description: warn })
    else toast.success(title)
    onOpenChange(false)
  }

  const create = useMutation({
    mutationFn: () =>
      api<StationAddModuleResult>(`/api/stations/${station.id}/add-module/`, {
        method: "POST",
        body: JSON.stringify({
          device_type_id: typeId,
          name: name.trim(),
          role_id: roleId,
          slot: slotNumber,
        }),
      }),
    onSuccess: (r) =>
      done(
        `${r.device.name} added in slot ${r.device.slot}`,
        station.layout?.rail && !r.placed
          ? `Not on ${station.layout.rail.label}: ${r.note || "no room"}`
          : undefined
      ),
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  // Through useSaveObject, so a plan stages the move instead of making it.
  const saveObject = useSaveObject()
  const join = useMutation({
    mutationFn: () =>
      saveObject<Device>({
        objectType: "api.device",
        endpoint: "/api/devices/",
        id: deviceId ?? undefined,
        payload: { station_id: station.id, station_slot: slotNumber },
      }),
    onSuccess: (d) => done(`${d.name} added in slot ${d.station_slot}`),
    onError: (err) => {
      if (err instanceof SaveStopped) return
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  const pending = create.isPending || join.isPending
  const ready =
    !slotError &&
    (mode === "new" ? !!typeId && !!name.trim() && !taken : !!deviceId)

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Add module</DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            if (!ready) return
            if (mode === "new") create.mutate()
            else join.mutate()
          }}
        >
          <SegmentedTabs<Mode>
            value={mode}
            onValueChange={(m) => {
              setMode(m)
              reset()
            }}
            items={[
              { value: "new", label: "New device" },
              { value: "existing", label: "Existing device" },
            ]}
          />
          {mode === "new" ? (
            <>
              <DeviceTypePicker
                label="Type"
                required
                dinProfile={profile}
                value={typeId}
                onChange={setTypeId}
                error={fieldErrors.device_type_id}
              />
              <div className="grid grid-cols-[minmax(0,1fr)_6rem] gap-3">
                <FormText
                  label="Name"
                  required
                  value={name}
                  onChange={setName}
                  error={fieldErrors.name || taken}
                />
                <FormText
                  label="Slot"
                  type="number"
                  inputMode="numeric"
                  min={station.first_slot}
                  max={999}
                  value={slot}
                  onChange={setSlot}
                  error={fieldErrors.station_slot || slotError}
                />
              </div>
              <FormCombobox
                label="Role"
                hint="optional"
                value={roleId}
                onChange={setRoleId}
                options={(roles.data?.results ?? []).map((r) => ({
                  value: r.id,
                  label: r.name,
                  color: r.color,
                }))}
                noneLabel="No role"
                placeholder="Select a role…"
                searchPlaceholder="Search roles…"
                emptyText="No device roles."
                error={fieldErrors.role_id}
              />
            </>
          ) : (
            <div className="grid grid-cols-[minmax(0,1fr)_6rem] gap-3">
              <DevicePicker
                required
                siteId={station.site?.id ?? null}
                excludeIds={members.map((m) => m.id)}
                value={deviceId}
                onChange={setDeviceId}
                error={fieldErrors.station_id || fieldErrors.site_id}
              />
              <FormText
                label="Slot"
                type="number"
                inputMode="numeric"
                min={station.first_slot}
                max={999}
                value={slot}
                onChange={setSlot}
                error={fieldErrors.station_slot || slotError}
              />
            </div>
          )}
          {fieldErrors.detail && (
            <p className="text-xs text-destructive">{fieldErrors.detail}</p>
          )}
          <FormFooter
            writes={
              mode === "new" ? "POST /api/stations/{}/add-module/" : undefined
            }
            onCancel={() => onOpenChange(false)}
            submitting={pending}
            disabled={!ready}
            submitLabel="Add"
            submittingLabel="Adding…"
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
