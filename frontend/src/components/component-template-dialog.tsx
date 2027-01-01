import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import {
  api,
  bytesToUnit,
  INVENTORY_KIND_OPTIONS,
  unitToBytes,
} from "@/lib/api"
import { patchVersioned, useRowVersion } from "@/lib/edit-conflict"
import { apiAll } from "@/lib/api-all"
import type {
  ComponentTemplateBase,
  ComponentTemplateWritePayload,
  CoolingIntakeTemplate,
  DcimChoice,
  FrontPortTemplate,
  InterfaceTemplate,
  PowerOutletTemplate,
  PowerPortTemplate,
  RearPortTemplate,
  StorageUnit,
} from "@/lib/api"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Field,
  FormCheckbox,
  FormCombobox,
  FormFooter,
  FormSelect,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { expandNameRange } from "@/lib/name-range"
import { useDcimChoices } from "@/lib/use-dcim-choices"
import { PartHardwareFields } from "@/components/part-hardware-fields"

/** The nine device-type component-template kinds, one dialog for all. */
export type TemplateKind =
  | "interface"
  | "console-port"
  | "console-server-port"
  | "power-port"
  | "power-outlet"
  | "cooling-intake"
  | "cooling-outflow"
  | "rear-port"
  | "front-port"
  | "aux-port"
  | "antenna"
  | "module-bay"
  | "device-bay"
  | "inventory-item"

export const TEMPLATE_ENDPOINT: Record<TemplateKind, string> = {
  interface: "interface-templates",
  "console-port": "console-port-templates",
  "console-server-port": "console-server-port-templates",
  "power-port": "power-port-templates",
  "power-outlet": "power-outlet-templates",
  "cooling-intake": "cooling-intake-templates",
  "cooling-outflow": "cooling-outflow-templates",
  "rear-port": "rear-port-templates",
  "front-port": "front-port-templates",
  "aux-port": "aux-port-templates",
  antenna: "antenna-templates",
  "module-bay": "module-bay-templates",
  "device-bay": "device-bay-templates",
  "inventory-item": "inventory-item-templates",
}

export const TEMPLATE_QUERY_KEY: Record<TemplateKind, string> = {
  interface: "dt-interface-templates",
  "console-port": "dt-console-port-templates",
  "console-server-port": "dt-console-server-port-templates",
  "power-port": "dt-power-port-templates",
  "power-outlet": "dt-power-outlet-templates",
  "cooling-intake": "dt-cooling-intake-templates",
  "cooling-outflow": "dt-cooling-outflow-templates",
  "rear-port": "dt-rear-port-templates",
  "front-port": "dt-front-port-templates",
  "aux-port": "dt-aux-port-templates",
  antenna: "dt-antenna-templates",
  "module-bay": "dt-module-bay-templates",
  "device-bay": "dt-device-bay-templates",
  "inventory-item": "dt-inventory-item-templates",
}

export const TEMPLATE_NOUN: Record<TemplateKind, string> = {
  interface: "interface template",
  "console-port": "console port template",
  "console-server-port": "console server port template",
  "power-port": "power port template",
  "power-outlet": "power outlet template",
  "cooling-intake": "cooling intake template",
  "cooling-outflow": "cooling outflow template",
  "rear-port": "rear port template",
  "front-port": "front port template",
  "aux-port": "aux port template",
  antenna: "antenna template",
  "module-bay": "module bay template",
  "device-bay": "device bay template",
  "inventory-item": "inventory item template",
}

/** Union-ish row shape so one dialog/table can hold any of the 7 kinds -
 * the per-kind extras are simply absent on the kinds that lack them. */
