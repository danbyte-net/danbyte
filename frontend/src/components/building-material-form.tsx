import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import type {
  BuildingMaterial,
  BuildingMaterialWritePayload,
  MaterialTexture,
} from "@/lib/api"
import { TEXTURES } from "@/lib/building-materials"
import {
  FormColor,
  FormFooter,
  FormSection,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { MaterialSwatch } from "@/components/material-swatch"
import { useOpened } from "@/lib/edit-conflict"
import { useSaveObject } from "@/lib/save-object"

export interface BuildingMaterialFormProps {
  material?: BuildingMaterial
  onSaved: (saved: BuildingMaterial) => void
  onCancel: () => void
}

export function BuildingMaterialForm({
  material,
  onSaved,
  onCancel,
}: BuildingMaterialFormProps) {
  const isEdit = !!material
  const qc = useQueryClient()
  const { fieldErrors, handleApiError } = useFieldErrors()
  const opened = useOpened(material)
  const saveObject = useSaveObject()

  const [name, setName] = useState(material?.name ?? "")
  const [color, setColor] = useState(material?.color ?? "")
  const [texture, setTexture] = useState<MaterialTexture>(
    material?.texture ?? "plain"
  )
  const [thickness, setThickness] = useState(
    String(material?.thickness_mm ?? "")
  )
  const [description, setDescription] = useState(material?.description ?? "")

  const mutation = useMutation({
    mutationFn: async () => {
      const payload: BuildingMaterialWritePayload = {
        name: name.trim(),
        color,
        texture,
        thickness_mm: thickness.trim() ? Number(thickness) : null,
        description: description.trim(),
      }
      return saveObject<BuildingMaterial>({
        objectType: "api.buildingmaterial",
        endpoint: "/api/building-materials/",
        id: material?.id,
        base: opened,
        payload,
      })
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["building-materials"] })
      qc.invalidateQueries({ queryKey: ["building-materials-picker"] })
      qc.invalidateQueries({ queryKey: ["building-material", saved.id] })
      qc.invalidateQueries({ queryKey: ["floor-plan-contents"] })
      qc.invalidateQueries({ queryKey: ["floor-plan-scene"] })
      qc.invalidateQueries({ queryKey: ["floor-plan"] })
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
      <FormSection title="Building material" card>
        <FormText
          label="Name"
          required
          autoFocus={!isEdit}
          value={name}
          onChange={setName}
          placeholder="Concrete"
          error={fieldErrors.name || fieldErrors.slug}
        />
        <FormTextarea
          label="Description"
          value={description}
          onChange={setDescription}
          error={fieldErrors.description}
        />
      </FormSection>

      <FormSection title="Appearance" card>
        <div className="grid gap-3 @md:grid-cols-3">
          <FormColor
            label="Color"
            value={color}
            onChange={setColor}
            error={fieldErrors.color}
          />
          <FormSelect
            label="Texture"
            value={texture}
            onChange={(v) => setTexture((v as MaterialTexture) || "plain")}
            options={TEXTURES.map((t) => ({
              value: t.value,
              label: (
                <span className="inline-flex items-center gap-2">
                  <MaterialSwatch material={{ texture: t.value, color }} />
                  {t.label}
                </span>
              ),
            }))}
            error={fieldErrors.texture}
          />
          <FormText
            label="Thickness (mm)"
            info="Walls and ceilings of this material are this thick when they have no thickness of their own."
            type="number"
            min={5}
            max={5000}
            value={thickness}
            onChange={setThickness}
            error={fieldErrors.thickness_mm}
          />
        </div>
      </FormSection>
      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create building material"}
      />
    </form>
  )
}
