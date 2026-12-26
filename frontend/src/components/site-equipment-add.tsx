import { useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  DeviceRoleOption,
  DeviceTypeOption,
  SiteEquipmentName,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { expandNameRange, withNameCount } from "@/lib/name-range"
import { scopedOptions } from "@/lib/locality"
import { useMe } from "@/lib/use-me"
import {
  useEquipmentChanged,
  useSiteRacks,
  useStatusOptions,
} from "@/lib/site-equipment"
import { DeviceTypePicker } from "@/components/device-type-picker"
import {
  Field,
  FormCombobox,
  FormDate,
  FormFooter,
  FormStatusSelect,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { RackUnitSelect } from "@/components/rack-unit-select"
import type { UnitSpot } from "@/components/rack-unit-select"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { SimpleTable } from "@/components/ui/simple-table"

const plural = (n: number) => `${n} ${n === 1 ? "device" : "devices"}`

/** Plan devices for a site: the form, then the names it will make with what
 * stands in the way of each, then all of them at once. */
export function AddPlannedDialog({
  siteId,
  siteName,
  max,
  onClose,
}: {
  siteId: string
  siteName: string
  /** Most one go may add. */
  max: number
  onClose: () => void
}) {
  const changed = useEquipmentChanged()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const [typeId, setTypeId] = useState<string | null>(null)
  const [name, setName] = useState("")
  const [count, setCount] = useState("1")
  const [roleId, setRoleId] = useState<string | null>(null)
  const { siteSeparation } = useMe()
  const [statusPick, setStatusPick] = useState<string | null | undefined>()
  const [expectedOn, setExpectedOn] = useState("")
  const [orderRef, setOrderRef] = useState("")
  const [rackId, setRackId] = useState<string | null>(null)
  const [spot, setSpot] = useState<UnitSpot | null>(null)
  const [preview, setPreview] = useState<SiteEquipmentName[] | null>(null)

  const planned = useStatusOptions("device").filter((s) => s.is_planned)
  // The only planned status needs no picking; of several, none is guessed.
  const statusId =
    statusPick === undefined
      ? planned.length === 1
        ? planned[0].id
        : null
      : statusPick
  const types = useQuery({
    queryKey: ["device-types-picker"],
    queryFn: () => apiAll<DeviceTypeOption>("/api/device-types/?picker=1"),
    staleTime: 10 * 60_000,
  })
  const type = types.data?.results.find((t) => t.id === typeId)
  const roles = useQuery({
    queryKey: ["device-roles-picker"],
    queryFn: () => apiAll<DeviceRoleOption>("/api/device-roles/?picker=1"),
    staleTime: 10 * 60_000,
  })
  const racks = useSiteRacks(siteId)

  const send = <T,>(dryRun: boolean) =>
    api<T>(`/api/sites/${siteId}/equipment/add/`, {
      method: "POST",
      body: JSON.stringify({
        name: name.trim(),
        device_type_id: typeId,
        role_id: roleId,
        status_id: statusId,
        expected_on: expectedOn || null,
        order_ref: orderRef.trim(),
        rack_id: rackId,
        position: rackId ? (spot?.position ?? null) : null,
        rack_side: spot?.side ?? "",
        dry_run: dryRun,
      }),
    })
  const onError = (e: unknown) => {
    const msg = handleApiError(e)
    if (msg) toast.error(msg)
    setPreview(null)
  }
  const check = useMutation({
    mutationFn: () => send<{ names: SiteEquipmentName[] }>(true),
    onSuccess: (r) => {
      reset()
      setPreview(r.names)
    },
    onError,
  })
  const add = useMutation({
    mutationFn: () => send<{ count: number }>(false),
    onSuccess: (r) => {
      toast.success(`Added ${plural(r.count)}`)
      changed()
      onClose()
    },
    onError,
  })
  const blocked = preview?.some((n) => n.error) ?? false

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="xl">
        <DialogHeader>
          <DialogTitle>Add planned equipment</DialogTitle>
          <DialogDescription>{siteName}</DialogDescription>
        </DialogHeader>
        {preview ? (
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault()
              if (!blocked) add.mutate()
              else setPreview(null)
            }}
          >
            <div className="max-h-96 overflow-y-auto">
              <SimpleTable
                data={preview}
                getRowKey={(n) => n.name}
                columns={[
                  {
                    id: "name",
                    header: "Name",
                    cell: (n) => <span className="font-mono">{n.name}</span>,
                  },
                  ...(preview.some((n) => n.position != null)
                    ? [
                        {
                          id: "position",
                          header: "Position",
                          cell: (n: SiteEquipmentName) =>
                            `U${n.position} ${n.rack_side}`.trim(),
                        },
                      ]
                    : []),
                  {
                    id: "error",
                    header: "",
                    flex: true,
                    cell: (n) => (
                      <span className="text-xs text-destructive">
                        {n.error}
                      </span>
                    ),
                  },
                ]}
              />
            </div>
            {blocked ? (
              <div className="flex justify-end">
                <Button
                  writes="POST /api/sites/{}/equipment/add/"
                  type="submit"
                  variant="outline"
                >
                  Back
                </Button>
              </div>
            ) : (
              <FormFooter
                writes="POST /api/sites/{}/equipment/add/"
                onCancel={() => setPreview(null)}
                cancelLabel="Back"
                submitting={add.isPending}
                submitLabel={`Add ${plural(preview.length)}`}
                submittingLabel="Adding…"
              />
            )}
          </form>
        ) : (
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault()
              check.mutate()
            }}
          >
            <DeviceTypePicker
              required
              value={typeId}
              onChange={(v) => {
                setTypeId(v)
                setSpot(null)
              }}
              error={fieldErrors.device_type_id}
            />
            <div className="grid grid-cols-[1fr_7rem] gap-3">
              <FormText
                label="Name"
                info="[01-10] makes one device per number."
                required
                mono
                value={name}
                onChange={(v) => {
                  setName(v)
                  setCount(String(expandNameRange(v.trim()).length))
                }}
                placeholder="sw-aar-[01-10]"
                error={fieldErrors.name}
              />
              <FormText
                label="How many"
                type="number"
                min={1}
                max={max}
                required
                value={count}
                onChange={(v) => {
                  setCount(v)
                  const n = Number(v)
                  if (Number.isInteger(n) && n >= 1 && n <= max)
                    setName((prev) => withNameCount(prev, n))
                }}
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <FormCombobox
                label="Role"
                hint="optional"
                value={roleId}
                onChange={setRoleId}
                options={scopedOptions(
                  roles.data?.results ?? [],
                  siteId,
                  siteSeparation,
                  (r) => ({ color: r.color, badge: true })
                )}
                noneLabel="No role"
                placeholder="Select a role…"
                searchPlaceholder="Search roles…"
                emptyText="No device roles."
                error={fieldErrors.role_id}
              />
              <FormStatusSelect
                value={statusId}
                onChange={setStatusPick}
                options={planned}
                noneLabel="None"
                error={fieldErrors.status_id}
              />
              <FormDate
                label="Expected on"
                hint="optional"
                value={expectedOn}
                onChange={setExpectedOn}
                error={fieldErrors.expected_on}
              />
              <FormText
                label="Order reference"
                hint="optional"
                mono
                value={orderRef}
                onChange={setOrderRef}
                error={fieldErrors.order_ref}
              />
              <FormCombobox
                label="Rack"
                hint="optional"
                value={rackId}
                onChange={(v) => {
                  setRackId(v)
                  setSpot(null)
                }}
                options={racks.map((r) => ({ value: r.id, label: r.name }))}
                noneLabel="No rack"
                placeholder="No rack"
                searchPlaceholder="Search racks…"
                emptyText="No racks at this site."
                error={fieldErrors.rack_id}
              />
              <Field
                label="First position"
                info="The others go above it."
                error={fieldErrors.position}
              >
                <RackUnitSelect
                  rack={racks.find((r) => r.id === rackId) ?? null}
                  size={{
                    height: Math.max(1, type?.u_height ?? 1),
                    halfWidth: type?.rack_width === "half",
                    fullDepth: type?.is_full_depth ?? true,
                  }}
                  value={spot}
                  onChange={setSpot}
                  label="First position"
                />
              </Field>
            </div>
            <FormFooter
              writes="POST /api/sites/{}/equipment/add/"
              onCancel={onClose}
              submitting={check.isPending}
              submitLabel="Preview"
              submittingLabel="Checking…"
            />
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}
