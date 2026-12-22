import { useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import type {
  IoProtocol,
  IoSystem,
  IoSystemWritePayload,
  TagOption,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { IO_PROTOCOLS, invalidateIoViews } from "@/lib/io-systems"
import { SaveStopped, useOpened } from "@/lib/edit-conflict"
import { useSaveObject } from "@/lib/save-object"
import { TagMultiSelect } from "@/components/cells/tag-multi-select"
import { CustomFieldInputs } from "@/components/custom-field-inputs"
import { DevicePicker } from "@/components/device-picker"
import {
  Field,
  FormFooter,
  FormSelect,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { HiddenControllerField } from "@/components/hidden-controller"

/** Create or edit an I/O system (#570): the controller, the bus and the
 * number the PLC project gives it. Its devices are added on its table. */
export function IoSystemForm({
  item,
  controllerId,
  siteId,
  onSaved,
  onCancel,
}: {
  item?: IoSystem
  /** A new system's controller, picked already. */
  controllerId?: string | null
  /** Offer controllers at this site only. */
  siteId?: string | null
  onSaved: (s: IoSystem) => void
  onCancel: () => void
}) {
  const isEdit = !!item
  const qc = useQueryClient()
  const opened = useOpened(item, "/api/io-systems/")
  const saveObject = useSaveObject()
  const { fieldErrors, handleApiError } = useFieldErrors()
  const [controller, setController] = useState<string | null>(
    item?.controller?.id ?? controllerId ?? null
  )
  const [name, setName] = useState(item?.name ?? "")
  const [protocol, setProtocol] = useState<IoProtocol>(
    item?.protocol ?? "profinet"
  )
  const [number, setNumber] = useState(
    item?.number != null ? String(item.number) : ""
  )
  const [description, setDescription] = useState(item?.description ?? "")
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

  const mutation = useMutation({
    mutationFn: () => {
      const payload: IoSystemWritePayload = {
        name: name.trim(),
        protocol,
        number: number.trim() === "" ? null : Number(number),
        description: description.trim(),
        custom_fields: customFields,
        tag_ids: tagIds,
      }
      if (controller && controller !== item?.controller?.id)
        payload.controller_id = controller
      return saveObject<IoSystem>({
        objectType: "api.iosystem",
        endpoint: "/api/io-systems/",
        id: item?.id,
        base: opened,
        payload,
      })
    },
    onSuccess: (saved) => {
      invalidateIoViews(qc)
      toast.success(isEdit ? `Updated ${saved.name}` : `Created ${saved.name}`)
      onSaved(saved)
    },
    onError: (err) => {
      if (err instanceof SaveStopped) return
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  // One save at a time: a second submit can come before `isPending` renders.
  const saving = useRef(false)
  const submit = () => {
    if (saving.current) return
    saving.current = true
    mutation.mutate(undefined, { onSettled: () => (saving.current = false) })
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
      className="grid gap-4"
    >
      <div className="grid grid-cols-2 gap-3">
        <FormText
          label="Name"
          required
          autoFocus
          value={name}
          onChange={setName}
          placeholder="Line 2"
          error={fieldErrors.name}
        />
        {item?.controller_hidden ? (
          <HiddenControllerField />
        ) : (
          <DevicePicker
            label="Controller"
            required
            siteId={siteId}
            value={controller}
            onChange={setController}
            info="The CPU or interface module that runs the I/O system. Its I/O devices share its site."
            error={fieldErrors.controller_id}
          />
        )}
        <FormSelect
          label="Protocol"
          value={protocol}
          onChange={(v) => setProtocol((v as IoProtocol | null) ?? "profinet")}
          options={IO_PROTOCOLS}
          error={fieldErrors.protocol}
        />
        <FormText
          label="Number"
          type="number"
          inputMode="numeric"
          min={0}
          value={number}
          onChange={setNumber}
          placeholder="100"
          info="The I/O system's number in the PLC project."
          error={fieldErrors.number}
        />
      </div>
      <FormText
        label="Description"
        value={description}
        onChange={setDescription}
        error={fieldErrors.description}
      />
      <CustomFieldInputs
        model="iosystem"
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
        disabled={!name.trim() || !(controller || item?.controller_hidden)}
        submitLabel={isEdit ? "Save changes" : "Create I/O system"}
      />
    </form>
  )
}

/** The form in a dialog. Mount it only while it is open. */
export function IoSystemDialog({
  onClose,
  ...form
}: {
  item?: IoSystem
  controllerId?: string | null
  siteId?: string | null
  onClose: () => void
}) {
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="xl">
        <DialogHeader>
          <DialogTitle>
            {form.item ? `Edit ${form.item.name}` : "Add I/O system"}
          </DialogTitle>
        </DialogHeader>
        <IoSystemForm {...form} onSaved={onClose} onCancel={onClose} />
      </DialogContent>
    </Dialog>
  )
}
