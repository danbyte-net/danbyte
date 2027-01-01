import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import type {
  CableTray,
  FloorPlanTrayWritePayload,
  TrayLevel,
  TrayType,
} from "@/lib/api"
import { useSaveObject } from "@/lib/save-object"
import { TRAY_LEVELS, invalidateTrays, typeValues } from "@/lib/tray-types"
import { PictureRows } from "@/components/cable-lay/picture-tip"
import { LEVEL_ROWS } from "@/components/floorplan/lane-pictures"
import {
  FormCheckbox,
  FormColor,
  FormColumn,
  FormColumns,
  FormFooter,
  FormSection,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { TrayTypeSelect } from "@/components/tray-type-select"

const text = (n: number | null | undefined) => (n == null ? "" : String(n))
const num = (s: string) => (s.trim() === "" ? null : Number(s))

/** What a tray is. Where it runs is drawn on its floor plan. */
export function CableTrayForm({
  tray: t,
  onSaved,
  onCancel,
}: {
  tray: CableTray
  onSaved: () => void
  onCancel: () => void
}) {
  const qc = useQueryClient()
  const { fieldErrors, handleApiError } = useFieldErrors()
  const saveObject = useSaveObject()
  const [name, setName] = useState(t.name)
  const [type, setType] = useState<{ id: string; name: string } | null>(
    t.tray_type
  )
  /** A type chosen here that has lanes, for a run that has its own. */
  const [lanesOf, setLanesOf] = useState<TrayType | null>(null)
  const [replace, setReplace] = useState(false)
  const [kind, setKind] = useState(t.kind)
  const [color, setColor] = useState(t.color)
  const [level, setLevel] = useState<TrayLevel>(t.level)
  const [elevation, setElevation] = useState(text(t.elevation_mm))
  const [width, setWidth] = useState(text(t.width_mm))
  const [side, setSide] = useState(text(t.side_height_mm))
  const [capacity, setCapacity] = useState(text(t.capacity))
  const [description, setDescription] = useState(t.description)

  const pickType = (next: TrayType | null) => {
    setType(next)
    setReplace(false)
    setLanesOf(
      next && next.id !== t.tray_type?.id && next.lanes.length ? next : null
    )
    if (!next) return
    const v = typeValues(next)
    setLevel(v.level)
    if (v.kind) setKind(v.kind)
    if (v.color) setColor(v.color)
    if (v.width_mm) setWidth(text(v.width_mm))
    if (v.side_height_mm) setSide(text(v.side_height_mm))
    if (v.capacity) setCapacity(text(v.capacity))
  }

  const save = useMutation({
    mutationFn: () => {
      const changed = (type?.id ?? null) !== (t.tray_type?.id ?? null)
      const payload: FloorPlanTrayWritePayload = {
        name: name.trim(),
        ...(changed ? { tray_type_id: type?.id ?? null } : {}),
        ...(changed && replace ? { replace_lanes: true } : {}),
        kind: kind.trim(),
        color,
        level,
        elevation_mm: num(elevation),
        width_mm: num(width),
        side_height_mm: num(side),
        capacity: num(capacity),
        description: description.trim(),
      }
      return saveObject<CableTray>({
        objectType: "api.floorplantray",
        endpoint: "/api/floor-plan-trays/",
        id: t.id,
        base: t,
        payload,
      })
    },
    onSuccess: (saved) => {
      invalidateTrays(qc)
      toast.success(`Updated ${saved.name}`)
      onSaved()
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
        save.mutate()
      }}
      className="grid gap-4"
    >
      <FormColumns>
        <FormColumn>
          <FormSection title="Cable tray" card>
            <FormText
              label="Name"
              required
              value={name}
              onChange={setName}
              error={fieldErrors.name}
            />
            <TrayTypeSelect
              value={type}
              site={t.site?.id}
              onPick={pickType}
              error={fieldErrors.tray_type_id}
            />
            {lanesOf && t.lane_names.length > 0 && (
              <FormCheckbox
                label="Replace the lanes of its run too"
                info={`The run has ${t.lane_names.join(", ")}. The type has ${lanesOf.lanes.map((l) => l.name).join(", ")}.`}
                checked={replace}
                onChange={setReplace}
              />
            )}
            <FormTextarea
              label="Description"
              value={description}
              onChange={setDescription}
              error={fieldErrors.description}
            />
          </FormSection>
        </FormColumn>
        <FormColumn>
          <FormSection title="Tray" card>
            <div className="grid grid-cols-2 gap-3">
              <FormText
                label="Kind"
                value={kind}
                onChange={setKind}
                error={fieldErrors.kind}
              />
              <FormColor
                label="Color"
                value={color}
                onChange={setColor}
                error={fieldErrors.color}
              />
              <FormSelect
                label="Level"
                info={<PictureRows rows={LEVEL_ROWS} />}
                value={level}
                onChange={(v) => v && setLevel(v as TrayLevel)}
                options={[...TRAY_LEVELS]}
                error={fieldErrors.level}
              />
              <FormText
                label="Elevation (mm)"
                info="Height above the floor. Empty: from the level."
                type="number"
                value={elevation}
                onChange={setElevation}
                error={fieldErrors.elevation_mm}
              />
              <FormText
                label="Width (mm)"
                type="number"
                value={width}
                onChange={setWidth}
                error={fieldErrors.width_mm}
              />
              <FormText
                label="Side height (mm)"
                type="number"
                value={side}
                onChange={setSide}
                error={fieldErrors.side_height_mm}
              />
              <FormText
                label="Capacity (cables)"
                type="number"
                value={capacity}
                onChange={setCapacity}
                error={fieldErrors.capacity}
              />
            </div>
          </FormSection>
        </FormColumn>
      </FormColumns>
      <FormFooter
        onCancel={onCancel}
        submitting={save.isPending}
        submitLabel="Save changes"
      />
    </form>
  )
}
