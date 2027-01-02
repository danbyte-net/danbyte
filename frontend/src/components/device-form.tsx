import {
  FoundHint,
  FoundPlatformHint,
} from "@/components/discovery/found-value"
import { useHostFindings } from "@/components/discovery/host-findings"
import { WriteGate } from "@/components/change-sets/write-gate"
import {
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from "react"
import type { ReactNode, Ref } from "react"
import {
  EAR_CHOICE_LABELS,
  EAR_POSITION_LABELS,
  earChoices,
  rackMountOf,
} from "@/lib/rack-mount"
import type { EarChoice } from "@/lib/rack-mount"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useSiteOptions } from "@/lib/use-site-options"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"

import {
  type DeviceType,
  type DevicePortLabels,
  api,
  type Cabinet,
  DEFAULT_DEVICE_FIELD_VISIBILITY,
  type Device,
  type DeviceBulkCreateResult,
  type DeviceFieldVisibility,
  type DeviceRoleOption,
  type DeviceTypeOption,
  type DeviceWritePayload,
  type ExportTemplate,
  type LocationPickerOption,
  type PlatformOption,
  type PrtgSync,
  type RackOption,
  type Status,
  type TagOption,
} from "@/lib/api"
import { allSites, useDefaultSite } from "@/lib/use-working-site"
import { useDeliveryDestinations } from "@/components/send-to-site-dialog"
import type {
  FloorTileMount,
  NeighborDetail,
  NeighborPrefill,
  ResolvedPathways,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { channelKeyOf, channelOptions } from "@/lib/cable-ways"
import {
  Field,
  FormCombobox,
  FormCheckbox,
  FormFooter,
  FormColumn,
  FormColumns,
  FormDate,
  FormSection,
  FormStatusSelect,
  FormIcon,
  FormSelect,
  FormText,
  QuickAddDialog,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import {
  photoSizeOf,
  TopologyPhotoSizeSelect,
} from "@/components/topology-photo-size-select"
import {
  TopologyPortNameSelect,
  portNameOf,
} from "@/components/topology-port-name-select"
import {
  BindingDraftsProvider,
  useBindingDraftsRoot,
} from "@/lib/binding-drafts"
import { usePlanTarget, useSaveObject } from "@/lib/save-object"
import { expandNameRange } from "@/lib/name-range"
import { NameRangeHint } from "@/components/name-range-hint"
import { useDcimChoices } from "@/lib/use-dcim-choices"
import { MM_INPUT, mmOrNull, mmText } from "@/lib/mm-field"
import { jsonObjectText, parseJsonObject } from "@/lib/json-object"
import { invalidateCabinetDeviceViews } from "@/lib/cabinets"
import { invalidatePortCounts } from "@/lib/port-utilization"
import { invalidateNeighbors } from "@/lib/neighbors"
import { invalidateAddressHost } from "@/components/discovery/add-host"
import {
  NeighborConnectionSection,
  startConnection,
} from "@/components/neighbors/connection-section"
import { DeviceTypePicker } from "@/components/device-type-picker"
import { DeviceCabinetFields } from "@/components/device-cabinet-fields"
import {
  DeviceRoomFields,
  MountRefused,
  useRoomMounting,
} from "@/components/device-room-fields"
import { RackPicker } from "@/components/rack-picker"
import { RackPlacement } from "@/components/rack-placement"
import { unitOptions as unitOptionsOf } from "@/lib/rack-placement"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { TagMultiSelect } from "@/components/cells/tag-multi-select"
import {
  DeviceProfilesField,
  useHostProfilesDraft,
} from "@/components/device-profile-assign"
import {
  ApplicationGroupsField,
  useHostGroupsDraft,
} from "@/components/application-group-assign"
import { CustomFieldInputs } from "@/components/custom-field-inputs"
import { FormRoomCombobox } from "@/components/room-field"
import { MonitoringEngineField } from "@/components/monitoring-engine-field"
import { usePrtgEnabled } from "@/components/prtg/group-picker"
import {
  PrtgSyncSelect,
  showPrtgSaveToast,
} from "@/components/prtg/prtg-sync-select"
import { ColorBadge } from "@/components/cells/color-badge"
import {
  CardLinesEditor,
  useCardLineConfig,
} from "@/components/topology/diagram/card-lines-dialog"
import { inheritedCardLines } from "@/components/topology/diagram/card-lines"
import { useMe } from "@/lib/use-me"
import { quickAddScope, localConflict, scopedOptions } from "@/lib/locality"
import {
  ScanExemptField,
  useScanExemptDraft,
} from "@/components/discovery/scan-exempt-field"

// Thrown when the local-context-data text is not a JSON object: the field
// shows the error, so no toast.
const LOCAL_DATA_INVALID = "Invalid local context data."

const PORT_LABEL_OPTIONS = [
  { value: "on", label: "Shown" },
  { value: "off", label: "Hidden" },
]

interface ClusterOption {
  id: string
  name: string
}

interface VirtualChassisOption {
  id: string
  name: string
}

export interface DeviceFormProps {
  device?: Device
  /** Pre-fill rack placement (create only) - e.g. "+ Add here" from an empty
   * rack unit arrives with rack/position/face already chosen. */
  initial?: {
    name?: string
    rackId?: string
    position?: number
    face?: "" | "front" | "rear"
    /** Pre-pick the hardware model - "Add device" from a device type's page. */
    deviceTypeId?: string
    /** Pre-pick the site - "Add device" from a site's Devices tab (#134). */
    siteId?: string
    /** Pre-pick a 0U side mount - "+ side device" from a rack's side lane. */
    mount?: "" | "side_left" | "side_right"
    /** Pre-pick a cabinet and one of its rails - "Add device" on a rail -
     * and a spot on it: "Add device here" on the cabinet's plate. */
    cabinetId?: string
    dinRailId?: string
    dinOffset?: number
    /** Pre-pick device profiles - "Add device" from a profile's page. */
    profileIds?: string[]
  }
  /** Clone seed (create only): the source's carried-over fields from
   * GET /api/devices/<id>/clone/. Identity/placement (name, serial, rack) are
   * absent by design, so they start blank; type/role/site/etc. are pre-filled.
   * Distinct from `device` so this still POSTs a new device. */
  clone?: Partial<Device>
  /** `send`: the Send to site box was ticked. `place`: the plan to place the
   * device on next, picked on the Room tab. */
  onSaved: (d: Device, opts?: { send?: boolean; place?: DevicePlaceOn }) => void
  /** After a name range (`sw-[1-10]`) created several devices at once. */
  onSavedMany?: (r: DeviceBulkCreateResult) => void
  onCancel: () => void
  /** Unsaved values from {@link DeviceFormHandle.snapshot}, laid over the
   * device once on mount - the edit page's Add IP round trip. */
  draft?: DeviceFormDraft | null
  /** Hands the page a way to read the unsaved values. */
  handle?: Ref<DeviceFormHandle>
  /** Edit only: the IP addresses card, under Device. */
  ipSection?: ReactNode
  /** Create only: the neighbour this device is (#581). Saving adds both
   * ports and the cable with it. */
  neighbor?: NeighborDetail & { prefill: NeighborPrefill }
  /** Create only: the address this one device is for. Saving gives it the
   * address, with the services on it. */
  addressId?: string
}

/** The floor plan a saved device goes to, and how it is mounted there. */
export interface DevicePlaceOn {
  planId: string
  mount: FloorTileMount
}

/** The form's own field values, by state name. */
export type DeviceFormDraft = Record<string, unknown>

export interface DeviceFormHandle {
  snapshot: () => DeviceFormDraft
}

export function DeviceForm({
  device,
  initial,
  clone,
  onSaved,
  onSavedMany,
  onCancel,
  draft,
  handle,
  ipSection,
  neighbor,
  addressId,
}: DeviceFormProps) {
  const { canDo, siteSeparation, editableSites } = useMe()
  const isEdit = !!device
  // Read cloneable field values from the edit object or the clone seed; identity
  // and placement fields deliberately read from `device` only, so a clone starts
  // them blank.
  const seed = device ?? clone
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const saveObject = useSaveObject()
  // The Monitoring section stages its picks; Save writes them (#324).
  const bindingDrafts = useBindingDraftsRoot()
  // Application groups (#436): written once the device saved.
  const groupsDraft = useHostGroupsDraft(
    device ? { kind: "device", id: device.id } : null
  )
  // Device profiles: likewise written once the device saved.
  const profilesDraft = useHostProfilesDraft(
    device ? { kind: "device", id: device.id } : null,
    initial?.profileIds
  )
  const isPlanning = !!usePlanTarget()
  // Discovery's "Do not scan" (#451): written once the device saved; not
  // offered while planning (the exempt call is not staged).
  const scanExempt = useScanExemptDraft("device", isPlanning ? null : device)

  // "Send to site" once created: offered where another site can be picked.
  const destinations = useDeliveryDestinations(
    !isEdit && !isPlanning && canDo("delivery", "add")
  )
  const [sendAfter, setSendAfter] = useState(false)

  const [name, setName] = useState(
    device?.name ?? initial?.name ?? neighbor?.prefill.name ?? ""
  )
  const [connection, setConnection] = useState(() =>
    neighbor ? startConnection(neighbor.prefill) : null
  )
  // A `[a-b]` range in a new device's name creates one device per name.
  // One device: a neighbour, or the one behind an address.
  const single = !!neighbor || !!addressId
  const rangeNames = isEdit || single ? [] : expandNameRange(name.trim())
  const isRange = rangeNames.length > 1
  const [deviceTypeId, setDeviceTypeId] = useState<string | null>(
    seed?.device_type?.id ??
      initial?.deviceTypeId ??
      neighbor?.prefill.device_type_id ??
      null
  )
  const [siteId, setSiteId] = useState<string | null>(
    seed?.site?.id ?? initial?.siteId ?? neighbor?.prefill.site_id ?? null
  )
  const canSendAfter =
    !isRange &&
    !!siteId &&
    (destinations.data?.results ?? []).some((x) => x.id !== siteId)

  const [roleId, setRoleId] = useState<string | null>(seed?.role?.id ?? null)
  const [platformId, setPlatformId] = useState<string | null>(
    seed?.platform?.id ?? null
  )
  const [configTemplateId, setConfigTemplateId] = useState<string | null>(
    device?.config_template?.own?.id ?? null
  )
  const [localData, setLocalData] = useState(
    jsonObjectText(device?.local_context_data)
  )
  const [localDataError, setLocalDataError] = useState<string | null>(null)
  const [statusId, setStatusId] = useState<string | null>(
    seed?.status?.id ?? null
  )
  const [serial, setSerial] = useState(
    device?.serial_number ?? neighbor?.prefill.serial ?? ""
  )
  const [assetTag, setAssetTag] = useState(device?.asset_tag ?? "")
  const [softwareVersion, setSoftwareVersion] = useState(
    device?.software_version ?? ""
  )
  const [warrantyEnd, setWarrantyEnd] = useState(device?.warranty_end ?? "")
  const [expectedOn, setExpectedOn] = useState(device?.expected_on ?? "")
  const [orderRef, setOrderRef] = useState(device?.order_ref ?? "")
  const [description, setDescription] = useState(seed?.description ?? "")
  const [rackId, setRackId] = useState<string | null>(
    device?.rack?.id ?? initial?.rackId ?? null
  )
  const [position, setPosition] = useState(
    device?.position != null
      ? String(device.position)
      : initial?.position != null
        ? String(initial.position)
        : ""
  )
  const [face, setFace] = useState<"" | "front" | "rear">(
    device?.face ?? initial?.face ?? ""
  )
  const [side, setSide] = useState<"" | "left" | "right">(
    device?.rack_side ?? ""
  )
  // Zero-U side mounting (vertical PDU strips).
  const [mount, setMount] = useState<"" | "side_left" | "side_right">(
    device?.mount ?? initial?.mount ?? ""
  )
  const [mountOffset, setMountOffset] = useState(
    device?.mount_offset_mm != null ? String(device.mount_offset_mm) : ""
  )
  // Which of the type's ear positions it is fitted at (api.rack_mount).
  const [earPosition, setEarPosition] = useState<string>(
    device?.ear_position ?? ""
  )
  const [mountSpan, setMountSpan] = useState(
    device?.mount_span_u != null ? String(device.mount_span_u) : ""
  )
  // The rack's 0U channel it sits in, by key (api.rack_pathways); null
  // until picked - the saved one stands.
  const [channelKey, setChannelKey] = useState<string | null>(null)
  // A cabinet's DIN rail instead of a rack (#277), or a place in the room
  // on a floor plan: picking one clears the others. The tabs only choose
  // which one the section shows; null until one is, see `mountTab`.
  const [mountIn, setMountIn] = useState<"rack" | "cabinet" | "room" | null>(
    null
  )
  const [cabinetId, setCabinetId] = useState<string | null>(
    device?.cabinet?.id ?? initial?.cabinetId ?? null
  )
  const [railId, setRailId] = useState<string | null>(
    device?.din_rail?.id ?? initial?.dinRailId ?? null
  )
  const [dinOffset, setDinOffset] = useState(
    device?.din_offset_mm != null
      ? String(device.din_offset_mm)
      : initial?.dinOffset != null
        ? String(initial.dinOffset)
        : ""
  )
  // A refusal about the hidden tab's fields brings that tab up, so the
  // field it highlights is on screen.
  useEffect(() => {
    const on = (keys: string[]) => keys.some((k) => fieldErrors[k])
    if (on(["cabinet_id", "din_rail_id", "din_offset_mm"]))
      setMountIn("cabinet")
    else if (on(["rack_id", "position", "face", "rack_side", "mount"]))
      setMountIn("rack")
  }, [fieldErrors])
  const [tagIds, setTagIds] = useState<number[]>(
    // A copy gets a rule's tag from the rule, when it has what the rule looks for.
    seed?.tags?.filter((t) => device || !t.automatic).map((t) => t.id) ?? []
  )
  const [customFields, setCustomFields] = useState<Record<string, unknown>>(
    seed?.custom_fields ?? {}
  )
  // ─── Promoted built-in fields (visibility is admin-controlled) ──────────
  const [comments, setComments] = useState(seed?.comments ?? "")
  const prtgOn = usePrtgEnabled()
  const [prtgSync, setPrtgSync] = useState<PrtgSync>(
    device?.prtg_sync ?? "inherit"
  )
  const [prtgHost, setPrtgHost] = useState(device?.prtg_host ?? "")
  const [locationId, setLocationId] = useState<string | null>(
    seed?.location?.id ?? null
  )
  const [roomId, setRoomId] = useState<string | null>(seed?.room?.id ?? null)
  const [clusterId, setClusterId] = useState<string | null>(
    seed?.cluster?.id ?? null
  )
  const [airflow, setAirflow] = useState(seed?.airflow ?? "")
  // Blank inherits the type's method (#434).
  const [coolingMethod, setCoolingMethod] = useState(seed?.cooling_method ?? "")
  // Its own body size; blank inherits the type's.
  const [widthMm, setWidthMm] = useState(mmText(seed?.width_mm))
  const [heightMm, setHeightMm] = useState(mmText(seed?.height_mm))
  const [depthMm, setDepthMm] = useState(mmText(seed?.depth_mm))
  const [portLabels, setPortLabels] = useState<DevicePortLabels>(
    seed?.port_labels ?? ""
  )
  const [latitude, setLatitude] = useState(device?.latitude ?? "")
  const [longitude, setLongitude] = useState(device?.longitude ?? "")
  // ─── Stack membership (virtual chassis) ──────────────────────────────────
  const [vcId, setVcId] = useState<string | null>(
    device?.virtual_chassis?.id ?? null
  )
  const [vcPosition, setVcPosition] = useState(
    device?.vc_position != null ? String(device.vc_position) : ""
  )
  const [vcPriority, setVcPriority] = useState(
    device?.vc_priority != null ? String(device.vc_priority) : ""
  )
  // ─── PLC station membership (#570) ───────────────────────────────────────
  const [stationId, setStationId] = useState<string | null>(
    device?.station?.id ?? null
  )
  const [stationSlot, setStationSlot] = useState(
    device?.station_slot != null ? String(device.station_slot) : ""
  )
  // The device's own topology card lines; null inherits (view, role, All
  // devices), [] is name only.
  const [topologyCard, setTopologyCard] = useState<string[] | null>(
    seed?.topology_card ?? null
  )
  const [photoSize, setPhotoSize] = useState(
    photoSizeOf(seed?.topology_photo_size)
  )
  const [portName, setPortName] = useState(portNameOf(seed?.topology_port_name))
  const [icon, setIcon] = useState(seed?.icon ?? "")

  useEffect(() => {
    if (!device) return
    setName(device.name)
    setDeviceTypeId(device.device_type?.id ?? null)
    setSiteId(device.site?.id ?? null)
    setRoleId(device.role?.id ?? null)
    setPlatformId(device.platform?.id ?? null)
    setConfigTemplateId(device.config_template?.own?.id ?? null)
    setLocalData(jsonObjectText(device.local_context_data))
    setLocalDataError(null)
    setStatusId(device.status?.id ?? null)
    setSerial(device.serial_number)
    setAssetTag(device.asset_tag)
    setSoftwareVersion(device.software_version ?? "")
    setWarrantyEnd(device.warranty_end ?? "")
    setExpectedOn(device.expected_on ?? "")
    setOrderRef(device.order_ref ?? "")
    setDescription(device.description)
    setRackId(device.rack?.id ?? null)
    setPosition(device.position != null ? String(device.position) : "")
    setFace(device.face ?? "")
    setSide(device.rack_side)
    setMount(device.mount ?? "")
    setMountOffset(
      device.mount_offset_mm != null ? String(device.mount_offset_mm) : ""
    )
    setMountSpan(device.mount_span_u != null ? String(device.mount_span_u) : "")
    setEarPosition(device.ear_position ?? "")
    setMountIn(null)
    setCabinetId(device.cabinet?.id ?? null)
    setRailId(device.din_rail?.id ?? null)
    setDinOffset(
      device.din_offset_mm != null ? String(device.din_offset_mm) : ""
    )
    setTagIds(device.tags.map((t) => t.id))
    setCustomFields(device.custom_fields ?? {})
    setComments(device.comments ?? "")
    setPrtgSync(device.prtg_sync ?? "inherit")
    setPrtgHost(device.prtg_host ?? "")
    setLocationId(device.location?.id ?? null)
    setRoomId(device.room?.id ?? null)
    setClusterId(device.cluster?.id ?? null)
    setAirflow(device.airflow ?? "")
    setCoolingMethod(device.cooling_method ?? "")
    setWidthMm(mmText(device.width_mm))
    setHeightMm(mmText(device.height_mm))
    setDepthMm(mmText(device.depth_mm))
    setPortLabels(device.port_labels ?? "")
    setLatitude(device.latitude ?? "")
    setLongitude(device.longitude ?? "")
    setVcId(device.virtual_chassis?.id ?? null)
    setVcPosition(device.vc_position != null ? String(device.vc_position) : "")
    setVcPriority(device.vc_priority != null ? String(device.vc_priority) : "")
    setStationId(device.station?.id ?? null)
    setStationSlot(
      device.station_slot != null ? String(device.station_slot) : ""
    )
    setTopologyCard(device.topology_card ?? null)
    setPhotoSize(photoSizeOf(device.topology_photo_size))
    setPortName(portNameOf(device.topology_port_name))
    setIcon(device.icon ?? "")
    reset()
  }, [device, reset])

  const types = useQuery({
    queryKey: ["device-types-picker"],
    queryFn: () => apiAll<DeviceTypeOption>("/api/device-types/?picker=1"),
    staleTime: 10 * 60_000,
  })
  const statuses = useQuery({
    queryKey: ["statuses", "device"],
    queryFn: () =>
      apiAll<Status>("/api/statuses/?available_to=device&picker=1"),
    staleTime: 5 * 60_000,
  })
  const sites = useSiteOptions()
  useDefaultSite(
    siteId,
    setSiteId,
    sites.options,
    isEdit || !!seed || !!initial?.rackId || !!initial?.cabinetId || !!neighbor
  )
  // Enhanced site separation: a single-site user's creates land in their own
  // site - prefill and lock the picker (useSiteOptions already filtered it).
  const siteLocked = !!sites.lockedId
  useEffect(() => {
    if (!isEdit && sites.lockedId && !siteId) setSiteId(sites.lockedId)
  }, [isEdit, sites.lockedId, siteId])
  const tags = useQuery({
    queryKey: ["tags-picker"],
    queryFn: () => apiAll<TagOption>("/api/tags/"),
    staleTime: 10 * 60_000,
  })
  const racks = useQuery({
    queryKey: ["racks-picker"],
    queryFn: () => apiAll<RackOption>("/api/racks/?picker=1"),
    staleTime: 10 * 60_000,
  })
  // Devices already in the selected rack - drives the Position (U) dropdown
  // (occupied units render disabled). Same key as RackElevation, so the
  // cache is shared.
  const rackDevices = useQuery({
    queryKey: ["rack-devices", rackId],
    queryFn: () => apiAll<Device>(`/api/devices/?rack=${rackId}`),
    enabled: !!rackId,
  })
  // The picked cabinet: its rails, and its site - a device in a cabinet is
  // at the cabinet's site. Same key as the cabinet page and the picker.
  const cabinet = useQuery({
    queryKey: ["cabinet", cabinetId],
    queryFn: () => api<Cabinet>(`/api/cabinets/${cabinetId}/`),
    enabled: !!cabinetId,
  })
  // Picking a cabinet fills the site (a new device's preset cabinet too),
  // once the cabinet's own site is known.
  const fillSite = useRef(!device && !!initial?.cabinetId)
  const cabinetSite =
    cabinet.data?.id === cabinetId ? cabinet.data?.site.id : undefined
  useEffect(() => {
    if (!fillSite.current || !cabinetSite) return
    fillSite.current = false
    if (cabinetSite !== siteId) {
      setSiteId(cabinetSite)
      setLocationId(null) // locations are per-site
      setRoomId(null)
    }
  }, [cabinetSite, siteId])
  const roles = useQuery({
    queryKey: ["device-roles-picker"],
    queryFn: () => apiAll<DeviceRoleOption>("/api/device-roles/?picker=1"),
    staleTime: 10 * 60_000,
  })
  // What was read from the host and is not recorded (#451).
  const { overview: found } = useHostFindings(
    device ? { kind: "device", id: device.id } : null
  )
  const platforms = useQuery({
    queryKey: ["platforms-picker"],
    queryFn: () => apiAll<PlatformOption>("/api/platforms/?picker=1"),
    staleTime: 10 * 60_000,
  })
  // A site's own entries stay at that site: say so where another is needed.
  const atSite = {
    id: siteId,
    name: sites.options.find((s) => s.id === siteId)?.name,
    was: device?.site?.id ?? null,
  }
  const roleConflict = localConflict(
    roles.data?.results ?? [],
    roleId,
    atSite,
    siteSeparation,
    device?.role?.id
  )
  // The type picker searches on the server: ask for the one picked.
  const typePicked = useQuery({
    queryKey: ["device-type", deviceTypeId ?? ""],
    queryFn: () => api<DeviceType>(`/api/device-types/${deviceTypeId}/`),
    enabled: siteSeparation && !!deviceTypeId && siteId !== atSite.was,
    staleTime: 5 * 60_000,
  })
  const typeConflict = localConflict(
    typePicked.data ? [typePicked.data] : [],
    deviceTypeId,
    atSite,
    siteSeparation,
    device?.device_type?.id
  )
  const platformConflict = localConflict(
    platforms.data?.results ?? [],
    platformId,
    atSite,
    siteSeparation,
    device?.platform?.id
  )
  const templates = useQuery({
    queryKey: ["export-templates", "device"],
    queryFn: () =>
      apiAll<ExportTemplate>("/api/export-templates/?object_type=device"),
    staleTime: 5 * 60_000,
  })
  const locations = useQuery({
    queryKey: ["locations-picker"],
    queryFn: () => apiAll<LocationPickerOption>("/api/locations/?picker=1"),
    staleTime: 10 * 60_000,
  })
  // A device without a site can still have a location: that one's site.
  const placeSite =
    siteId ??
    locations.data?.results.find((l) => l.id === locationId)?.site_id ??
    null
  const siteLocations = useMemo(
    () =>
      (locations.data?.results ?? []).filter(
        (l) => l.site_id === placeSite || l.id === locationId
      ),
    [locations.data, placeSite, locationId]
  )
  const clusters = useQuery({
    queryKey: ["clusters-picker"],
    queryFn: () => apiAll<ClusterOption>("/api/clusters/?picker=1"),
    staleTime: 10 * 60_000,
  })
  // The site's stations - the section shows only where there are some.
  const stations = useQuery({
    queryKey: ["stations-picker", siteId],
    queryFn: () =>
      apiAll<{ id: string; name: string; controller: { id: string } | null }>(
        `/api/stations/?site=${siteId}`
      ),
    enabled: !!siteId,
    staleTime: 60_000,
  })
  const virtualChassis = useQuery({
    queryKey: ["virtual-chassis-picker"],
    queryFn: () =>
      apiAll<VirtualChassisOption>(allSites("/api/virtual-chassis/")),
    staleTime: 10 * 60_000,
  })
  // Admin-controlled field visibility. Falls back to the documented defaults
  // if the endpoint isn't up yet (404) or the request fails.
  const visibilityQuery = useQuery({
    queryKey: ["device-field-visibility"],
    queryFn: () => api<DeviceFieldVisibility>("/api/device-fields/"),
    staleTime: 10 * 60_000,
    retry: false,
  })
  const visibility = visibilityQuery.data ?? DEFAULT_DEVICE_FIELD_VISIBILITY
  // Airflow's options are the model's own list (/api/dcim/choices/).
  const choices = useDcimChoices()
  // What the topology card shows while this device inherits: its role's
  // lines, else All devices. A saved view's own lines come first on its map.
  const cardConfig = useCardLineConfig()
  const role = (roles.data?.results ?? []).find((r) => r.id === roleId)
  const cardInherited = cardConfig.data
    ? inheritedCardLines(cardConfig.data, role?.slug)
    : null

  // The Room tab: where it stands on a floor plan (device-room-fields.tsx).
  const wasIn = device?.rack ?? device?.cabinet
  const room = useRoomMounting({
    device,
    siteId,
    suggested: role?.default_mount || "floor",
    wasIn: wasIn?.name ?? null,
    leaves: wasIn
      ? null
      : rackId
        ? (racks.data?.results.find((r) => r.id === rackId)?.name ?? "a rack")
        : cabinetId
          ? (cabinet.data?.name ?? "a cabinet")
          : null,
    cantPlace: isPlanning
      ? "A planned change can't change a floor plan."
      : isRange
        ? "Create the devices first, then place them there."
        : null,
  })
  // The tab that opens: where the device is, else the room when it stands
  // on a plan or its role hangs on something.
  const mountTab =
    mountIn ??
    (cabinetId
      ? "cabinet"
      : rackId
        ? "rack"
        : room.placed || role?.default_mount
          ? "room"
          : "rack")

  // Every field's value and setter, by name: what a draft holds and restores.
  const draftFields: Record<string, readonly [unknown, (v: never) => void]> = {
    name: [name, setName],
    deviceTypeId: [deviceTypeId, setDeviceTypeId],
    siteId: [siteId, setSiteId],
    roleId: [roleId, setRoleId],
    platformId: [platformId, setPlatformId],
    configTemplateId: [configTemplateId, setConfigTemplateId],
    localData: [localData, setLocalData],
    statusId: [statusId, setStatusId],
    serial: [serial, setSerial],
    assetTag: [assetTag, setAssetTag],
    softwareVersion: [softwareVersion, setSoftwareVersion],
    warrantyEnd: [warrantyEnd, setWarrantyEnd],
    expectedOn: [expectedOn, setExpectedOn],
    orderRef: [orderRef, setOrderRef],
    description: [description, setDescription],
    rackId: [rackId, setRackId],
    position: [position, setPosition],
    face: [face, setFace],
    side: [side, setSide],
    mount: [mount, setMount],
    mountOffset: [mountOffset, setMountOffset],
    mountSpan: [mountSpan, setMountSpan],
    earPosition: [earPosition, setEarPosition],
    channelKey: [channelKey, setChannelKey],
    mountIn: [mountIn, setMountIn],
    room: [room.picks, room.setPicks],
    cabinetId: [cabinetId, setCabinetId],
    railId: [railId, setRailId],
    dinOffset: [dinOffset, setDinOffset],
    tagIds: [tagIds, setTagIds],
    customFields: [customFields, setCustomFields],
    comments: [comments, setComments],
    prtgSync: [prtgSync, setPrtgSync],
    prtgHost: [prtgHost, setPrtgHost],
    locationId: [locationId, setLocationId],
    roomId: [roomId, setRoomId],
    clusterId: [clusterId, setClusterId],
    airflow: [airflow, setAirflow],
    coolingMethod: [coolingMethod, setCoolingMethod],
    widthMm: [widthMm, setWidthMm],
    heightMm: [heightMm, setHeightMm],
    depthMm: [depthMm, setDepthMm],
    portLabels: [portLabels, setPortLabels],
    latitude: [latitude, setLatitude],
    longitude: [longitude, setLongitude],
    vcId: [vcId, setVcId],
    vcPosition: [vcPosition, setVcPosition],
    vcPriority: [vcPriority, setVcPriority],
    stationId: [stationId, setStationId],
    stationSlot: [stationSlot, setStationSlot],
    topologyCard: [topologyCard, setTopologyCard],
    photoSize: [photoSize, setPhotoSize],
    portName: [portName, setPortName],
    icon: [icon, setIcon],
  }
  useImperativeHandle(handle, () => ({
    snapshot: () =>
      Object.fromEntries(Object.entries(draftFields).map(([k, [v]]) => [k, v])),
  }))
  // Lay a draft over the device once, after the effect above seeded it.
  const draftApplied = useRef(false)
  useEffect(() => {
    if (!draft || draftApplied.current) return
    draftApplied.current = true
    for (const [k, v] of Object.entries(draft))
      if (Object.hasOwn(draftFields, k)) draftFields[k][1](v as never)
    // The setters are stable; this runs once per draft.
  }, [draft])

  const clearRack = () => {
    setRackId(null)
    setPosition("")
    setFace("")
    setSide("")
    setMount("")
    setMountOffset("")
    setMountSpan("")
  }
  const clearCabinet = () => {
    setCabinetId(null)
    setRailId(null)
    setDinOffset("")
  }
  const pickRack = (v: string | null) => {
    setRackId(v)
    setPosition("") // stale unit numbers don't carry across racks
    setMountIn("rack")
    if (v) {
      clearCabinet()
      room.setPlanId(null)
    }
  }
  const pickCabinet = (v: string | null) => {
    setCabinetId(v)
    // A rail and an offset belong to the cabinet they were picked in.
    setRailId(null)
    setDinOffset("")
    setMountIn("cabinet")
    if (v) {
      clearRack()
      room.setPlanId(null)
      fillSite.current = true
    }
  }
  const pickPlan = (v: string | null) => {
    room.setPlanId(v)
    setMountIn("room")
    if (v) {
      clearRack()
      clearCabinet()
    }
  }
  const pickSite = (v: string | null) => {
    if (v === siteId) return
    setSiteId(v)
    setLocationId(null) // locations are per-site
    setRoomId(null)
    // A cabinet at another site can't hold the device any more.
    if (v && cabinetSite && v !== cabinetSite) clearCabinet()
    room.setPlanId(null)
  }

  // ─── Rack placement derived state ────────────────────────────────────────
  const selectedRack = (racks.data?.results ?? []).find((r) => r.id === rackId)
  const selectedType = (types.data?.results ?? []).find(
    (t) => t.id === deviceTypeId
  )
  const rackWidth: "full" | "half" =
    selectedType?.rack_width === "half" ? "half" : "full"
  const deviceHeight = Math.max(1, selectedType?.u_height ?? 1)
  const earOffered = earChoices(selectedType?.rack_mount)
  // No type is drawn, and refused, as full depth (#375).
  const fullDepth = selectedType?.is_full_depth ?? true

  // Half-width devices need a side; default to left. Full-width carries none.
  useEffect(() => {
    if (rackWidth === "half" && side === "") setSide("left")
    if (rackWidth === "full" && side !== "") setSide("")
  }, [rackWidth, side])

  // Side mounting is a 0U-only concept, and it replaces U placement - the
  // backend enforces both; the form just keeps the fields from fighting.
  const isZeroU = selectedType != null && selectedType.u_height === 0
  // Only a type known to take units clears it: before the types load,
  // selectedType is undefined, and a side-mounted strip must keep its mount.
  const takesUnits = selectedType != null && selectedType.u_height !== 0
  useEffect(() => {
    if (takesUnits && mount !== "") {
      setMount("")
      setMountOffset("")
      setMountSpan("")
    }
  }, [takesUnits, mount])
  useEffect(() => {
    if (mount === "") return
    // A side-mounted strip has no U position and no half-width side. `face`
    // SURVIVES: on a 0U strip it names the channel it bolts into, and the
    // elevation uses it to draw the strip on that face only.
    if (position !== "") setPosition("")
    if (side !== "") setSide("")
  }, [mount, position, side])

  // The 0U channels of the rack on the strip's rail and face. A channel no
  // longer offered (another rail, face or rack) goes on the next save.
  const sideMounted = !!rackId && isZeroU && mount !== ""
  const rackPathways = useQuery({
    queryKey: ["rack-pathways", rackId],
    queryFn: () =>
      api<ResolvedPathways>(`/api/rack-pathways/resolved/?rack=${rackId}`),
    enabled: sideMounted && canDo("rackpathway", "view"),
  })
  const channelOpts = channelOptions(
    rackPathways.data?.items ?? [],
    mount,
    face
  )
  const savedChannel =
    device?.rack?.id === rackId
      ? channelKeyOf(rackPathways.data?.items ?? [], device.mount_pathway)
      : ""
  const wantChannel = channelKey ?? savedChannel
  const pickedChannel = channelOpts.some((o) => o.value === wantChannel)
    ? wantChannel
    : ""
  const channelChanged =
    sideMounted && !!rackPathways.data && pickedChannel !== savedChannel

  // One option per possible *lowest* unit, in the rack's visual order (top
  // first). Units where the device would collide render disabled with the
  // blocking device as hint - the backend's overlap rules, which the
  // elevation under the fields draws by too (lib/rack-placement).
  const unitOptions = useMemo(() => {
    if (!selectedRack) return []
    const opts = unitOptionsOf(
      selectedRack,
      rackDevices.data?.results ?? [],
      { face, width: rackWidth, side, fullDepth, height: deviceHeight },
      device?.id
    )
    // Keep a stale/legacy value selectable when editing.
    if (position !== "" && !opts.some((o) => o.value === position)) {
      opts.unshift({ value: position, label: `U${position}` })
    }
    return opts
  }, [
    selectedRack,
    rackDevices.data,
    device?.id,
    face,
    side,
    rackWidth,
    fullDepth,
    deviceHeight,
    position,
  ])

  // "Save and add another": keep the form open with the shared context
  // (site, role, table…) and clear only what names this one.
  const againRef = useRef(false)
  const mutation = useMutation({
    mutationFn: async (): Promise<
      { one: Device } | { many: DeviceBulkCreateResult }
    > => {
      const localContextData = parseJsonObject(localData)
      if (localContextData === undefined) {
        setLocalDataError("Must be a valid JSON object.")
        throw new Error(LOCAL_DATA_INVALID)
      }
      setLocalDataError(null)
      const payload: DeviceWritePayload = {
        name: name.trim(),
        device_type_id: deviceTypeId,
        site_id: siteId,
        role_id: roleId,
        platform_id: platformId,
        status_id: statusId,
        serial_number: serial.trim(),
        asset_tag: assetTag.trim(),
        software_version: softwareVersion.trim(),
        warranty_end: warrantyEnd || null,
        expected_on: expectedOn || null,
        order_ref: orderRef.trim(),
        description: description.trim(),
        tag_ids: tagIds,
        custom_fields: customFields,
        rack_id: rackId,
        position: rackId && position.trim() !== "" ? Number(position) : null,
        face: rackId ? face : "",
        rack_side: rackId && rackWidth === "half" ? side : "",
        mount: rackId && isZeroU ? mount : "",
        mount_offset_mm:
          rackId && mount !== "" && mountOffset.trim() !== ""
            ? Number(mountOffset)
            : null,
        mount_span_u:
          rackId && mount !== "" && mountSpan.trim() !== ""
            ? Number(mountSpan)
            : null,
        ...(channelChanged ? { mount_pathway_key: pickedChannel } : {}),
        // A position the new type doesn't offer goes back to its default.
        ear_position: (earOffered as string[]).includes(earPosition)
          ? (earPosition as EarChoice)
          : "",
        // No offset with a rail: the server takes the first gap that fits.
        cabinet_id: cabinetId,
        din_rail_id: cabinetId ? railId : null,
        din_offset_mm:
          cabinetId && railId && dinOffset.trim() !== ""
            ? Number(dinOffset)
            : null,
        comments: comments.trim(),
        airflow,
        cooling_method: coolingMethod,
        width_mm: mmOrNull(widthMm),
        height_mm: mmOrNull(heightMm),
        depth_mm: mmOrNull(depthMm),
        port_labels: portLabels,
        latitude: latitude.trim() !== "" ? latitude.trim() : null,
        longitude: longitude.trim() !== "" ? longitude.trim() : null,
        location_id: locationId,
        room_id: roomId,
        cluster_id: clusterId,
        config_template_id: configTemplateId,
        local_context_data: localContextData,
        virtual_chassis_id: vcId,
        vc_position:
          vcId && vcPosition.trim() !== "" ? Number(vcPosition) : null,
        vc_priority:
          vcId && vcPriority.trim() !== "" ? Number(vcPriority) : null,
        // Blank slot: the server picks the station's next free one.
        station_id: stationId,
        station_slot:
          stationId && stationSlot.trim() !== "" ? Number(stationSlot) : null,
        topology_card: topologyCard,
        topology_photo_size: photoSize ?? "",
        topology_port_name: portName ?? "",
        icon,
        // Only while PRTG is on: the field is not shown otherwise.
        ...(prtgOn ? { prtg_sync: prtgSync, prtg_host: prtgHost.trim() } : {}),
      }
      // The mounting first: refused, nothing is saved yet.
      if (!isPlanning) await room.commit()
      if (isRange && !isPlanning) {
        // One request, all or nothing: the server makes every name, and
        // gives each the groups and profiles picked here.
        const many = await api<DeviceBulkCreateResult>(
          "/api/devices/bulk-create/",
          {
            method: "POST",
            body: JSON.stringify({
              ...payload,
              ...(groupsDraft.show && groupsDraft.ids.length
                ? { application_group_ids: groupsDraft.ids }
                : {}),
              ...(profilesDraft.show && profilesDraft.ids.length
                ? { profile_ids: profilesDraft.ids }
                : {}),
            }),
          }
        )
        return { many }
      }
      const saved = neighbor
        ? await api<Device>(`/api/monitoring/neighbors/${neighbor.id}/add/`, {
            method: "POST",
            body: JSON.stringify({ ...payload, connection }),
          })
        : addressId
          ? await api<Device>(`/api/discovery/addresses/${addressId}/device/`, {
              method: "POST",
              body: JSON.stringify(payload),
            })
          : await saveObject<Device>({
              objectType: "api.device",
              endpoint: "/api/devices/",
              id: isEdit ? device!.id : undefined,
              base: device,
              payload,
              // Planning a range stages one create per name.
              names: isRange ? rangeNames : undefined,
            })
      await bindingDrafts.commit()
      await scanExempt.commit()
      await groupsDraft.commit({ kind: "device", id: saved.id })
      await profilesDraft.commit({ kind: "device", id: saved.id })
      return { one: saved }
    },
    onSuccess: (r) => {
      if ("many" in r) {
        qc.invalidateQueries({ queryKey: ["devices"] })
        qc.invalidateQueries({ queryKey: ["devices-picker"] })
        qc.invalidateQueries({ queryKey: ["device-profile-assignments"] })
        qc.invalidateQueries({ queryKey: ["device-profile"] })
        invalidatePortCounts(qc)
        toast.success(`Created ${r.many.count} devices`)
        if (againRef.current) {
          againRef.current = false
          setName("")
          return
        }
        onSavedMany?.(r.many)
        return
      }
      const saved = r.one
      qc.invalidateQueries({ queryKey: ["devices"] })
      qc.invalidateQueries({ queryKey: ["devices-picker"] })
      qc.invalidateQueries({ queryKey: ["device", saved.id] })
      // A new device brings its type's ports; a stack move moves them.
      invalidatePortCounts(qc)
      if (saved.cabinet || device?.cabinet) invalidateCabinetDeviceViews(qc)
      if (neighbor) {
        invalidateNeighbors(qc)
        qc.invalidateQueries({ queryKey: ["topology"] })
        qc.invalidateQueries({ queryKey: ["device-topology"] })
      }
      if (addressId) invalidateAddressHost(qc)
      toast.success(isEdit ? `Updated ${saved.name}` : `Created ${saved.name}`)
      if (showPrtgSaveToast(saved.prtg_plan))
        qc.invalidateQueries({ queryKey: ["prtg-plan"] })
      if (againRef.current) {
        againRef.current = false
        setName("")
        setSerial("")
        setAssetTag("")
        setWarrantyEnd("")
        return
      }
      onSaved(saved, {
        send: sendAfter && canSendAfter,
        ...(room.placeOn
          ? { place: { planId: room.placeOn, mount: room.mount } }
          : {}),
      })
    },
    onError: (err) => {
      if (err.message === LOCAL_DATA_INVALID) return
      if (err instanceof MountRefused) {
        setMountIn("room")
        toast.error(err.message)
        return
      }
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
          <FormSection title="Device" card>
            <FormText
              label="Name"
              required
              autoFocus={!isEdit}
              value={name}
              onChange={setName}
              mono
              placeholder="sw-fra-01"
              error={fieldErrors.name}
            />
            <NameRangeHint name={name} editing={isEdit} noun="devices" />
            <div className="grid gap-3 @md:grid-cols-2">
              <DeviceTypePicker
                required
                value={deviceTypeId}
                onChange={setDeviceTypeId}
                siteId={siteSeparation ? siteId : undefined}
                error={typeConflict ?? fieldErrors.device_type_id}
              />
              <FormStatusSelect
                value={statusId}
                onChange={setStatusId}
                options={statuses.data?.results ?? []}
                error={fieldErrors.status_id}
              />
            </div>
            <FormCombobox
              label="Site"
              required
              hint={siteLocked ? "locked to your site" : undefined}
              value={siteId}
              onChange={pickSite}
              noneLabel="No site"
              disabled={siteLocked}
              options={sites.options.map((s) => ({
                value: s.id,
                label: s.name,
              }))}
              error={fieldErrors.site_id}
              searchPlaceholder="Search sites…"
              emptyText="No sites."
            />
            {visibility.location && (
              <div className="grid gap-3 @md:grid-cols-2">
                <FormCombobox
                  label="Location"
                  hint="optional"
                  value={locationId}
                  onChange={(v) => {
                    setLocationId(v)
                    setRoomId(null) // rooms are per-location
                  }}
                  options={siteLocations.map((l) => ({
                    value: l.id,
                    label: l.name,
                  }))}
                  noneLabel="No location"
                  placeholder={
                    placeSite ? "Select a location…" : "Pick a site first"
                  }
                  searchPlaceholder="Search locations…"
                  emptyText="No locations in this site."
                  disabled={!placeSite}
                  error={fieldErrors.location_id}
                />
                <FormRoomCombobox
                  locationId={locationId}
                  site={{ id: placeSite, locations: siteLocations }}
                  value={roomId}
                  onChange={(id, inLocation) => {
                    setRoomId(id)
                    if (inLocation && !locationId) setLocationId(inLocation)
                  }}
                  error={fieldErrors.room_id}
                />
              </div>
            )}
            <div className="grid gap-3 @md:grid-cols-2">
              <FormCombobox
                label="Role"
                hint="optional"
                value={roleId}
                onChange={setRoleId}
                options={scopedOptions(
                  roles.data?.results ?? [],
                  siteId,
                  siteSeparation,
                  (r) => ({ color: r.color }),
                  roleId
                )}
                noneLabel="No role"
                placeholder="Select a role…"
                searchPlaceholder="Search roles…"
                emptyText="No device roles."
                error={roleConflict ?? fieldErrors.role_id}
                quickAdd={
                  <QuickAddDialog
                    title="New device role"
                    endpoint="/api/device-roles/"
                    fixed={quickAddScope(siteId, siteSeparation, editableSites)}
                    fields={[
                      { name: "name", label: "Name", required: true },
                      {
                        name: "description",
                        label: "Description",
                        type: "textarea",
                      },
                    ]}
                    onCreated={(r) => {
                      qc.invalidateQueries({
                        queryKey: ["device-roles-picker"],
                      })
                      setRoleId(r.id)
                    }}
                  />
                }
              />
              <div className="grid content-start gap-1.5">
                <FormCombobox
                  label="Platform"
                  hint="optional"
                  value={platformId}
                  onChange={setPlatformId}
                  options={scopedOptions(
                    platforms.data?.results ?? [],
                    siteId,
                    siteSeparation,
                    undefined,
                    platformId
                  )}
                  noneLabel="No platform"
                  placeholder="Select a platform…"
                  searchPlaceholder="Search platforms…"
                  emptyText="No platforms."
                  error={platformConflict ?? fieldErrors.platform_id}
                  quickAdd={
                    <QuickAddDialog
                      title="New platform"
                      endpoint="/api/platforms/"
                      fixed={quickAddScope(
                        siteId,
                        siteSeparation,
                        editableSites
                      )}
                      fields={[{ name: "name", label: "Name", required: true }]}
                      onCreated={(p) => {
                        qc.invalidateQueries({ queryKey: ["platforms-picker"] })
                        setPlatformId(p.id)
                      }}
                    />
                  }
                />
                <FoundPlatformHint
                  findings={found}
                  value={platformId}
                  scope={quickAddScope(siteId, siteSeparation, editableSites)}
                  onUse={setPlatformId}
                />
              </div>
            </div>
            <FormText
              label="Software version"
              value={softwareVersion}
              onChange={setSoftwareVersion}
              mono
              placeholder="17.9.4a"
              error={fieldErrors.software_version}
            />
            <FoundHint
              findings={found}
              place="software_version"
              value={softwareVersion}
              onUse={setSoftwareVersion}
            />
            <FormCombobox
              label="Config template"
              hint="overrides role/platform"
              value={configTemplateId}
              onChange={setConfigTemplateId}
              options={(templates.data?.results ?? []).map((t) => ({
                value: t.id,
                label: t.name,
              }))}
              noneLabel="Inherit from role/platform"
              placeholder="Inherit from role/platform"
              searchPlaceholder="Search templates…"
              emptyText="No device export templates."
              error={fieldErrors.config_template_id}
            />
          </FormSection>
          {ipSection}
          {neighbor && connection && (
            <NeighborConnectionSection
              switchName={neighbor.seen_by?.label ?? neighbor.device.name}
              prefill={neighbor.prefill}
              value={connection}
              onChange={setConnection}
              canCable={canDo("cable", "add")}
              errors={fieldErrors}
            />
          )}
          <FormSection title="Notes" card>
            <FormTextarea
              label="Description"
              value={description}
              onChange={setDescription}
              error={fieldErrors.description}
            />

            {visibility.comments && (
              <FormTextarea
                label="Comments"
                hint="optional"
                value={comments}
                onChange={setComments}
                error={fieldErrors.comments}
              />
            )}
          </FormSection>
          <FormSection title="Config context" card>
            <FormTextarea
              label="Local context data"
              info="Merged over every matching config context, so these keys win."
              rows={6}
              placeholder='{"default_route": "192.0.2.1"}'
              value={localData}
              onChange={(v) => {
                setLocalData(v)
                setLocalDataError(null)
              }}
              error={localDataError ?? fieldErrors.local_context_data}
            />
          </FormSection>
          <FormSection title="Topology card" card>
            <Field
              label="Card lines"
              group
              info="Device, then view, then role, then All devices."
              error={fieldErrors.topology_card}
            >
              <CardLinesEditor
                value={topologyCard}
                onChange={setTopologyCard}
                config={cardConfig.data}
                inherited={cardInherited?.fields ?? []}
                from={
                  cardInherited?.from.level === "role" && role ? (
                    <ColorBadge name={role.name} color={role.color} />
                  ) : (
                    "All devices"
                  )
                }
              />
            </Field>
            <TopologyPhotoSizeSelect
              label="Photo size"
              value={photoSize}
              onChange={setPhotoSize}
              error={fieldErrors.topology_photo_size}
            />
            <TopologyPortNameSelect
              value={portName}
              onChange={setPortName}
              error={fieldErrors.topology_port_name}
            />
            <FormIcon
              label="Icon"
              hint="blank uses the type's, then the role's"
              value={icon}
              onChange={setIcon}
              error={fieldErrors.icon}
            />
          </FormSection>
        </FormColumn>

        <FormColumn>
          <FormSection title="Hardware" card>
            <div className="grid gap-3 @md:grid-cols-2">
              <div className="grid content-start gap-1.5">
                <FormText
                  label="Serial number"
                  value={serial}
                  onChange={setSerial}
                  mono
                  error={fieldErrors.serial_number}
                />
                <FoundHint
                  findings={found}
                  place="serial_number"
                  value={serial}
                  onUse={setSerial}
                />
              </div>
              <FormText
                label="Asset tag"
                value={assetTag}
                onChange={setAssetTag}
                mono
                error={fieldErrors.asset_tag}
              />
              <FormDate
                label="Warranty end"
                value={warrantyEnd}
                onChange={setWarrantyEnd}
                error={fieldErrors.warranty_end}
              />
              <FormText
                label="Order reference"
                value={orderRef}
                onChange={setOrderRef}
                mono
                error={fieldErrors.order_ref}
              />
              <FormDate
                label="Expected on"
                value={expectedOn}
                onChange={setExpectedOn}
                error={fieldErrors.expected_on}
              />
            </div>
            {(visibility.airflow || visibility.cooling_method) && (
              <div className="grid gap-3 @md:grid-cols-2">
                {visibility.airflow && (
                  <FormSelect
                    label="Airflow"
                    value={airflow === "" ? null : airflow}
                    onChange={(v) => setAirflow(v ?? "")}
                    noneLabel="-"
                    options={choices.airflow}
                    error={fieldErrors.airflow}
                  />
                )}
                {visibility.cooling_method && (
                  <FormSelect
                    label="Cooling"
                    info="Blank takes the device type's; nothing set anywhere reads as air."
                    value={coolingMethod === "" ? null : coolingMethod}
                    onChange={(v) => setCoolingMethod(v ?? "")}
                    noneLabel="Inherit"
                    placeholder="Inherit"
                    options={choices.cooling_method}
                    error={fieldErrors.cooling_method}
                  />
                )}
              </div>
            )}
            <div className="grid gap-3 @md:grid-cols-3">
              {(
                [
                  ["Width (mm)", "width_mm", widthMm, setWidthMm],
                  ["Height (mm)", "height_mm", heightMm, setHeightMm],
                  ["Depth (mm)", "depth_mm", depthMm, setDepthMm],
                ] as const
              ).map(([label, key, value, set], i) => (
                <FormText
                  key={key}
                  label={label}
                  info={
                    i === 0
                      ? "Blank takes the device type's. Sizes the device on floor plans and in 3D."
                      : undefined
                  }
                  {...MM_INPUT}
                  min={1}
                  placeholder={mmText(selectedType?.[key])}
                  value={value}
                  onChange={set}
                  error={fieldErrors[key]}
                />
              ))}
            </div>
            <FormSelect
              label="Port labels"
              value={portLabels === "" ? null : portLabels}
              onChange={(v) => setPortLabels((v ?? "") as DevicePortLabels)}
              noneLabel="Inherit"
              options={PORT_LABEL_OPTIONS}
              error={fieldErrors.port_labels}
            />
          </FormSection>

          {(visibility.cluster ||
            visibility.latitude ||
            visibility.longitude) && (
            <FormSection
              title={visibility.cluster ? "Placement" : "Coordinates"}
              card
            >
              {visibility.cluster && (
                <FormCombobox
                  label="Cluster"
                  hint="optional"
                  value={clusterId}
                  onChange={setClusterId}
                  options={(clusters.data?.results ?? []).map((c) => ({
                    value: c.id,
                    label: c.name,
                  }))}
                  noneLabel="No cluster"
                  placeholder="Select a cluster…"
                  searchPlaceholder="Search clusters…"
                  emptyText="No clusters."
                  error={fieldErrors.cluster_id}
                />
              )}
              {(visibility.latitude || visibility.longitude) && (
                <div className="grid gap-3 @md:grid-cols-2">
                  {visibility.latitude && (
                    <FormText
                      label="Latitude"
                      hint="optional"
                      type="number"
                      inputMode="decimal"
                      mono
                      value={latitude}
                      onChange={setLatitude}
                      placeholder="55.6761"
                      error={fieldErrors.latitude}
                    />
                  )}
                  {visibility.longitude && (
                    <FormText
                      label="Longitude"
                      hint="optional"
                      type="number"
                      inputMode="decimal"
                      mono
                      value={longitude}
                      onChange={setLongitude}
                      placeholder="12.5683"
                      error={fieldErrors.longitude}
                    />
                  )}
                </div>
              )}
            </FormSection>
          )}

          <FormSection title="Mounting" card>
            <SegmentedTabs
              items={[
                { value: "rack", label: "Rack" },
                { value: "cabinet", label: "Cabinet" },
                { value: "room", label: "Room" },
              ]}
              value={mountTab}
              onValueChange={setMountIn}
            />
            {mountTab === "room" ? (
              <DeviceRoomFields
                room={room}
                siteName={sites.options.find((s) => s.id === siteId)?.name}
                locationId={locationId}
                roomId={roomId}
                locations={siteLocations}
                onPickPlan={pickPlan}
              />
            ) : mountTab === "cabinet" ? (
              <DeviceCabinetFields
                name={name}
                siteId={siteId}
                cabinetId={cabinetId}
                onCabinetChange={pickCabinet}
                cabinet={cabinet.data}
                railId={railId}
                onRailChange={setRailId}
                offset={dinOffset}
                onOffsetChange={setDinOffset}
                deviceId={device?.id}
                deviceType={selectedType}
                errors={fieldErrors}
              />
            ) : (
              <>
                <RackPicker
                  hint="optional"
                  value={rackId}
                  onChange={pickRack}
                  noneLabel="No rack"
                  placeholder="Select a rack…"
                  error={fieldErrors.rack_id}
                  quickAdd={
                    <QuickAddDialog
                      title="New rack"
                      endpoint="/api/racks/"
                      fields={[
                        { name: "name", label: "Name", required: true },
                        {
                          name: "site_id",
                          label: "Site",
                          type: "combobox",
                          endpoint: "/api/sites/?picker=1",
                          queryKey: "sites-picker",
                          required: true,
                        },
                      ]}
                      onCreated={(r) => {
                        qc.invalidateQueries({ queryKey: ["racks-picker"] })
                        pickRack(r.id)
                      }}
                    />
                  }
                />
                <div className="grid gap-3 @md:grid-cols-2">
                  <FormCombobox
                    label="Position (U)"
                    info="The device's lowest unit. Or click a free unit in the elevation below - the face you click sets Face."
                    value={position === "" ? null : position}
                    onChange={(v) => setPosition(v ?? "")}
                    options={unitOptions}
                    noneLabel="Not racked"
                    placeholder={
                      rackId ? "Pick a unit…" : "Select a rack first"
                    }
                    searchPlaceholder="Search units…"
                    emptyText={
                      rackId
                        ? rackDevices.isLoading
                          ? "Loading units…"
                          : "No free units."
                        : "Select a rack first."
                    }
                    disabled={!rackId}
                    error={fieldErrors.position}
                  />
                  <FormSelect
                    label="Face"
                    value={face === "" ? null : face}
                    onChange={(v) => setFace((v as "front" | "rear") ?? "")}
                    noneLabel="-"
                    options={[
                      { value: "front", label: "Front" },
                      { value: "rear", label: "Rear" },
                    ]}
                    error={fieldErrors.face}
                  />
                  {earOffered.length > 1 && mount === "" && (
                    <FormSelect
                      label="Ear position"
                      value={earPosition || null}
                      onChange={(v) => setEarPosition(v ?? "")}
                      noneLabel={`Type's (${EAR_POSITION_LABELS[rackMountOf(selectedType?.rack_mount).position || "front"]})`}
                      options={earOffered.map((p) => ({
                        value: p,
                        label: EAR_CHOICE_LABELS[p],
                      }))}
                      error={fieldErrors.ear_position}
                    />
                  )}
                  {rackWidth === "half" && (
                    <FormSelect
                      label="Side (half-width)"
                      value={side === "" ? null : side}
                      onChange={(v) =>
                        setSide(v === "right" ? "right" : "left")
                      }
                      options={[
                        { value: "left", label: "Left half" },
                        { value: "right", label: "Right half" },
                      ]}
                      error={fieldErrors.rack_side}
                    />
                  )}
                </div>
                {isZeroU && rackId && (
                  <div className="grid gap-3">
                    <FormSelect
                      label="Side mount (0U)"
                      hint="Vertical strips (PDUs) bolt to a rail instead of taking units"
                      value={mount === "" ? null : mount}
                      onChange={(v) =>
                        setMount(
                          v === "side_left" || v === "side_right" ? v : ""
                        )
                      }
                      noneLabel="Not side-mounted"
                      options={[
                        { value: "side_left", label: "Left rail" },
                        { value: "side_right", label: "Right rail" },
                      ]}
                      error={fieldErrors.mount}
                    />
                    {mount !== "" && (
                      <>
                        <FormSelect
                          label="Channel"
                          hint="Which face the strip is reachable from - blank shows it on both elevations"
                          value={face === "" ? null : face}
                          onChange={(v) =>
                            setFace(v === "front" || v === "rear" ? v : "")
                          }
                          noneLabel="Unspecified (both)"
                          options={[
                            { value: "front", label: "Front channel" },
                            { value: "rear", label: "Rear channel" },
                          ]}
                          error={fieldErrors.face}
                        />
                        {channelOpts.length > 0 && (
                          <FormSelect
                            label="0U channel"
                            value={pickedChannel || null}
                            onChange={(v) => setChannelKey(v ?? "")}
                            noneLabel="None"
                            options={channelOpts}
                            error={
                              fieldErrors.mount_pathway_key ||
                              fieldErrors.mount_pathway_id
                            }
                          />
                        )}
                        <div className="grid gap-3 @md:grid-cols-2">
                          <FormText
                            label="Offset from base (mm)"
                            value={mountOffset}
                            onChange={setMountOffset}
                            placeholder={String(
                              selectedType?.rack_mount?.side_offset_mm ?? 0
                            )}
                            error={fieldErrors.mount_offset_mm}
                          />
                          <FormText
                            label="Span (U)"
                            value={mountSpan}
                            onChange={setMountSpan}
                            placeholder="auto (~¾ rack)"
                            error={fieldErrors.mount_span_u}
                          />
                        </div>
                      </>
                    )}
                  </div>
                )}
                {rackId && mount === "" && (
                  <RackPlacement
                    rackId={rackId}
                    devices={rackDevices.data?.results}
                    deviceId={device?.id}
                    name={name}
                    position={position}
                    face={face}
                    mount={{
                      width: rackWidth,
                      side,
                      fullDepth,
                      height: deviceHeight,
                    }}
                    onPlace={(p, f) => {
                      setPosition(String(p))
                      setFace(f)
                    }}
                  />
                )}
              </>
            )}
            {mountTab !== "room" && room.leaves && room.placed && (
              <p className="text-sm text-muted-foreground">
                Saving takes it off the floor plan.
              </p>
            )}
          </FormSection>

          <FormSection title="Stack membership" card>
            <FormCombobox
              label="Virtual chassis"
              hint="optional"
              value={vcId}
              onChange={setVcId}
              options={(virtualChassis.data?.results ?? []).map((v) => ({
                value: v.id,
                label: v.name,
              }))}
              noneLabel="Not stacked"
              placeholder="Select a virtual chassis…"
              searchPlaceholder="Search virtual chassis…"
              emptyText="No virtual chassis."
              error={fieldErrors.virtual_chassis_id}
            />
            <div className="grid gap-3 @md:grid-cols-2">
              <FormText
                label="Position"
                hint={vcId ? undefined : "pick a chassis first"}
                type="number"
                value={vcPosition}
                onChange={setVcPosition}
                placeholder="1"
                error={fieldErrors.vc_position}
              />
              <FormText
                label="Priority"
                hint={vcId ? undefined : "pick a chassis first"}
                type="number"
                value={vcPriority}
                onChange={setVcPriority}
                placeholder="128"
                error={fieldErrors.vc_priority}
              />
            </div>
          </FormSection>

          {(stationId || (stations.data?.results.length ?? 0) > 0) && (
            <FormSection title="Station" card>
              <div className="grid gap-3 @md:grid-cols-[minmax(0,1fr)_8rem]">
                <FormCombobox
                  label="Station"
                  hint="optional"
                  value={stationId}
                  onChange={(v) => {
                    setStationId(v)
                    if (v !== device?.station?.id) setStationSlot("")
                  }}
                  options={[
                    ...(device?.station &&
                    !stations.data?.results.some(
                      (s) => s.id === device.station!.id
                    )
                      ? [
                          {
                            value: device.station.id,
                            label: device.station.name,
                          },
                        ]
                      : []),
                    ...(stations.data?.results ?? []).map((s) => ({
                      value: s.id,
                      label: s.name,
                    })),
                  ]}
                  noneLabel="No station"
                  placeholder="Select a station…"
                  searchPlaceholder="Search stations…"
                  emptyText="No stations at this site."
                  disabled={!!device?.station?.is_controller}
                  error={fieldErrors.station_id}
                />
                <FormText
                  label="Slot"
                  type="number"
                  inputMode="numeric"
                  value={stationSlot}
                  onChange={setStationSlot}
                  placeholder={stationId ? "Next free" : ""}
                  disabled={!stationId}
                  error={fieldErrors.station_slot}
                />
              </div>
            </FormSection>
          )}

          {prtgOn && (
            <FormSection title="PRTG" card>
              <PrtgSyncSelect
                value={prtgSync}
                onChange={setPrtgSync}
                error={fieldErrors.prtg_sync}
                host={prtgHost}
                onHostChange={setPrtgHost}
                hostError={fieldErrors.prtg_host}
              />
            </FormSection>
          )}

          {scanExempt.show && (
            <FormSection title="Discovery" card>
              <ScanExemptField draft={scanExempt} />
            </FormSection>
          )}

          {device?.id && (
            <BindingDraftsProvider value={bindingDrafts}>
              <FormSection title="Monitoring" card>
                <MonitoringEngineField
                  scope="device"
                  objectId={device.id}
                  disabled={!canDo("device", "change")}
                />
              </FormSection>
            </BindingDraftsProvider>
          )}
        </FormColumn>
      </FormColumns>

      {groupsDraft.show && (
        <WriteGate
          writes="POST /api/application-group-assignments/set/"
          className="flex [&>*]:w-full"
        >
          <ApplicationGroupsField
            value={groupsDraft.ids}
            onChange={groupsDraft.setIds}
          />
        </WriteGate>
      )}
      {profilesDraft.show && (
        <WriteGate
          writes="POST /api/device-profile-assignments/set/"
          className="flex [&>*]:w-full"
        >
          <DeviceProfilesField
            value={profilesDraft.ids}
            onChange={profilesDraft.setIds}
          />
        </WriteGate>
      )}

      <Field label="Tags" error={fieldErrors.tag_ids}>
        {" "}
        <TagMultiSelect
          options={tags.data?.results ?? []}
          value={tagIds}
          onChange={setTagIds}
          current={device?.tags}
        />{" "}
      </Field>

      <CustomFieldInputs
        model="device"
        value={customFields}
        onChange={setCustomFields}
      />
      {canSendAfter && !room.placeOn && (
        <FormCheckbox
          label="Send to another site"
          checked={sendAfter}
          onChange={setSendAfter}
        />
      )}
      <FormFooter
        writes={
          neighbor
            ? "POST /api/monitoring/neighbors/{}/add/"
            : addressId
              ? "POST /api/discovery/addresses/{}/device/"
              : undefined
        }
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={
          room.placeOn
            ? "Save and place on plan"
            : isEdit
              ? "Save changes"
              : isRange
                ? `Create ${rangeNames.length} devices`
                : "Create device"
        }
        secondary={
          isEdit || single || room.placeOn ? undefined : (
            <Button
              type="button"
              variant="outline"
              disabled={mutation.isPending}
              onClick={() => {
                againRef.current = true
                mutation.mutate()
              }}
            >
              Save and add another
            </Button>
          )
        }
      />
    </form>
  )
}
