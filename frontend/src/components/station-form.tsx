import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { Device, Station, StationWritePayload, TagOption } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { invalidateStationViews } from "@/lib/stations"
import { SaveStopped } from "@/lib/edit-conflict"
import { useSaveObject } from "@/lib/save-object"
import { TagMultiSelect } from "@/components/cells/tag-multi-select"
import { CustomFieldInputs } from "@/components/custom-field-inputs"
import { HiddenControllerField } from "@/components/hidden-controller"
import { DevicePicker } from "@/components/device-picker"
import {
  Field,
  FormFooter,
  FormSection,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"

const FIRST_SLOTS = [
  { value: "0", label: "0" },
  { value: "1", label: "1" },
]

export interface StationFormProps {
  item?: Station
  /** A new station's controller, picked already (the device page's "New
   * station"). */
  controllerId?: string | null
  onSaved: (s: Station) => void
  onCancel: () => void
}

/** Create or edit a PLC station (#570). A new one needs its controller;
 * the controller joins the station in the slot after the power supply.
 * The modules join from the station page. */
export function StationForm({
  item,
  controllerId,
  onSaved,
  onCancel,
}: StationFormProps) {
  const isEdit = !!item
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const saveObject = useSaveObject()
  const [name, setName] = useState(item?.name ?? "")
  const [controller, setController] = useState<string | null>(
    item?.controller?.id ?? controllerId ?? null
  )
  const [firstSlot, setFirstSlot] = useState<0 | 1>(item?.first_slot ?? 0)
  const [controllerSlot, setControllerSlot] = useState(
    item?.controller?.slot != null ? String(item.controller.slot) : "1"
  )
  const [slotTouched, setSlotTouched] = useState(false)
  const [description, setDescription] = useState(item?.description ?? "")
  const [comments, setComments] = useState(item?.comments ?? "")
  const [customFields, setCustomFields] = useState<Record<string, unknown>>(
    item?.custom_fields ?? {}
  )
  const [tagIds, setTagIds] = useState<number[]>(
    item?.tags.map((t) => t.id) ?? []
  )
  const tags = useQuery({
    queryKey: ["tags-picker"],
    queryFn: () => apiAll<TagOption>("/api/tags/"),
    staleTime: 10 * 60_000,
  })
  // The picked controller: its name names a new station, and a device in
  // another station already is warned about before saving.
  const picked = useQuery({
    queryKey: ["device", controller],
    queryFn: () => api<Device>(`/api/devices/${controller}/`),
    enabled: !!controller,
  })
  const elsewhere =
    picked.data?.station && picked.data.station.id !== item?.id
      ? picked.data.station
      : null

  useEffect(() => {
    if (!item) return
    setName(item.name)
    setController(item.controller?.id ?? null)
    setFirstSlot(item.first_slot)
    setControllerSlot(
      item.controller?.slot != null ? String(item.controller.slot) : ""
    )
    setDescription(item.description)
    setComments(item.comments)
    setCustomFields(item.custom_fields)
    setTagIds(item.tags.map((t) => t.id))
    reset()
  }, [item, reset])

  // A new station is named after its controller until a name is typed.
  const [nameTouched, setNameTouched] = useState(isEdit)
  useEffect(() => {
    if (!nameTouched && picked.data) setName(picked.data.name)
  }, [nameTouched, picked.data])

  const changeFirstSlot = (v: string | null) => {
    const first = v === "1" ? 1 : 0
    setFirstSlot(first)
    // The controller follows: the slot after the power supply.
    if (!isEdit && !slotTouched) setControllerSlot(String(first + 1))
  }

  const mutation = useMutation({
    mutationFn: async () => {
      const payload: StationWritePayload = {
        name: name.trim(),
        first_slot: firstSlot,
        description: description.trim(),
        comments: comments.trim(),
        custom_fields: customFields,
        tag_ids: tagIds,
      }
      if (controller && controller !== item?.controller?.id)
        payload.controller_id = controller
      const slot = controllerSlot.trim()
      if (slot !== "" && (!isEdit || Number(slot) !== item.controller?.slot))
        payload.controller_slot = Number(slot)
      return saveObject<Station>({
        objectType: "api.station",
        endpoint: "/api/stations/",
        id: isEdit ? item.id : undefined,
        base: item,
        payload,
      })
    },
    onSuccess: (saved) => {
      invalidateStationViews(qc)
      toast.success(isEdit ? `Updated ${saved.name}` : `Created ${saved.name}`)
      onSaved(saved)
    },
    onError: (err) => {
      if (err instanceof SaveStopped) return
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        mutation.mutate()
      }}
      className="@container grid gap-4"
    >
      <FormSection title="Station" card>
        <div className="grid gap-3 @md:grid-cols-2">
          {item?.controller_hidden ? (
            <HiddenControllerField />
          ) : (
            <DevicePicker
              label="Controller"
              required
              siteId={isEdit && !item.controller ? item.site?.id : undefined}
              value={controller}
              onChange={setController}
              info="The CPU or interface module the station is built round. Its modules share its site."
              error={
                fieldErrors.controller_id ||
                (elsewhere ? `In ${elsewhere.name} already.` : undefined)
              }
            />
          )}
          <FormText
            label="Name"
            required
            autoFocus={!isEdit && !!controllerId}
            value={name}
            onChange={(v) => {
              setNameTouched(true)
              setName(v)
            }}
            placeholder="Line-2-PLC"
            error={fieldErrors.name}
          />
          <FormSelect
            label="First slot"
            value={String(firstSlot)}
            onChange={changeFirstSlot}
            options={FIRST_SLOTS}
            info="How the vendor numbers the leftmost slot. S7-1500 and ET 200SP start at 0, S7-300 at 1."
            error={fieldErrors.first_slot}
          />
          <FormText
            label="Controller slot"
            type="number"
            inputMode="numeric"
            min={firstSlot}
            max={999}
            value={controllerSlot}
            onChange={(v) => {
              setSlotTouched(true)
              setControllerSlot(v)
            }}
            error={fieldErrors.controller_slot}
          />
        </div>
      </FormSection>

      <FormSection title="Notes" card>
        <FormText
          label="Description"
          value={description}
          onChange={setDescription}
          error={fieldErrors.description}
        />
        <FormTextarea
          label="Comments"
          hint="optional"
          value={comments}
          onChange={setComments}
          error={fieldErrors.comments}
        />
      </FormSection>

      <CustomFieldInputs
        model="station"
        value={customFields}
        onChange={setCustomFields}
      />
      <Field label="Tags" error={fieldErrors.tag_ids}>
        <TagMultiSelect
          options={tags.data?.results ?? []}
          value={tagIds}
          onChange={setTagIds}
        />
      </Field>
      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        disabled={!(controller || item?.controller_hidden) || !!elsewhere}
        submitLabel={isEdit ? "Save changes" : "Create station"}
      />
    </form>
  )
}
