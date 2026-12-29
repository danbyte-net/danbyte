import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { ApiError, itemErrors } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  CableType,
  CableTypeWritePayload,
  ManufacturerOption,
} from "@/lib/api"
import {
  FormColumn,
  FormColumns,
  FormCombobox,
  FormFooter,
  FormSection,
  FormSelect,
  FormTags,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { CableTypeParts } from "@/components/cable-type-parts"
import { CustomFieldInputs } from "@/components/custom-field-inputs"
import { invalidateCableTypes, partDraft } from "@/lib/cable-types"
import type { PartDraft } from "@/lib/cable-types"
import { isFiberType } from "@/lib/fiber"
import { useSaveObject } from "@/lib/save-object"
import { useDcimChoices } from "@/lib/use-dcim-choices"

const PROFILES = [
  { value: "round", label: "Round" },
  { value: "zipcord", label: "Zip cord" },
  { value: "ribbon", label: "Ribbon" },
]

const text = (n: number | null | undefined) => (n == null ? "" : String(n))
const num = (s: string) => (s.trim() === "" ? null : Number(s))

export interface CableTypeFormProps {
  cableType?: CableType
  onSaved: (saved: CableType) => void
  onCancel: () => void
}

export function CableTypeForm({
  cableType: t,
  onSaved,
  onCancel,
}: CableTypeFormProps) {
  const isEdit = !!t
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const saveObject = useSaveObject()
  const choices = useDcimChoices()

  const [name, setName] = useState(t?.name ?? "")
  const [manufacturerId, setManufacturerId] = useState<string | null>(
    t?.manufacturer?.id ?? null
  )
  const [medium, setMedium] = useState(t?.medium ?? "")
  const [diameter, setDiameter] = useState(text(t?.outer_diameter_mm))
  const [bend, setBend] = useState(text(t?.min_bend_mm))
  const [fibres, setFibres] = useState(text(t?.fiber_count))
  const [profile, setProfile] = useState<CableType["profile"]>(t?.profile ?? "")
  const [count, setCount] = useState(text(t?.count))
  const [pitch, setPitch] = useState(text(t?.pitch_mm))
  const [description, setDescription] = useState(t?.description ?? "")
  const [parts, setParts] = useState<PartDraft[]>(t?.parts.map(partDraft) ?? [])
  const [partErrors, setPartErrors] = useState<unknown[]>()
  const [tagIds, setTagIds] = useState<number[]>(t?.tags.map((x) => x.id) ?? [])
  const [customFields, setCustomFields] = useState<Record<string, unknown>>(
    t?.custom_fields ?? {}
  )

  useEffect(() => {
    if (!t) return
    setName(t.name)
    setManufacturerId(t.manufacturer?.id ?? null)
    setMedium(t.medium)
    setDiameter(text(t.outer_diameter_mm))
    setBend(text(t.min_bend_mm))
    setFibres(text(t.fiber_count))
    setProfile(t.profile)
    setCount(text(t.count))
    setPitch(text(t.pitch_mm))
    setDescription(t.description)
    setParts(t.parts.map(partDraft))
    setPartErrors(undefined)
    setTagIds(t.tags.map((x) => x.id))
    setCustomFields(t.custom_fields)
    reset()
  }, [t, reset])

  const manufacturers = useQuery({
    queryKey: ["manufacturers-picker"],
    queryFn: () => apiAll<ManufacturerOption>("/api/manufacturers/?picker=1"),
    staleTime: 10 * 60_000,
  })

  const fibre = isFiberType(medium)
  // Rows nothing is filled in are left out.
  const filled = parts.filter(
    (p) => p.part_number.trim() || p.length || p.color
  )

  const mutation = useMutation({
    mutationFn: async () => {
      setParts(filled)
      setPartErrors(undefined)
      const payload: CableTypeWritePayload = {
        name: name.trim(),
        manufacturer_id: manufacturerId,
        medium,
        outer_diameter_mm: num(diameter),
        min_bend_mm: num(bend),
        fiber_count: fibre ? num(fibres) : null,
        profile,
        count: profile === "ribbon" ? num(count) : null,
        pitch_mm: num(pitch),
        description: description.trim(),
        parts: filled.map((p) => ({
          ...(p.id && { id: p.id }),
          part_number: p.part_number.trim(),
          length: p.length || null,
          length_unit: p.length_unit,
          color: p.color,
        })),
        tag_ids: tagIds,
        custom_fields: customFields,
      }
      return saveObject<CableType>({
        objectType: "api.cabletype",
        endpoint: "/api/cable-types/",
        id: t?.id,
        base: t,
        payload,
      })
    },
    onSuccess: (saved) => {
      invalidateCableTypes(qc)
      // A cable shows its type's name, medium and sizes.
      void qc.invalidateQueries({ queryKey: ["cables"] })
      void qc.invalidateQueries({ queryKey: ["cable"] })
      toast.success(isEdit ? `Updated ${saved.name}` : `Created ${saved.name}`)
      onSaved(saved)
    },
    onError: (err) => {
      if (err instanceof ApiError && err.body && typeof err.body === "object")
        setPartErrors(
          itemErrors((err.body as { parts?: unknown }).parts) ?? undefined
        )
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
      className="grid gap-4"
    >
      <FormColumns>
        <FormColumn>
          <FormSection title="Cable type" card>
            <FormText
              label="Name"
              required
              autoFocus={!isEdit}
              value={name}
              onChange={setName}
              placeholder="Cat6A patch"
              error={fieldErrors.name}
            />
            <FormCombobox
              label="Manufacturer"
              hint="optional"
              value={manufacturerId}
              onChange={setManufacturerId}
              noneLabel="No manufacturer"
              placeholder="Pick a manufacturer"
              emptyText="No manufacturers."
              options={(manufacturers.data?.results ?? []).map((m) => ({
                value: m.id,
                label: m.name,
              }))}
              error={fieldErrors.manufacturer_id}
            />
            <FormTextarea
              label="Description"
              value={description}
              onChange={setDescription}
              error={fieldErrors.description}
            />
          </FormSection>
        </FormColumn>

        <FormColumn>
          <FormSection title="Cable" card>
            <FormCombobox
              label="Medium"
              required
              value={medium || null}
              onChange={(v) => setMedium(v ?? "")}
              placeholder="Pick a medium"
              searchPlaceholder="Search media…"
              emptyText="No media."
              options={choices.cable_types}
              error={fieldErrors.medium}
            />
            <div className="grid grid-cols-2 gap-3">
              <FormText
                label="Outer diameter (mm)"
                type="number"
                value={diameter}
                onChange={setDiameter}
                error={fieldErrors.outer_diameter_mm}
              />
              <FormText
                label="Minimum bend radius (mm)"
                info="For the installed cable. Data sheets often give a second, larger value for pulling it in."
                type="number"
                value={bend}
                onChange={setBend}
                error={fieldErrors.min_bend_mm}
              />
            </div>
            {fibre && (
              <FormText
                label="Fibres"
                type="number"
                value={fibres}
                onChange={setFibres}
                error={fieldErrors.fiber_count}
              />
            )}
          </FormSection>
          <FormSection
            title="More"
            card
            collapsible
            hasValues={!!(profile || pitch)}
          >
            <div className="grid grid-cols-2 gap-3">
              <FormSelect
                label="Profile"
                value={profile || null}
                onChange={(v) => setProfile((v ?? "") as CableType["profile"])}
                noneLabel={fibre ? "Usual (zip cord)" : "Usual (round)"}
                options={PROFILES}
                error={fieldErrors.profile}
              />
              {profile === "ribbon" && (
                <FormText
                  label="Jackets side by side"
                  type="number"
                  value={count}
                  onChange={setCount}
                  error={fieldErrors.count}
                />
              )}
              <FormText
                label="Pitch (mm)"
                info="From the middle of one jacket to the middle of the next."
                type="number"
                value={pitch}
                onChange={setPitch}
                error={fieldErrors.pitch_mm}
              />
            </div>
          </FormSection>
        </FormColumn>
      </FormColumns>

      <FormSection title="Sold in" card>
        <CableTypeParts
          value={parts}
          onChange={(next) => {
            setParts(next)
            setPartErrors(undefined)
          }}
          errors={partErrors}
        />
        {fieldErrors.parts && !partErrors && (
          <p className="text-xs text-destructive">{fieldErrors.parts}</p>
        )}
      </FormSection>

      <CustomFieldInputs
        model="cabletype"
        value={customFields}
        onChange={setCustomFields}
      />
      <FormTags
        label="Tags"
        value={tagIds}
        onChange={setTagIds}
        error={fieldErrors.tag_ids}
      />

      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create cable type"}
      />
    </form>
  )
}
