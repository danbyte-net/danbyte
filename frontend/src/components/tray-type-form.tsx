import { useEffect, useMemo, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import type { TrayLevel, TrayType, TrayTypeWritePayload } from "@/lib/api"
import { useSaveObject } from "@/lib/save-object"
import { TRAY_LEVELS, invalidateTrays } from "@/lib/tray-types"
import { useSiteOptions } from "@/lib/use-site-options"
import { useMe } from "@/lib/use-me"
import { PictureRows } from "@/components/cable-lay/picture-tip"
import { CustomFieldInputs } from "@/components/custom-field-inputs"
import {
  Field,
  FormCheckbox,
  FormColor,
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
import { TypeLanesDialog } from "@/components/floorplan/lane-editor"
import {
  DEFAULT_ROWS,
  LANES_ROWS,
  LEVEL_ROWS,
} from "@/components/floorplan/lane-pictures"
import { TrayEnd } from "@/components/floorplan/tray-end"
import { runOfType } from "@/components/floorplan/tray-type-lanes"
import type { TypeShape } from "@/components/floorplan/tray-type-lanes"
import { ScopeField, useScopeState } from "@/components/local-catalog"
import { Button } from "@/components/ui/button"

const text = (n: number | null | undefined) => (n == null ? "" : String(n))
const num = (s: string) => (s.trim() === "" ? null : Number(s))

export function TrayTypeForm({
  trayType: t,
  onSaved,
  onCancel,
}: {
  trayType?: TrayType
  onSaved: (saved: TrayType) => void
  onCancel: () => void
}) {
  const isEdit = !!t
  const qc = useQueryClient()
  const { siteSeparation } = useMe()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const saveObject = useSaveObject()
  const scope = useScopeState(isEdit)
  const sites = useSiteOptions()

  const [name, setName] = useState(t?.name ?? "")
  const [kind, setKind] = useState(t?.kind ?? "")
  const [color, setColor] = useState(t?.color ?? "")
  const [level, setLevel] = useState<TrayLevel>(t?.level ?? "overhead")
  const [width, setWidth] = useState(text(t?.width_mm))
  const [side, setSide] = useState(text(t?.side_height_mm))
  const [capacity, setCapacity] = useState(text(t?.capacity))
  const [lanes, setLanes] = useState(t?.lanes ?? [])
  const [isDefault, setIsDefault] = useState(t?.is_default ?? false)
  const [site, setSite] = useState<string | null>(t?.owning_site?.id ?? null)
  const [description, setDescription] = useState(t?.description ?? "")
  const [tagIds, setTagIds] = useState<number[]>(t?.tags.map((x) => x.id) ?? [])
  const [customFields, setCustomFields] = useState<Record<string, unknown>>(
    t?.custom_fields ?? {}
  )
  const [editing, setEditing] = useState<TypeShape | null>(null)

  useEffect(() => {
    if (!t) return
    setName(t.name)
    setKind(t.kind)
    setColor(t.color)
    setLevel(t.level)
    setWidth(text(t.width_mm))
    setSide(text(t.side_height_mm))
    setCapacity(text(t.capacity))
    setLanes(t.lanes)
    setIsDefault(t.is_default)
    setSite(t.owning_site?.id ?? null)
    setDescription(t.description)
    setTagIds(t.tags.map((x) => x.id))
    setCustomFields(t.custom_fields)
    reset()
  }, [t, reset])

  const shape = useMemo<TypeShape>(
    () => ({ lanes, width_mm: num(width), side_height_mm: num(side) }),
    [lanes, width, side]
  )
  const run = useMemo(() => {
    // While a size is typed it can be anything; the drawing waits.
    const sane = (n: number | null) => (n && n >= 10 ? n : null)
    return runOfType({
      lanes: shape.lanes,
      width_mm: sane(shape.width_mm),
      side_height_mm: sane(shape.side_height_mm),
    })
  }, [shape])

  const mutation = useMutation({
    mutationFn: () => {
      const payload: TrayTypeWritePayload = {
        name: name.trim(),
        kind: kind.trim(),
        color,
        level,
        ...shape,
        capacity: num(capacity),
        is_default: isDefault,
        description: description.trim(),
        // Under site separation an entry changes its site on its page.
        ...(siteSeparation ? scope.payload : { owning_site_id: site }),
        tag_ids: tagIds,
        custom_fields: customFields,
      }
      return saveObject<TrayType>({
        objectType: "api.traytype",
        endpoint: "/api/tray-types/",
        id: t?.id,
        base: t,
        payload,
      })
    },
    onSuccess: (saved) => {
      invalidateTrays(qc)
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
      className="grid gap-4"
    >
      <FormColumns>
        <FormColumn>
          <FormSection title="Tray type" card>
            <FormText
              label="Name"
              required
              autoFocus={!isEdit}
              value={name}
              onChange={setName}
              placeholder="Overhead basket 300"
              error={fieldErrors.name}
            />
            {siteSeparation ? (
              scope.show && (
                <ScopeField
                  value={scope.scope}
                  onChange={scope.setScope}
                  error={fieldErrors.owning_site_id}
                />
              )
            ) : (
              <FormCombobox
                label="Site"
                value={site}
                onChange={setSite}
                noneLabel="All sites"
                placeholder="All sites"
                options={sites.options.map((s) => ({
                  value: s.id,
                  label: s.name,
                }))}
                error={fieldErrors.owning_site_id}
              />
            )}
            <FormCheckbox
              label="Default for new trays"
              info={<PictureRows rows={DEFAULT_ROWS} />}
              checked={isDefault}
              onChange={setIsDefault}
            />
            {fieldErrors.is_default && (
              <p className="text-xs text-destructive">
                {fieldErrors.is_default}
              </p>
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
                placeholder="Wire basket"
                error={fieldErrors.kind}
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
                label="Width (mm)"
                info="Empty: a tray of this type keeps its own."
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
              <FormColor
                label="Color"
                value={color}
                onChange={setColor}
                error={fieldErrors.color}
              />
            </div>
          </FormSection>
        </FormColumn>
      </FormColumns>

      <FormSection title="Lanes" card>
        <Field
          label={lanes.length ? "From its end" : "No lanes"}
          info={<PictureRows rows={LANES_ROWS} />}
          group
          error={fieldErrors.lanes}
        >
          <div className="grid gap-3">
            {lanes.length > 0 && (
              <div className="max-w-xl">
                <TrayEnd
                  run={run}
                  label="The tray from its end"
                  caption={(s) => `${Math.round(s.width)} mm`}
                />
              </div>
            )}
            <div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setEditing(shape)}
              >
                {lanes.length ? "Edit lanes" : "Add lanes"}
              </Button>
            </div>
          </div>
        </Field>
      </FormSection>
      <TypeLanesDialog
        shape={editing}
        onClose={() => setEditing(null)}
        onDone={(next) => {
          setLanes(next.lanes)
          setWidth(text(next.width_mm))
          setSide(text(next.side_height_mm))
        }}
      />

      <CustomFieldInputs
        model="traytype"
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
        submitLabel={isEdit ? "Save changes" : "Create tray type"}
      />
    </form>
  )
}
