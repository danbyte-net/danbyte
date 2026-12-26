import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { useOpened } from "@/lib/edit-conflict"
import { useSaveObject } from "@/lib/save-object"
import { refreshPrefixes } from "@/lib/refresh-prefixes"
import type { PrefixRole, PrefixRoleWritePayload } from "@/lib/api"
import {
  Field,
  FormColor,
  FormFooter,
  FormSection,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { ColorBadge } from "@/components/cells/color-badge"
import { ScopeField, useScopeState } from "@/components/local-catalog"

export interface PrefixRoleFormProps {
  role?: PrefixRole
  onSaved: (saved: PrefixRole) => void
  onCancel: () => void
}

export function PrefixRoleForm({
  role,
  onSaved,
  onCancel,
}: PrefixRoleFormProps) {
  const isEdit = !!role
  const qc = useQueryClient()
  const opened = useOpened(role)
  const saveObject = useSaveObject()
  const { fieldErrors, handleApiError } = useFieldErrors()
  const scope = useScopeState(isEdit)

  const [name, setName] = useState(role?.name ?? "")
  const [color, setColor] = useState(role?.color ?? "")
  const [weight, setWeight] = useState(String(role?.weight ?? 100))
  const [description, setDescription] = useState(role?.description ?? "")

  const mutation = useMutation({
    mutationFn: async () => {
      const payload: PrefixRoleWritePayload = {
        name: name.trim(),
        color,
        weight: Math.max(0, Number(weight) || 0),
        description: description.trim(),
        ...scope.payload,
      }
      return saveObject<PrefixRole>({
        objectType: "api.prefixrole",
        endpoint: "/api/prefix-roles/",
        id: role?.id,
        base: opened,
        payload,
      })
    },
    onSuccess: (saved) => {
      refreshPrefixes(qc)
      qc.invalidateQueries({ queryKey: ["prefix-roles-picker"] })
      qc.invalidateQueries({ queryKey: ["prefix-role", saved.id] })
      toast.success(isEdit ? `Updated ${saved.name}` : `Created ${saved.name}`)
      onSaved(saved)
    },
    onError: (err) => {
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
      <FormSection title="Prefix role" card>
        <FormText
          label="Name"
          required
          autoFocus={!isEdit}
          value={name}
          onChange={setName}
          placeholder="IT, OT, Management…"
          error={fieldErrors.name || fieldErrors.slug}
        />
        {scope.show && (
          <ScopeField
            value={scope.scope}
            onChange={scope.setScope}
            error={fieldErrors.owning_site_id}
          />
        )}
        <FormTextarea
          label="Description"
          value={description}
          onChange={setDescription}
          error={fieldErrors.description}
        />
      </FormSection>

      <FormSection title="Appearance" card>
        <div className="grid gap-3 @md:grid-cols-2">
          <FormColor
            label="Color"
            value={color}
            onChange={setColor}
            error={fieldErrors.color}
          />
          <FormText
            label="Weight"
            type="number"
            value={weight}
            onChange={setWeight}
            info="Lower weights sort first."
            error={fieldErrors.weight}
          />
        </div>
        <Field label="Preview">
          <div>
            <ColorBadge name={name || "Role"} color={color || undefined} />
          </div>
        </Field>
      </FormSection>
      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create role"}
      />
    </form>
  )
}
