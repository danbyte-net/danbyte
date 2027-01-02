import { useEffect, useState } from "react"
import { RackMountFields } from "@/components/rack-mount-fields"
import { CameraLensFields } from "@/components/camera-lens-fields"
import { lensDrafts, lensPayload } from "@/lib/camera-lenses"
import { deviceUpsDraft, deviceUpsPayload } from "@/lib/ups"
import { DeviceUpsFields } from "@/components/ups-type-fields"
import { rackMountDraft, rackMountPayload } from "@/lib/rack-mount"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import {
  type DeviceType,
  type DeviceTypeWritePayload,
  type DinProfile,
  type ManufacturerOption,
  type PlatformOption,
  type StationIo,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { DIN_PROFILES, PROFILE_LABELS } from "@/lib/din-geometry"
import {
  Field,
  FormCheckbox,
  FormColumn,
  FormColumns,
  FormCombobox,
  FormDate,
  FormFooter,
  FormIcon,
  FormSection,
  FormSelect,
  FormTags,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { CustomFieldInputs } from "@/components/custom-field-inputs"
import {
  lifecycleFormValue,
  lifecyclePayload,
} from "@/components/lifecycle-fields"
import {
  photoSizeOf,
  TopologyPhotoSizeSelect,
} from "@/components/topology-photo-size-select"
import { useSaveObject } from "@/lib/save-object"
import { useDcimChoices } from "@/lib/use-dcim-choices"
import { MM_INPUT as MM, mmOrNull, mmText } from "@/lib/mm-field"

export interface DeviceTypeFormProps {
  deviceType?: DeviceType
  /** Create-only: the physical spec carried over from a source type via
   * GET /api/device-types/<id>/clone/. Name/model (the identity), faceplate
   * and images start blank. */
  clone?: Partial<DeviceType>
  onSaved: (d: DeviceType) => void
  onCancel: () => void
}

// ─── I/O counts, as a PLC module's catalog lists them (#570) ───────────────

const IO_COUNTS = [
  ["di", "DI"],
  ["dq", "DQ"],
  ["ai", "AI"],
  ["aq", "AQ"],
] as const

type IoDraft = Record<"di" | "dq" | "ai" | "aq" | "voltage", string>

function ioDraft(io: StationIo | null | undefined): IoDraft {
  const n = (v?: number) => (v ? String(v) : "")
  return {
    di: n(io?.di),
    dq: n(io?.dq),
    ai: n(io?.ai),
    aq: n(io?.aq),
    voltage: io?.voltage ?? "",
  }
}

/** The draft as the API takes it: blanks and zeros dropped, null if empty. */
function ioPayload(d: IoDraft): StationIo | null {
  const out: StationIo = {}
  for (const [key] of IO_COUNTS) {
    const v = Number(d[key])
    if (d[key].trim() !== "" && Number.isFinite(v) && v > 0) out[key] = v
  }
  if (d.voltage.trim()) out.voltage = d.voltage.trim()
  return Object.keys(out).length ? out : null
}

/** The pack's count, shown faintly while the type has none of its own. */
function packIo(
  src: Pick<DeviceType, "io" | "io_effective"> | null | undefined,
  key: "di" | "dq" | "ai" | "aq"
): string {
  if (src?.io) return ""
  const v = src?.io_effective?.[key]
  return v ? String(v) : ""
}

export function DeviceTypeForm({
  deviceType,
  clone,
  onSaved,
  onCancel,
}: DeviceTypeFormProps) {
  const isEdit = !!deviceType
  // Cloneable fields read from the edit object or the clone seed; the name and
  // model deliberately read from `deviceType` only, so a clone starts blank.
  const src = deviceType ?? clone
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const saveObject = useSaveObject()

  const [name, setName] = useState(deviceType?.name ?? "")
  const [manufacturerId, setManufacturerId] = useState<string | null>(
    src?.manufacturer?.id ?? null
  )
  const [model, setModel] = useState(deviceType?.model ?? "")
  const [partNumber, setPartNumber] = useState(deviceType?.part_number ?? "")
  const [platformId, setPlatformId] = useState<string | null>(
    deviceType?.platform?.id ?? null
  )
  const [uHeight, setUHeight] = useState(
    src?.u_height != null ? String(src.u_height) : "1"
  )
  const [rackWidth, setRackWidth] = useState<"full" | "half">(
    src?.rack_width ?? "full"
  )
  const [photoSize, setPhotoSize] = useState(
    photoSizeOf(src?.topology_photo_size)
  )
  const [icon, setIcon] = useState(src?.icon ?? "")
  const [description, setDescription] = useState(src?.description ?? "")
  const [isFullDepth, setIsFullDepth] = useState(src?.is_full_depth ?? true)
  const [airflow, setAirflow] = useState<string | null>(src?.airflow || null)
  // How the hardware is cooled and the heat it gives off (#434).
  const [coolingMethod, setCoolingMethod] = useState<string | null>(
    src?.cooling_method || null
  )
  const [heatOutput, setHeatOutput] = useState(
    src?.heat_output_w != null ? String(src.heat_output_w) : ""
  )
  const [weight, setWeight] = useState(src?.weight ?? "")
  const [weightUnit, setWeightUnit] = useState(src?.weight_unit || "kg")
  const [subdeviceRole, setSubdeviceRole] = useState<string | null>(
    src?.subdevice_role || null
  )
  const [generate3d, setGenerate3d] = useState(src?.model_3d_generate ?? false)
  const [excludeUtil, setExcludeUtil] = useState(
    src?.exclude_from_utilization ?? false
  )
  // The body's size and the DIN rails it mounts on (#277).
  const [widthMm, setWidthMm] = useState(mmText(src?.width_mm))
  const [heightMm, setHeightMm] = useState(mmText(src?.height_mm))
  const [depthMm, setDepthMm] = useState(mmText(src?.depth_mm))
  const [dinProfiles, setDinProfiles] = useState<DinProfile[]>(
    src?.din_profiles ?? []
  )
  const [dinRailMm, setDinRailMm] = useState(mmText(src?.din_rail_mm))
  const [lenses, setLenses] = useState(() => lensDrafts(src?.camera))
  const [ups, setUps] = useState(() => deviceUpsDraft(src?.ups))
  const [rackMount, setRackMount] = useState(() =>
    rackMountDraft(src?.rack_mount)
  )
  const [io, setIo] = useState<IoDraft>(() => ioDraft(src?.io))
  const [tagIds, setTagIds] = useState<number[]>(
    src?.tags?.map((t) => t.id) ?? []
  )
  const [customFields, setCustomFields] = useState<Record<string, unknown>>(
    src?.custom_fields ?? {}
  )
  const [lifecycle, setLifecycle] = useState(lifecycleFormValue(src))

  useEffect(() => {
    if (!deviceType) return
    setName(deviceType.name)
    setManufacturerId(deviceType.manufacturer?.id ?? null)
    setModel(deviceType.model)
    setPartNumber(deviceType.part_number)
    setPlatformId(deviceType.platform?.id ?? null)
    setUHeight(String(deviceType.u_height))
    setRackWidth(deviceType.rack_width)
    setPhotoSize(photoSizeOf(deviceType.topology_photo_size))
    setIcon(deviceType.icon ?? "")
    setDescription(deviceType.description)
    setIsFullDepth(deviceType.is_full_depth)
    setAirflow(deviceType.airflow || null)
    setCoolingMethod(deviceType.cooling_method || null)
    setHeatOutput(
      deviceType.heat_output_w != null ? String(deviceType.heat_output_w) : ""
    )
    setWeight(deviceType.weight ?? "")
    setWeightUnit(deviceType.weight_unit || "kg")
    setSubdeviceRole(deviceType.subdevice_role || null)
    setExcludeUtil(deviceType.exclude_from_utilization ?? false)
    setGenerate3d(deviceType.model_3d_generate ?? false)
    setWidthMm(mmText(deviceType.width_mm))
    setHeightMm(mmText(deviceType.height_mm))
    setDepthMm(mmText(deviceType.depth_mm))
    setDinProfiles(deviceType.din_profiles)
    setDinRailMm(mmText(deviceType.din_rail_mm))
    setRackMount(rackMountDraft(deviceType.rack_mount))
    setLenses(lensDrafts(deviceType.camera))
    setUps(deviceUpsDraft(deviceType.ups))
    setIo(ioDraft(deviceType.io))
    setTagIds(deviceType.tags.map((t) => t.id))
    setCustomFields(deviceType.custom_fields ?? {})
    setLifecycle(lifecycleFormValue(deviceType))
    reset()
  }, [deviceType, reset])

  const manufacturers = useQuery({
    queryKey: ["manufacturers-picker"],
    queryFn: () => apiAll<ManufacturerOption>("/api/manufacturers/?picker=1"),
    staleTime: 10 * 60_000,
  })
  const platforms = useQuery({
    queryKey: ["platforms-picker"],
    queryFn: () => apiAll<PlatformOption>("/api/platforms/?picker=1"),
    staleTime: 10 * 60_000,
  })
  // Airflow's options are the model's own list (/api/dcim/choices/).
  const choices = useDcimChoices()
  const mutation = useMutation({
    mutationFn: async () => {
      const payload: DeviceTypeWritePayload = {
        name: name.trim(),
        manufacturer_id: manufacturerId,
        model: model.trim(),
        part_number: partNumber.trim(),
        platform_id: platformId,
        u_height: uHeight.trim() === "" ? 0 : Number(uHeight),
        rack_width: rackWidth,
        topology_photo_size: photoSize ?? "",
        icon,
        description: description.trim(),
        is_full_depth: isFullDepth,
        airflow: airflow ?? "",
        cooling_method: coolingMethod ?? "",
        heat_output_w: heatOutput.trim() === "" ? null : Number(heatOutput),
        weight: String(weight).trim() === "" ? null : String(weight).trim(),
        weight_unit: String(weight).trim() === "" ? "" : weightUnit,
        subdevice_role: subdeviceRole ?? "",
        exclude_from_utilization: excludeUtil,
        model_3d_generate: generate3d,
        width_mm: mmOrNull(widthMm),
        height_mm: mmOrNull(heightMm),
        depth_mm: mmOrNull(depthMm),
        din_profiles: DIN_PROFILES.filter((p) => dinProfiles.includes(p)),
        din_rail_mm: mmOrNull(dinRailMm),
        rack_mount: rackMountPayload(rackMount),
        camera: lensPayload(lenses),
        ups: deviceUpsPayload(ups),
        io: ioPayload(io),
        tag_ids: tagIds,
        custom_fields: customFields,
        ...lifecyclePayload(lifecycle),
      }
      return saveObject<DeviceType>({
        objectType: "api.devicetype",
        endpoint: "/api/device-types/",
        id: isEdit ? deviceType!.id : undefined,
        base: deviceType,
        payload,
      })
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["device-types"] })
      qc.invalidateQueries({ queryKey: ["device-types-picker"] })
      qc.invalidateQueries({ queryKey: ["device-type", saved.id] })
      // Its devices are drawn by its size in the cabinets they sit in.
      qc.invalidateQueries({ queryKey: ["cabinet-devices"] })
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
          <FormSection title="Device type" card>
            <FormText
              label="Name"
              required
              autoFocus={!isEdit}
              value={name}
              onChange={setName}
              placeholder="Catalyst 9300"
              error={fieldErrors.name}
            />
            <FormCombobox
              label="Manufacturer"
              value={manufacturerId}
              onChange={setManufacturerId}
              noneLabel="No manufacturer"
              options={(manufacturers.data?.results ?? []).map((m) => ({
                value: m.id,
                label: m.name,
              }))}
              error={fieldErrors.manufacturer_id}
              searchPlaceholder="Search manufacturers…"
              emptyText="No manufacturers."
            />
            <div className="grid gap-3 @md:grid-cols-2">
              <FormText
                label="Model"
                value={model}
                onChange={setModel}
                placeholder="C9300-48P"
                error={fieldErrors.model}
              />
              <FormText
                label="Part number"
                value={partNumber}
                onChange={setPartNumber}
                error={fieldErrors.part_number}
              />
            </div>
            <FormCombobox
              label="Platform"
              hint="optional - default OS for devices of this type"
              value={platformId}
              onChange={setPlatformId}
              options={(platforms.data?.results ?? []).map((p) => ({
                value: p.id,
                label: p.name,
              }))}
              noneLabel="No platform"
              placeholder="Select a platform…"
              searchPlaceholder="Search platforms…"
              emptyText="No platforms."
              error={fieldErrors.platform_id}
            />
          </FormSection>

          <FormSection title="Size and DIN rail" card>
            <div className="grid gap-3 @md:grid-cols-3">
              <FormText
                label="Width (mm)"
                {...MM}
                min={1}
                value={widthMm}
                onChange={setWidthMm}
                error={fieldErrors.width_mm}
              />
              <FormText
                label="Height (mm)"
                {...MM}
                min={1}
                value={heightMm}
                onChange={setHeightMm}
                error={fieldErrors.height_mm}
              />
              <FormText
                label="Depth (mm)"
                {...MM}
                min={1}
                value={depthMm}
                onChange={setDepthMm}
                error={fieldErrors.depth_mm}
              />
            </div>
            <div className="grid gap-3 @md:grid-cols-2">
              <Field label="DIN rail profiles" error={fieldErrors.din_profiles}>
                <div className="flex min-h-9 flex-wrap items-center gap-x-4 gap-y-2">
                  {DIN_PROFILES.map((p) => (
                    <FormCheckbox
                      key={p}
                      label={PROFILE_LABELS[p]}
                      checked={dinProfiles.includes(p)}
                      onChange={(on) =>
                        setDinProfiles((cur) =>
                          on ? [...cur, p] : cur.filter((x) => x !== p)
                        )
                      }
                    />
                  ))}
                </div>
              </Field>
              <FormText
                label="Rail position (mm)"
                info="Centreline below the top edge; empty = middle"
                {...MM}
                min={0}
                value={dinRailMm}
                onChange={setDinRailMm}
                placeholder="Middle"
                error={fieldErrors.din_rail_mm}
              />
            </div>
          </FormSection>

          {(dinProfiles.length > 0 || ioPayload(io) != null) && (
            <FormSection title="I/O" card>
              <div className="grid gap-3 @md:grid-cols-5">
                {IO_COUNTS.map(([key, label]) => (
                  <FormText
                    key={key}
                    label={label}
                    type="number"
                    inputMode="numeric"
                    min={0}
                    max={1024}
                    value={io[key]}
                    onChange={(v) => setIo((cur) => ({ ...cur, [key]: v }))}
                    placeholder={packIo(src, key)}
                    error={fieldErrors.io}
                  />
                ))}
                <FormText
                  label="Voltage"
                  value={io.voltage}
                  onChange={(v) => setIo((cur) => ({ ...cur, voltage: v }))}
                  placeholder={src?.io_effective?.voltage ?? "24 V DC"}
                />
              </div>
            </FormSection>
          )}

          <RackMountFields
            value={rackMount}
            onChange={setRackMount}
            zeroU={uHeight.trim() === "" || Number(uHeight) === 0}
            error={fieldErrors.rack_mount}
          />

          <CameraLensFields
            value={lenses}
            onChange={setLenses}
            error={fieldErrors.camera}
          />

          <FormSection title="Notes" card>
            <FormTextarea
              label="Description"
              value={description}
              onChange={setDescription}
              error={fieldErrors.description}
            />
          </FormSection>
        </FormColumn>

        <FormColumn>
          <FormSection title="Chassis" card>
            <div className="grid gap-3 @md:grid-cols-2">
              <FormText
                label="Rack units (U)"
                type="number"
                value={uHeight}
                onChange={setUHeight}
                hint="0 for non-rack"
                error={fieldErrors.u_height}
              />
              <FormSelect
                label="Rack width"
                hint="half = two per U"
                value={rackWidth}
                onChange={(v) => setRackWidth(v === "half" ? "half" : "full")}
                options={[
                  { value: "full", label: "Full width (19″)" },
                  { value: "half", label: "Half width (2 side-by-side)" },
                ]}
                error={fieldErrors.rack_width}
              />
            </div>
            <div className="grid gap-3 @md:grid-cols-2">
              <TopologyPhotoSizeSelect
                value={photoSize}
                onChange={setPhotoSize}
                error={fieldErrors.topology_photo_size}
              />
              <FormIcon
                label="Icon"
                hint="blank uses the role's"
                value={icon}
                onChange={setIcon}
                error={fieldErrors.icon}
              />
            </div>
            <div className="grid gap-3 @md:grid-cols-2">
              <FormSelect
                label="Airflow"
                hint="optional"
                value={airflow}
                onChange={setAirflow}
                noneLabel="Unspecified"
                placeholder="Unspecified"
                options={choices.airflow}
                error={fieldErrors.airflow}
              />
              <div className="grid grid-cols-[1fr_90px] gap-2">
                <FormText
                  label="Weight"
                  type="number"
                  value={String(weight)}
                  onChange={setWeight}
                  hint="optional"
                  error={fieldErrors.weight}
                />
                <FormSelect
                  label="Unit"
                  value={weightUnit}
                  onChange={(v) => v && setWeightUnit(v)}
                  options={[
                    { value: "kg", label: "kg" },
                    { value: "g", label: "g" },
                    { value: "lb", label: "lb" },
                    { value: "oz", label: "oz" },
                  ]}
                />
              </div>
            </div>
            <div className="grid gap-3 @md:grid-cols-2">
              <FormSelect
                label="Cooling"
                info="Blank reads as air. Devices of the type take it unless they set their own."
                value={coolingMethod}
                onChange={setCoolingMethod}
                noneLabel="Unspecified"
                placeholder="Unspecified"
                options={choices.cooling_method}
                error={fieldErrors.cooling_method}
              />
              <FormText
                label="Heat output (W)"
                hint="optional"
                info="The heat it gives off, where that is not its allocated draw. Blank counts the draw."
                type="number"
                min={0}
                value={heatOutput}
                onChange={setHeatOutput}
                error={fieldErrors.heat_output_w}
              />
            </div>
            <FormSelect
              label="Subdevice role"
              hint="optional - chassis nesting"
              value={subdeviceRole}
              onChange={setSubdeviceRole}
              noneLabel="Neither"
              placeholder="Neither"
              options={[
                { value: "parent", label: "Parent (chassis with device bays)" },
                {
                  value: "child",
                  label: "Child (installs into a parent's bay)",
                },
              ]}
              error={fieldErrors.subdevice_role}
            />
            <div className="flex flex-wrap gap-x-6 gap-y-2">
              <FormCheckbox
                label="Full depth"
                hint="occupies both rack faces"
                checked={isFullDepth}
                onChange={setIsFullDepth}
              />
              <FormCheckbox
                label="Exclude from utilization"
                hint="blanking panels, cable management"
                checked={excludeUtil}
                onChange={setExcludeUtil}
              />
              <FormCheckbox
                label="Generate 3D model"
                hint="from its ports and bays, while it has no model"
                checked={generate3d}
                onChange={setGenerate3d}
              />
            </div>
          </FormSection>

          <FormSection title="Lifecycle" card>
            <p className="text-[11px] text-muted-foreground">
              All optional. Release + end of support draw the lifetime bar; the
              worst passed milestone sets the badge.
            </p>
            <div className="grid gap-3 @md:grid-cols-2">
              <FormDate
                label="Released"
                value={lifecycle.release_date}
                onChange={(v) =>
                  setLifecycle({ ...lifecycle, release_date: v })
                }
                hint="GA / first ship"
                error={fieldErrors.release_date}
              />
              <FormDate
                label="End of sale"
                value={lifecycle.end_of_sale}
                onChange={(v) => setLifecycle({ ...lifecycle, end_of_sale: v })}
                error={fieldErrors.end_of_sale}
              />
              <FormDate
                label="End of security updates"
                value={lifecycle.end_of_security_updates}
                onChange={(v) =>
                  setLifecycle({ ...lifecycle, end_of_security_updates: v })
                }
                error={fieldErrors.end_of_security_updates}
              />
              <FormDate
                label="End of support (EoL)"
                value={lifecycle.end_of_support}
                onChange={(v) =>
                  setLifecycle({ ...lifecycle, end_of_support: v })
                }
                error={fieldErrors.end_of_support}
              />
            </div>
            <FormText
              label="Vendor notice URL"
              value={lifecycle.lifecycle_url}
              onChange={(v) => setLifecycle({ ...lifecycle, lifecycle_url: v })}
              placeholder="https://vendor.example.com/eol/…"
              error={fieldErrors.lifecycle_url}
            />
          </FormSection>

          <DeviceUpsFields
            value={ups}
            onChange={setUps}
            error={fieldErrors.ups}
          />
        </FormColumn>
      </FormColumns>

      <FormTags
        label="Tags"
        value={tagIds}
        onChange={setTagIds}
        error={fieldErrors.tag_ids}
      />
      <CustomFieldInputs
        model="devicetype"
        value={customFields}
        onChange={setCustomFields}
      />
      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create device type"}
      />
    </form>
  )
}