export type AnyTemplate = ComponentTemplateBase &
  Partial<
    Pick<
      InterfaceTemplate,
      "enabled" | "mgmt_only" | "combo_group" | "stack_port"
    >
  > &
  Partial<{ poe_mode: string; poe_type: string }> &
  Partial<Pick<PowerPortTemplate, "maximum_draw" | "allocated_draw">> &
  Partial<Pick<PowerOutletTemplate, "power_port_template" | "feed_leg">> &
  Partial<Pick<RearPortTemplate, "positions">> &
  Partial<
    Pick<FrontPortTemplate, "rear_port_template" | "rear_port_position">
  > &
  Partial<{
    label: string
    position: string
    group: string
    default_module_type: { id: string; name: string } | null
    /** Part numbers of the module types that fit the bay. */
    suggested_modules: string[]
  }> & // module-bay
  Partial<{
    antenna_type: string
    gain_dbi: string | null
    bands: string[]
    polarization: string
    connector: string
    direct_mount: boolean
  }> & // antenna
  Partial<{
    manufacturer: { id: string; name: string } | null
    part_id: string
  }> & // inventory-item
  Partial<{
    connector_display: string
    diameter_mm: number | null
    max_flow_lpm: string | null
    intake_template: { id: string; name: string } | null
  }> // cooling intake / outflow

/** Template kinds a MODULE type carries besides interfaces and power ports:
 * a patch-panel insert's rear and front ports (#544). Served at
 * ``/api/module-<kind>-templates/``, filtered by ``?module_type=``. */
export type ModuleTemplateKind = "rear-port" | "front-port"

export const MODULE_TEMPLATE_QUERY_KEY: Record<ModuleTemplateKind, string> = {
  "rear-port": "mt-rear-port-templates",
  "front-port": "mt-front-port-templates",
}

/** Endpoint, query key and owner filter of a template kind on its owner: a
 * device type, or a module type (``moduleTypeId``). */
export function templateOwner(
  kind: TemplateKind,
  ownerId: string,
  moduleType = false
) {
  if (moduleType) {
    return {
      endpoint: `/api/module-${TEMPLATE_ENDPOINT[kind]}/`,
      queryKey: [
        MODULE_TEMPLATE_QUERY_KEY[kind as ModuleTemplateKind],
        ownerId,
      ] as const,
      filter: `module_type=${ownerId}`,
    }
  }
  return {
    endpoint: `/api/${TEMPLATE_ENDPOINT[kind]}/`,
    queryKey: [TEMPLATE_QUERY_KEY[kind], ownerId] as const,
    filter: `device_type=${ownerId}`,
  }
}

const FEED_LEG_OPTIONS = [
  { value: "A", label: "Leg A" },
  { value: "B", label: "Leg B" },
  { value: "C", label: "Leg C" },
]

export interface ComponentTemplateDialogProps {
  kind: TemplateKind
  /** The owner's id: a device type's, or a module type's with `moduleType`. */
  deviceTypeId: string
  /** The owner is a module type (rear and front ports only, #544). */
  moduleType?: boolean
  /** Present → edit mode; absent → create. */
  template?: AnyTemplate | null
  open: boolean
  onOpenChange: (open: boolean) => void
}

// Create/edit dialog shared by all seven component-template tables - common
// name/description plus the kind's extras. Templates are stamped onto every
// new device of the type.
//
// A name may contain one [a-b] range - "GigabitEthernet{position}/0/[1-24]"
// creates 24 templates in one go. Expansion happens client-side on create;
// {position} stays in the stored name and resolves per stack member when
// components are stamped (1 for standalone devices, {position:0} for
// vendors that count from 0).
export function ComponentTemplateDialog({
  kind,
  deviceTypeId,
  moduleType = false,
  template,
  open,
  onOpenChange,
}: ComponentTemplateDialogProps) {
  const owner = templateOwner(kind, deviceTypeId, moduleType)
  const rearOwner = templateOwner("rear-port", deviceTypeId, moduleType)
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const choices = useDcimChoices()

  const [name, setName] = useState("")
  const [type, setType] = useState("")
  const [description, setDescription] = useState("")
  // Interface extras
  const [enabled, setEnabled] = useState(true)
  const [mgmtOnly, setMgmtOnly] = useState(false)
  const [stackPort, setStackPort] = useState(false)
  const [comboGroup, setComboGroup] = useState("")
  const [poeMode, setPoeMode] = useState("")
  const [poeType, setPoeType] = useState("")
  // Power-port extras
  const [maximumDraw, setMaximumDraw] = useState("")
  const [allocatedDraw, setAllocatedDraw] = useState("")
  // Power-outlet extras
  const [powerPortTemplateId, setPowerPortTemplateId] = useState<string | null>(
    null
  )
  const [feedLeg, setFeedLeg] = useState<"" | "A" | "B" | "C">("")
  // Rear-port extras
  const [positions, setPositions] = useState("1")
  const [isSplitter, setIsSplitter] = useState(false)
  // Front-port extras
  const [rearPortTemplateId, setRearPortTemplateId] = useState<string | null>(
    null
  )
  const [rearPortPosition, setRearPortPosition] = useState("1")
  // Module-bay extras - what {module} resolves to in installed port names, and
  // an optional module type pre-seated into the bay on device create / sync.
  const [bayLabel, setBayLabel] = useState("")
  const [bayPosition, setBayPosition] = useState("")
  const [bayGroup, setBayGroup] = useState("")
  const [defaultModuleTypeId, setDefaultModuleTypeId] = useState<string | null>(
    null
  )
  // Part numbers offered first in the bay's install picker, comma-separated.
  const [suggestedModules, setSuggestedModules] = useState("")
  // Inventory-item extras
  const [manufacturerId, setManufacturerId] = useState<string | null>(null)
  const [partId, setPartId] = useState("")
  const [invKind, setInvKind] = useState("other")
  const [invMedia, setInvMedia] = useState("")
  const [invCapacity, setInvCapacity] = useState("")
  const [invCapacityUnit, setInvCapacityUnit] = useState<StorageUnit>("GB")
  const [invSpeed, setInvSpeed] = useState("")
  const [antType, setAntType] = useState("")
  const [antGain, setAntGain] = useState("")
  const [antBands, setAntBands] = useState<string[]>([])
  const [antPolarization, setAntPolarization] = useState("")
  const [antConnector, setAntConnector] = useState("")
  const [antDirectMount, setAntDirectMount] = useState(false)
  // Cooling intake / outflow extras (#434)
  const [coolDiameter, setCoolDiameter] = useState("")
  const [coolFlow, setCoolFlow] = useState("")
  const [intakeTemplateId, setIntakeTemplateId] = useState<string | null>(null)

  // Seed from the template being edited (or blank) every time the dialog opens.
  useRowVersion(owner.endpoint, open ? template : null)
  useEffect(() => {
    if (!open) return
    setName(template?.name ?? "")
    setType(template?.type ?? "")
    setDescription(template?.description ?? "")
    setEnabled(template?.enabled ?? true)
    setMgmtOnly(template?.mgmt_only ?? false)
    setStackPort(template?.stack_port ?? false)
    setComboGroup(template?.combo_group ?? "")
    setPoeMode(template?.poe_mode ?? "")
    setPoeType(template?.poe_type ?? "")
    setMaximumDraw(
      template?.maximum_draw != null ? String(template.maximum_draw) : ""
    )
    setAllocatedDraw(
      template?.allocated_draw != null ? String(template.allocated_draw) : ""
    )
    setPowerPortTemplateId(template?.power_port_template?.id ?? null)
    setFeedLeg(template?.feed_leg ?? "")
    setPositions(template?.positions != null ? String(template.positions) : "1")
    setIsSplitter(
      (template as Partial<RearPortTemplate> | undefined)?.is_splitter ?? false
    )
    setRearPortTemplateId(template?.rear_port_template?.id ?? null)
    setRearPortPosition(
      template?.rear_port_position != null
        ? String(template.rear_port_position)
        : "1"
    )
    setBayLabel(template?.label ?? "")
    setBayPosition(template?.position ?? "")
    setBayGroup(template?.group ?? "")
    setDefaultModuleTypeId(template?.default_module_type?.id ?? null)
    setSuggestedModules((template?.suggested_modules ?? []).join(", "))
    setManufacturerId(template?.manufacturer?.id ?? null)
    setPartId(template?.part_id ?? "")
    const inv = template as
      | Partial<{
          kind: string
          media: string
          capacity_bytes: number | null
          speed: string
        }>
      | undefined
    setInvKind(inv?.kind ?? "other")
    setInvMedia(inv?.media ?? "")
    const cap = bytesToUnit(inv?.capacity_bytes ?? null)
    setInvCapacity(cap.value)
    setInvCapacityUnit(cap.unit)
    setInvSpeed(inv?.speed ?? "")
    setAntType(template?.antenna_type ?? "")
    setAntGain(template?.gain_dbi != null ? String(template.gain_dbi) : "")
    setAntBands(template?.bands ?? [])
    setAntPolarization(template?.polarization ?? "")
    setAntConnector(template?.connector ?? "")
    setAntDirectMount(template?.direct_mount ?? false)
    setCoolDiameter(
      template?.diameter_mm != null ? String(template.diameter_mm) : ""
    )
    setCoolFlow(template?.max_flow_lpm ?? "")
    setIntakeTemplateId(template?.intake_template?.id ?? null)
    reset()
  }, [open, template, reset])

  // Sibling templates on the same device type, for the relational pickers.
  const powerPorts = useQuery({
    queryKey: [TEMPLATE_QUERY_KEY["power-port"], deviceTypeId],
    queryFn: () =>
      apiAll<PowerPortTemplate>(
        `/api/power-port-templates/?device_type=${deviceTypeId}`
      ),
    enabled: open && kind === "power-outlet",
  })
  const intakeTemplates = useQuery({
    queryKey: [TEMPLATE_QUERY_KEY["cooling-intake"], deviceTypeId],
    queryFn: () =>
      apiAll<CoolingIntakeTemplate>(
        `/api/cooling-intake-templates/?device_type=${deviceTypeId}`
      ),
    enabled: open && kind === "cooling-outflow",
  })
  const manufacturers = useQuery({
    queryKey: ["manufacturers-picker"],
    queryFn: () =>
      apiAll<{ id: string; name: string }>("/api/manufacturers/?picker=1"),
    enabled: open && kind === "inventory-item",
    staleTime: 10 * 60_000,
  })
  const rearPorts = useQuery({
    queryKey: rearOwner.queryKey,
    queryFn: () =>
      apiAll<RearPortTemplate>(`${rearOwner.endpoint}?${rearOwner.filter}`),
    enabled: open && kind === "front-port",
  })
  // Module types to offer as a bay's pre-seated default.
  const moduleTypes = useQuery({
    queryKey: ["module-types-picker"],
    queryFn: () =>
      apiAll<{ id: string; name: string }>("/api/module-types/?picker=1"),
    enabled: open && kind === "module-bay",
    staleTime: 10 * 60_000,
  })

  const editing = !!template
  const mutation = useMutation({
    mutationFn: () => {
      const payload: ComponentTemplateWritePayload = {
        ...(moduleType
          ? { module_type_id: deviceTypeId }
          : { device_type_id: deviceTypeId }),
        name: name.trim(),
        description: description.trim(),
      }
      if (kind === "interface") {
        payload.type = type
        payload.enabled = enabled
        payload.mgmt_only = mgmtOnly
        payload.stack_port = stackPort
        payload.combo_group = comboGroup.trim()
        payload.poe_mode = poeMode
        payload.poe_type = poeType
      } else if (
        kind === "console-port" ||
        kind === "console-server-port" ||
        kind === "aux-port"
      ) {
        payload.type = type
      } else if (kind === "power-port") {
        payload.type = type
        payload.maximum_draw =
          maximumDraw.trim() === "" ? null : Number(maximumDraw)
        payload.allocated_draw =
          allocatedDraw.trim() === "" ? null : Number(allocatedDraw)
      } else if (kind === "power-outlet") {
        payload.type = type
        payload.power_port_template_id = powerPortTemplateId
        payload.feed_leg = feedLeg
      } else if (kind === "cooling-intake" || kind === "cooling-outflow") {
        payload.connector = antConnector
        payload.diameter_mm =
          coolDiameter.trim() === "" ? null : Number(coolDiameter)
        payload.max_flow_lpm = coolFlow.trim() === "" ? null : coolFlow.trim()
        if (kind === "cooling-outflow")
          payload.intake_template_id = intakeTemplateId
      } else if (kind === "rear-port") {
        payload.type = type.trim()
        payload.positions = Number(positions || 1)
        payload.is_splitter = isSplitter
      } else if (kind === "module-bay") {
        payload.label = bayLabel.trim()
        payload.position = bayPosition.trim()
        payload.group = bayGroup.trim()
        payload.default_module_type_id = defaultModuleTypeId
        payload.suggested_modules = suggestedModules
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean)
      } else if (kind === "antenna") {
        payload.antenna_type = antType
        payload.gain_dbi = antGain.trim() === "" ? null : antGain.trim()
        payload.bands = antBands
        payload.polarization = antPolarization
        payload.connector = antConnector
        payload.direct_mount = antDirectMount
      } else if (kind === "inventory-item") {
        payload.manufacturer_id = manufacturerId
        payload.part_id = partId.trim()
        payload.kind = invKind
        payload.media = invKind === "disk" ? invMedia : ""
        payload.capacity_bytes = unitToBytes(invCapacity, invCapacityUnit)
        payload.speed = invSpeed.trim()
      } else if (kind === "front-port") {
        payload.type = type.trim()
        payload.rear_port_template_id = rearPortTemplateId
        payload.rear_port_position = Number(rearPortPosition || 1)
      }
      const base = owner.endpoint
      if (editing) {
        return patchVersioned<AnyTemplate>(
          `${base}${template!.id}/`,
          payload,
          template
        ).then((saved) => ({ saved, count: 1 }))
      }
      // Create: a [a-b] range in the name fans out into one POST per port.
      // A front-port range takes consecutive rear positions, like the
      // device-level form; splitter outputs all share position 1.
      const names = expandNameRange(payload.name)
      const rear = rearPorts.data?.results.find(
        (r) => r.id === rearPortTemplateId
      )
      const step = kind === "front-port" && !rear?.is_splitter ? 1 : 0
      const start = Number(rearPortPosition || 1)
      const posts = names.reduce<Promise<AnyTemplate>>(
        (chain, n, i) =>
          chain.then(() =>
            api<AnyTemplate>(base, {
              method: "POST",
              body: JSON.stringify(
                step
                  ? {
                      ...payload,
                      name: n,
                      rear_port_position: start + i * step,
                    }
                  : { ...payload, name: n }
              ),
            })
          ),
        Promise.resolve(null as unknown as AnyTemplate)
      )
      return posts.then((saved) => ({ saved, count: names.length }))
    },
    onSuccess: ({ saved, count }) => {
      qc.invalidateQueries({ queryKey: owner.queryKey })
      toast.success(
        editing
          ? `Updated ${saved.name}`
          : count > 1
            ? `Created ${count} templates`
            : `Created ${saved.name}`
      )
      onOpenChange(false)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  const noun = TEMPLATE_NOUN[kind]
  const typeChoices: DcimChoice[] =
    kind === "interface"
      ? choices.interface_types
      : kind === "console-port" || kind === "console-server-port"
        ? (choices.console_port_types ?? [])
        : kind === "power-port"
          ? (choices.power_port_types ?? [])
          : kind === "power-outlet"
            ? (choices.power_outlet_types ?? [])
            : kind === "aux-port"
              ? (choices.aux_port_types ?? [])
              : []

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="2xl">
        <DialogHeader>
          <DialogTitle>{editing ? `Edit ${noun}` : `Add ${noun}`}</DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            mutation.mutate()
          }}
          className="grid gap-4"
        >
          <FormText
            label="Name"
            required
            autoFocus
            value={name}
            onChange={setName}
            mono
            placeholder={
              moduleType
                ? "{module}-[1-6]"
                : kind === "interface"
                  ? "GigabitEthernet{position}/0/[1-24]"
                  : "port-[1-24]"
            }
            hint={
              moduleType
                ? "{module} → bay position at install · {position} → stack member · [1-6] → one per port"
                : "[1-24] creates one template per port · {position} follows the stack member number (1 when standalone, {position:0} for 0-based vendors)"
            }
            error={fieldErrors.name}
          />
          <NamePreview name={name} editing={editing} module={moduleType} />

          {/* Type - grouped combobox where the backend serves a choice list,
              free text for the panel-port kinds. */}
          {kind === "antenna" ? (
            <div className="grid gap-3">
              <div className="grid grid-cols-2 gap-3">
                <FormSelect
                  label="Type"
                  value={antType || null}
                  onChange={(v) => setAntType(v ?? "")}
                  noneLabel="-"
                  options={choices.antenna_types}
                  error={fieldErrors.antenna_type}
                />
                <FormText
                  label="Gain"
                  hint="dBi"
                  type="number"
                  inputMode="decimal"
                  value={antGain}
                  onChange={setAntGain}
                  placeholder="5"
                  error={fieldErrors.gain_dbi}
                />
              </div>
              <Field label="Bands" error={fieldErrors.bands}>
                <div className="flex flex-wrap gap-x-4 gap-y-1.5">
                  {choices.antenna_bands.map((b) => (
                    <FormCheckbox
                      key={b.value}
                      label={b.label}
                      checked={antBands.includes(b.value)}
                      onChange={() =>
                        setAntBands((prev) =>
                          prev.includes(b.value)
                            ? prev.filter((x) => x !== b.value)
                            : [...prev, b.value]
                        )
                      }
                    />
                  ))}
                </div>
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <FormSelect
                  label="Polarization"
                  value={antPolarization || null}
                  onChange={(v) => setAntPolarization(v ?? "")}
                  noneLabel="-"
                  options={choices.antenna_polarizations}
                  error={fieldErrors.polarization}
                />
                <FormSelect
                  label="Connector"
                  hint="external elements"
                  value={antConnector || null}
                  onChange={(v) => setAntConnector(v ?? "")}
                  noneLabel="None (internal)"
                  options={choices.rf_connector_types}
                  error={fieldErrors.connector}
                />
              </div>
              <FormCheckbox
                label="Direct mount"
                hint="screwed straight onto the device connector - no cable run"
                checked={antDirectMount}
                onChange={setAntDirectMount}
              />
            </div>
          ) : kind === "inventory-item" ? (
            <div className="grid gap-3">
              <div className="grid grid-cols-2 gap-3">
                <FormSelect
                  label="Kind"
                  value={invKind}
                  onChange={(v) => v && setInvKind(v)}
                  options={INVENTORY_KIND_OPTIONS}
                  error={fieldErrors.kind}
                />
                <FormCombobox
                  label="Manufacturer"
                  value={manufacturerId}
                  onChange={setManufacturerId}
                  noneLabel="No manufacturer"
                  placeholder="No manufacturer"
                  searchPlaceholder="Search…"
                  emptyText="No manufacturers."
                  options={(manufacturers.data?.results ?? []).map((m) => ({
                    value: m.id,
                    label: m.name,
                  }))}
                  error={fieldErrors.manufacturer_id}
                />
              </div>
              <PartHardwareFields
                kind={invKind}
                media={invMedia}
                onMedia={(v) => setInvMedia(v)}
                speed={invSpeed}
                onSpeed={setInvSpeed}
                capacity={invCapacity}
                onCapacity={setInvCapacity}
                capacityUnit={invCapacityUnit}
                onCapacityUnit={setInvCapacityUnit}
                errors={fieldErrors}
              />
              <FormText
                label="Part ID"
                value={partId}
                onChange={setPartId}
                mono
                error={fieldErrors.part_id}
              />
            </div>
          ) : kind === "cooling-intake" || kind === "cooling-outflow" ? (
            <div className="grid gap-3">
              <div className="grid grid-cols-3 gap-3">
                <FormCombobox
                  label="Connector"
                  value={antConnector || null}
                  onChange={(v) => setAntConnector(v ?? "")}
                  noneLabel="None"
                  placeholder="None"
                  searchPlaceholder="Search connectors…"
                  emptyText="No connectors."
                  options={choices.cooling_connectors ?? []}
                  error={fieldErrors.connector}
                />
                <FormText
                  label="Diameter (mm)"
                  type="number"
                  min={0}
                  value={coolDiameter}
                  onChange={setCoolDiameter}
                  error={fieldErrors.diameter_mm}
                />
                <FormText
                  label="Max flow (L/min)"
                  type="number"
                  min={0}
                  step={0.1}
                  value={coolFlow}
                  onChange={setCoolFlow}
                  error={fieldErrors.max_flow_lpm}
                />
              </div>
              {kind === "cooling-outflow" && (
                <FormCombobox
                  label="Fed by intake"
                  value={intakeTemplateId}
                  onChange={setIntakeTemplateId}
                  noneLabel="None"
                  placeholder="Pick an intake"
                  searchPlaceholder="Search intakes…"
                  emptyText="No intake templates."
                  options={(intakeTemplates.data?.results ?? []).map((t) => ({
                    value: t.id,
                    label: t.name,
                  }))}
                  error={fieldErrors.intake_template_id}
                />
              )}
            </div>
          ) : kind === "device-bay" ? null : kind === "module-bay" ? (
            <div className="grid gap-4">
              <FormText
                label="Label"
                value={bayLabel}
                onChange={setBayLabel}
                mono
                placeholder="0"
                hint="Printed on an installed module's 3D model"
                error={fieldErrors.label}
              />
              <FormText
                label="Position"
                value={bayPosition}
                onChange={setBayPosition}
                mono
                placeholder="1"
                hint="What {module} resolves to in installed port names"
                error={fieldErrors.position}
              />
              <FormText
                label="Group"
                value={bayGroup}
                onChange={setBayGroup}
                placeholder="String 1"
                info="For the batteries of a UPS: the bays of one battery string have the same group, and the string counts when all of them have a battery."
                error={fieldErrors.group}
              />
              <FormCombobox
                label="Default module"
                value={defaultModuleTypeId}
                onChange={setDefaultModuleTypeId}
                noneLabel="Empty bay"
                placeholder="Empty bay"
                searchPlaceholder="Search module types…"
                emptyText="No module types yet."
                options={(moduleTypes.data?.results ?? []).map((m) => ({
                  value: m.id,
                  label: m.name,
                }))}
                hint="Pre-installed on new devices and on sync into an empty bay - replaceable per device"
                error={fieldErrors.default_module_type_id}
              />
              <FormText
                label="Suggested modules"
                value={suggestedModules}
                onChange={setSuggestedModules}
                mono
                placeholder="PWR-C1-350WAC-P, PWR-C1-715WAC-P"
                hint="Part numbers, comma-separated"
                error={fieldErrors.suggested_modules}
              />
            </div>
          ) : kind === "rear-port" || kind === "front-port" ? (
            <FormText
              label="Type"
              value={type}
              onChange={setType}
              mono
              placeholder="e.g. lc, 8p8c"
              error={fieldErrors.type}
            />
          ) : (
            <FormCombobox
              label="Type"
              value={type || null}
              onChange={(v) => setType(v ?? "")}
              noneLabel="No type"
              placeholder="Pick a type"
              searchPlaceholder="Search types…"
              emptyText="No types."
              options={typeChoices}
              error={fieldErrors.type}
            />
          )}

          {kind === "interface" && (
            <div className="grid grid-cols-2 gap-3">
              <FormSelect
                label="PoE mode"
                value={poeMode || null}
                onChange={(v) => setPoeMode(v ?? "")}
                noneLabel="No PoE"
                options={choices.poe_modes ?? []}
              />
              <FormSelect
                label="PoE type"
                value={poeType || null}
                onChange={(v) => setPoeType(v ?? "")}
                noneLabel="-"
                options={choices.poe_types ?? []}
              />
            </div>
          )}
          {kind === "interface" && (
            <>
              <div className="flex flex-wrap gap-x-6 gap-y-2">
                <FormCheckbox
                  label="Enabled"
                  checked={enabled}
                  onChange={setEnabled}
                  hint="New interfaces start enabled"
                />
                <FormCheckbox
                  label="Management only"
                  checked={mgmtOnly}
                  onChange={setMgmtOnly}
                  hint="Out-of-band interface"
                />
                <FormCheckbox
                  label="Stack port"
                  checked={stackPort}
                  onChange={setStackPort}
                  hint="The switch stacks over it"
                />
              </div>
              <FormText
                label="Combo group"
                value={comboGroup}
                onChange={setComboGroup}
                placeholder="e.g. mgmt"
                info="Combo / shared port: give the alternate connectors of one logical port the same group (an RJ45 and its SFP twin). On each device, enabling one automatically disables the others."
              />
            </>
          )}

          {kind === "power-port" && (
            <div className="grid grid-cols-2 gap-3">
              <FormText
                label="Maximum draw (W)"
                type="number"
                value={maximumDraw}
                onChange={setMaximumDraw}
                placeholder="Optional"
                error={fieldErrors.maximum_draw}
              />
              <FormText
                label="Allocated draw (W)"
                type="number"
                value={allocatedDraw}
                onChange={setAllocatedDraw}
                placeholder="Optional"
                error={fieldErrors.allocated_draw}
              />
            </div>
          )}

          {kind === "power-outlet" && (
            <div className="grid grid-cols-2 gap-3">
              <FormCombobox
                label="Power port (inlet)"
                value={powerPortTemplateId}
                onChange={setPowerPortTemplateId}
                noneLabel="None"
                placeholder="Pick an inlet"
                options={(powerPorts.data?.results ?? []).map((t) => ({
                  value: t.id,
                  label: t.name,
                }))}
                error={fieldErrors.power_port_template_id}
                searchPlaceholder="Search power ports…"
                emptyText="No power ports."
              />
              <FormSelect
                label="Feed leg"
                value={feedLeg || null}
                onChange={(v) => setFeedLeg((v ?? "") as typeof feedLeg)}
                noneLabel="None"
                placeholder="None"
                options={FEED_LEG_OPTIONS}
                error={fieldErrors.feed_leg}
              />
            </div>
          )}

          {kind === "rear-port" && (
            <div className="grid gap-3">
              <FormText
                label="Positions"
                type="number"
                value={positions}
                onChange={setPositions}
                hint="Strands on the rear side - each maps to one front port"
                error={fieldErrors.positions}
              />
              <FormCheckbox
                label={
                  <>
                    Optical splitter (PON){" "}
                    <span className="text-muted-foreground">
                      - every front port carries the input signal
                    </span>
                  </>
                }
                checked={isSplitter}
                onChange={(v) => {
                  setIsSplitter(v)
                  if (v) setPositions("1")
                }}
              />
            </div>
          )}

          {kind === "front-port" && (
            <div className="grid grid-cols-2 gap-3">
              <FormCombobox
                label="Rear port template"
                value={rearPortTemplateId}
                onChange={setRearPortTemplateId}
                placeholder="Pick a rear port"
                options={(rearPorts.data?.results ?? []).map((t) => ({
                  value: t.id,
                  label: t.name,
                }))}
                error={fieldErrors.rear_port_template_id}
                searchPlaceholder="Search rear ports…"
                emptyText="No rear ports."
              />
              <FormText
                label="Rear port position"
                type="number"
                value={rearPortPosition}
                onChange={setRearPortPosition}
                error={fieldErrors.rear_port_position}
              />
            </div>
          )}

          <FormText
            label="Description"
            value={description}
            onChange={setDescription}
            placeholder="Optional"
            error={fieldErrors.description}
          />
          <FormFooter
            onCancel={() => onOpenChange(false)}
            submitting={mutation.isPending}
            submitLabel={editing ? "Save changes" : `Create ${noun}`}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** Live feedback under the Name field: how many templates a [a-b] range
 * creates, and what a {position} token renders as per stack member. */
function NamePreview({
  name,
  editing,
  module = false,
}: {
  name: string
  editing: boolean
  module?: boolean
}) {
  const trimmed = name.trim()
  if (!trimmed) return null
  const names = editing ? [trimmed] : expandNameRange(trimmed)
  const hasRange = !editing && names.length > 1
  const hasToken = /\{position(?::\d+)?\}/.test(trimmed)
  const hasModule = module && trimmed.includes("{module}")
  if (!hasRange && !hasToken && !hasModule) return null
  const render = (n: string, pos: number) =>
    n.replace(/\{module\}/g, "1").replace(/\{position(?::\d+)?\}/g, String(pos))
  if (hasModule)
    return (
      <p className="-mt-2 font-mono text-[11px] text-muted-foreground">
        {hasRange && (
          <>
            Creates {names.length} templates: {names[0]} …{" "}
            {names[names.length - 1]}
            <br />
          </>
        )}
        Installed in bay 1: {render(names[0], 1)}
      </p>
    )
  return (
    <p className="-mt-2 font-mono text-[11px] text-muted-foreground">
      {hasRange && (
        <>
          Creates {names.length} templates: {names[0]} …{" "}
          {names[names.length - 1]}
          <br />
        </>
      )}
      {hasToken && (
        <>
          Member 1: {render(names[0], 1)} · member 2: {render(names[0], 2)}
        </>
      )}
    </p>
  )
}
