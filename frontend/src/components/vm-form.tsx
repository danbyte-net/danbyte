import {
  FoundHint,
  FoundPlatformHint,
} from "@/components/discovery/found-value"
import { useHostFindings } from "@/components/discovery/host-findings"
import { WriteGate } from "@/components/change-sets/write-gate"
import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useSiteOptions } from "@/lib/use-site-options"
import { useDefaultSite } from "@/lib/use-working-site"
import { useMe } from "@/lib/use-me"
import { quickAddScope, localConflict, scopedOptions } from "@/lib/locality"
import { toast } from "sonner"

import { invalidateAddressHost } from "@/components/discovery/add-host"
import {
  api,
  type AddressHostStart,
  type DeviceRoleOption,
  type PlatformOption,
  type PrtgSync,
  type Status,
  type VirtualMachine,
  type VirtualMachineWritePayload,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import {
  FormCheckbox,
  FormColumn,
  FormColumns,
  FormSection,
  FormCombobox,
  FormStatusSelect,
  QuickAddDialog,
  UnitInput,
  MEMORY_UNITS,
  DISK_UNITS,
  FormFooter,
  FormTags,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { DevicePicker } from "@/components/device-picker"
import { IpPicker } from "@/components/ip-picker"
import { CustomFieldInputs } from "@/components/custom-field-inputs"
import {
  DeviceProfilesField,
  useHostProfilesDraft,
} from "@/components/device-profile-assign"
import {
  ApplicationGroupsField,
  useHostGroupsDraft,
} from "@/components/application-group-assign"
import { usePlanTarget, useSaveObject } from "@/lib/save-object"
import { jsonObjectText, parseJsonObject } from "@/lib/json-object"
import { usePrtgEnabled } from "@/components/prtg/group-picker"
import {
  ScanExemptField,
  useScanExemptDraft,
} from "@/components/discovery/scan-exempt-field"
import {
  PrtgSyncSelect,
  showPrtgSaveToast,
} from "@/components/prtg/prtg-sync-select"

interface MiniNamed {
  id: string
  name: string
}

/** Parse a numeric text input → number | null (blank/invalid → null). */
function numOrNull(s: string): number | null {
  const t = s.trim()
  if (t === "") return null
  const n = Number(t)
  return Number.isFinite(n) ? n : null
}

// Thrown when the local-context-data text is not a JSON object: the field
// shows the error, so no toast.
const LOCAL_DATA_INVALID = "Invalid local context data."

export interface VmFormProps {
  vm?: VirtualMachine
  onSaved: (saved: VirtualMachine) => void
  onCancel: () => void
  /** Create only: the address the VM is for. Saving gives it the address,
   * with the services on it. */
  address?: AddressHostStart
}

export function VmForm({ vm, onSaved, onCancel, address }: VmFormProps) {
  const isEdit = !!vm
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const saveObject = useSaveObject()
  const groupsDraft = useHostGroupsDraft(vm ? { kind: "vm", id: vm.id } : null)
  // Discovery's "Do not scan" (#451): written once the VM saved; not offered
  // while planning (the exempt call is not staged).
  const planning = !!usePlanTarget()
  const scanExempt = useScanExemptDraft("virtual_machine", planning ? null : vm)
  const profilesDraft = useHostProfilesDraft(
    vm ? { kind: "vm", id: vm.id } : null
  )

  const [name, setName] = useState(vm?.name ?? address?.name ?? "")
  const [clusterId, setClusterId] = useState<string | null>(
    vm?.cluster.id ?? null
  )
  const [groupId, setGroupId] = useState<string | null>(vm?.group?.id ?? null)
  const [deviceId, setDeviceId] = useState<string | null>(
    vm?.device?.id ?? null
  )
  const [siteId, setSiteId] = useState<string | null>(
    vm?.site?.id ?? address?.site_id ?? null
  )
  const { siteSeparation, editableSites } = useMe()
  const [roleId, setRoleId] = useState<string | null>(vm?.role?.id ?? null)
  const [platformId, setPlatformId] = useState<string | null>(
    vm?.platform?.id ?? null
  )
  const [primaryIpId, setPrimaryIpId] = useState<string | null>(
    vm?.primary_ip?.id ?? address?.id ?? null
  )
  const [statusId, setStatusId] = useState<string | null>(
    vm?.status?.id ?? null
  )
  const [vcpus, setVcpus] = useState(vm?.vcpus != null ? String(vm.vcpus) : "")
  const [memoryMb, setMemoryMb] = useState(
    vm?.memory_mb != null ? String(vm.memory_mb) : ""
  )
  const [diskGb, setDiskGb] = useState(
    vm?.disk_gb != null ? String(vm.disk_gb) : ""
  )
  const [softwareVersion, setSoftwareVersion] = useState(
    vm?.software_version ?? ""
  )
  // Build: what a runner needs to (re)create the VM.
  const [intended, setIntended] = useState(vm?.intended ?? false)
  const [representsId, setRepresentsId] = useState<string | null>(
    vm?.represents_device?.id ?? null
  )
  const [vmid, setVmid] = useState(vm?.vmid != null ? String(vm.vmid) : "")
  const [cpuType, setCpuType] = useState(vm?.cpu_type ?? "")
  const [sockets, setSockets] = useState(
    vm?.sockets != null ? String(vm.sockets) : ""
  )
  const [image, setImage] = useState(vm?.image ?? "")
  const [storage, setStorage] = useState(vm?.storage ?? "")
  const [description, setDescription] = useState(vm?.description ?? "")
  const [localData, setLocalData] = useState(
    jsonObjectText(vm?.local_context_data)
  )
  const [localDataError, setLocalDataError] = useState<string | null>(null)
  const [tagIds, setTagIds] = useState<number[]>(
    vm?.tags.map((t) => t.id) ?? []
  )
  const [customFields, setCustomFields] = useState<Record<string, unknown>>(
    vm?.custom_fields ?? {}
  )
  const prtgOn = usePrtgEnabled()
  const [prtgSync, setPrtgSync] = useState<PrtgSync>(vm?.prtg_sync ?? "inherit")
  const [prtgHost, setPrtgHost] = useState(vm?.prtg_host ?? "")

  useEffect(() => {
    if (!vm) return
    setName(vm.name)
    setClusterId(vm.cluster.id)
    setGroupId(vm.group?.id ?? null)
    setDeviceId(vm.device?.id ?? null)
    setSiteId(vm.site?.id ?? null)
    setRoleId(vm.role?.id ?? null)
    setPlatformId(vm.platform?.id ?? null)
    setPrimaryIpId(vm.primary_ip?.id ?? null)
    setStatusId(vm.status?.id ?? null)
    setVcpus(vm.vcpus != null ? String(vm.vcpus) : "")
    setMemoryMb(vm.memory_mb != null ? String(vm.memory_mb) : "")
    setDiskGb(vm.disk_gb != null ? String(vm.disk_gb) : "")
    setSoftwareVersion(vm.software_version ?? "")
    setIntended(vm.intended ?? false)
    setRepresentsId(vm.represents_device?.id ?? null)
    setVmid(vm.vmid != null ? String(vm.vmid) : "")
    setCpuType(vm.cpu_type ?? "")
    setSockets(vm.sockets != null ? String(vm.sockets) : "")
    setImage(vm.image ?? "")
    setStorage(vm.storage ?? "")
    setDescription(vm.description)
    setLocalData(jsonObjectText(vm.local_context_data))
    setLocalDataError(null)
    setTagIds(vm.tags.map((t) => t.id))
    setCustomFields(vm.custom_fields ?? {})
    setPrtgSync(vm.prtg_sync ?? "inherit")
    setPrtgHost(vm.prtg_host ?? "")
    reset()
  }, [vm, reset])

  const clusters = useQuery({
    queryKey: ["clusters-picker"],
    queryFn: () => apiAll<MiniNamed>("/api/clusters/?picker=1"),
    staleTime: 10 * 60_000,
  })
  // A group lives below one cluster, so only the chosen cluster's are offered.
  const groups = useQuery({
    queryKey: ["vm-groups-picker", clusterId],
    queryFn: () =>
      apiAll<MiniNamed>(`/api/vm-groups/?picker=1&cluster=${clusterId}`),
    enabled: !!clusterId,
    staleTime: 60_000,
  })
  const sites = useSiteOptions()
  useDefaultSite(siteId, setSiteId, sites.options, isEdit)
  const roles = useQuery({
    queryKey: ["device-roles-picker"],
    queryFn: () => apiAll<DeviceRoleOption>("/api/device-roles/?picker=1"),
    staleTime: 10 * 60_000,
  })
  // What was read from the host and is not recorded (#451).
  const { overview: found } = useHostFindings(
    vm ? { kind: "virtual_machine", id: vm.id } : null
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
    was: vm?.site?.id ?? null,
  }
  const roleConflict = localConflict(
    roles.data?.results ?? [],
    roleId,
    atSite,
    siteSeparation,
    vm?.role?.id
  )
  const platformConflict = localConflict(
    platforms.data?.results ?? [],
    platformId,
    atSite,
    siteSeparation,
    vm?.platform?.id
  )
  const statuses = useQuery({
    queryKey: ["statuses", "virtualmachine"],
    queryFn: () =>
      apiAll<Status>("/api/statuses/?available_to=virtualmachine&picker=1"),
    staleTime: 5 * 60_000,
  })

  const mutation = useMutation({
    mutationFn: async () => {
      const localContextData = parseJsonObject(localData)
      if (localContextData === undefined) {
        setLocalDataError("Must be a valid JSON object.")
        throw new Error(LOCAL_DATA_INVALID)
      }
      setLocalDataError(null)
      const payload: VirtualMachineWritePayload = {
        name: name.trim(),
        cluster_id: clusterId ?? "",
        group_id: groupId,
        device_id: deviceId,
        site_id: siteId,
        role_id: roleId,
        platform_id: platformId,
        primary_ip_id: primaryIpId,
        status_id: statusId,
        vcpus: numOrNull(vcpus),
        memory_mb: numOrNull(memoryMb),
        disk_gb: numOrNull(diskGb),
        software_version: softwareVersion.trim(),
        intended,
        vmid: numOrNull(vmid),
        cpu_type: cpuType.trim(),
        sockets: numOrNull(sockets),
        image: image.trim(),
        storage: storage.trim(),
        // Sent only when changed: a represented device the caller may not
        // view reads back as null and must not be cleared by a save.
        ...(representsId !== (vm?.represents_device?.id ?? null)
          ? { represents_device_id: representsId }
          : {}),
        description: description.trim(),
        local_context_data: localContextData,
        tag_ids: tagIds,
        custom_fields: customFields,
        // Only while PRTG is on: the field is not shown otherwise.
        ...(prtgOn ? { prtg_sync: prtgSync, prtg_host: prtgHost.trim() } : {}),
      }
      const saved = address
        ? await api<VirtualMachine>(
            `/api/discovery/addresses/${address.id}/virtual-machine/`,
            { method: "POST", body: JSON.stringify(payload) }
          )
        : await saveObject<VirtualMachine>({
            objectType: "api.virtualmachine",
            endpoint: "/api/virtual-machines/",
            id: isEdit ? vm!.id : undefined,
            base: vm,
            payload,
          })
      await scanExempt.commit()
      // Application groups (#436): written once the VM saved.
      await groupsDraft.commit({ kind: "vm", id: saved.id })
      await profilesDraft.commit({ kind: "vm", id: saved.id })
      return saved
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["virtual-machines"] })
      qc.invalidateQueries({ queryKey: ["virtual-machines-picker"] })
      qc.invalidateQueries({ queryKey: ["virtual-machine", saved.id] })
      if (address) invalidateAddressHost(qc)
      toast.success(isEdit ? `Updated ${saved.name}` : `Created ${saved.name}`)
      if (showPrtgSaveToast(saved.prtg_plan))
        qc.invalidateQueries({ queryKey: ["prtg-plan"] })
      onSaved(saved)
    },
    onError: (err) => {
      if (err.message === LOCAL_DATA_INVALID) return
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
      <FormColumns>
        <FormColumn>
          <FormSection title="Virtual machine" card>
            <FormText
              label="Name"
              required
              autoFocus={!isEdit}
              value={name}
              onChange={setName}
              placeholder="web-01"
              error={fieldErrors.name}
            />

            <FormCombobox
              label="Cluster"
              required
              value={clusterId}
              onChange={(v) => {
                // The group belongs to the old cluster.
                if (v !== clusterId) setGroupId(null)
                setClusterId(v)
              }}
              options={(clusters.data?.results ?? []).map((c) => ({
                value: c.id,
                label: c.name,
              }))}
              placeholder="Select a cluster…"
              searchPlaceholder="Search clusters…"
              emptyText="No clusters."
              error={fieldErrors.cluster_id}
              quickAdd={
                <QuickAddDialog
                  title="New cluster"
                  endpoint="/api/clusters/"
                  fields={[
                    { name: "name", label: "Name", required: true },
                    {
                      name: "type_id",
                      label: "Type",
                      type: "combobox",
                      endpoint: "/api/cluster-types/?picker=1",
                      queryKey: "cluster-types-picker",
                      required: true,
                      quickAdd: {
                        title: "New cluster type",
                        endpoint: "/api/cluster-types/",
                        fields: [
                          { name: "name", label: "Name", required: true },
                          {
                            name: "description",
                            label: "Description",
                            type: "textarea",
                          },
                        ],
                      },
                    },
                  ]}
                  onCreated={(c) => {
                    qc.invalidateQueries({ queryKey: ["clusters-picker"] })
                    setGroupId(null)
                    setClusterId(c.id)
                  }}
                />
              }
            />

            <FormCombobox
              label="Group"
              hint="optional"
              value={groupId}
              onChange={setGroupId}
              disabled={!clusterId}
              options={(groups.data?.results ?? []).map((g) => ({
                value: g.id,
                label: g.name,
              }))}
              noneLabel="No group"
              placeholder="Select a VM group…"
              searchPlaceholder="Search groups…"
              emptyText="No groups on this cluster."
              error={fieldErrors.group_id}
            />

            <FormStatusSelect
              value={statusId}
              onChange={setStatusId}
              options={statuses.data?.results ?? []}
              placeholder="Select a status…"
              error={fieldErrors.status_id}
            />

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
          </FormSection>

          <FormSection title="Notes" card>
            <FormTextarea
              label="Description"
              value={description}
              onChange={setDescription}
              error={fieldErrors.description}
            />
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
        </FormColumn>

        <FormColumn>
          <FormSection title="Placement" card>
            <DevicePicker
              label="Host device"
              hint="optional"
              value={deviceId}
              onChange={setDeviceId}
              noneLabel="No host device"
              placeholder="Select a host device…"
              error={fieldErrors.device_id}
            />

            <FormCombobox
              label="Site"
              hint="optional"
              value={siteId}
              onChange={setSiteId}
              options={sites.options.map((s) => ({
                value: s.id,
                label: s.name,
              }))}
              noneLabel="No site"
              placeholder="Select a site…"
              searchPlaceholder="Search sites…"
              emptyText="No sites."
              error={fieldErrors.site_id}
            />

            <IpPicker
              label="Primary IP"
              hint="optional"
              value={primaryIpId}
              onChange={setPrimaryIpId}
              noneLabel="No primary IP"
              placeholder="Select an IP…"
              error={fieldErrors.primary_ip_id}
            />
          </FormSection>

          <FormSection title="Resources" card>
            <div className="grid gap-3 @md:grid-cols-3">
              <FormText
                label="vCPUs"
                type="number"
                inputMode="numeric"
                min={0}
                value={vcpus}
                onChange={setVcpus}
                placeholder="-"
                error={fieldErrors.vcpus}
              />
              <UnitInput
                label="Memory"
                base="MB"
                units={MEMORY_UNITS}
                value={memoryMb}
                onChange={setMemoryMb}
                error={fieldErrors.memory_mb}
              />
              <UnitInput
                label="Disk"
                base="GB"
                units={DISK_UNITS}
                value={diskGb}
                onChange={setDiskGb}
                error={fieldErrors.disk_gb}
              />
            </div>
          </FormSection>
          <FormSection title="Build" card>
            <FormCheckbox
              label="Intended"
              checked={intended}
              onChange={setIntended}
              info="Danbyte holds the intent. Sync reports differences as drift and never overwrites, deletes or prunes this VM."
            />
            <DevicePicker
              label="Is router"
              hint="optional"
              value={representsId}
              onChange={setRepresentsId}
              noneLabel="No device"
              placeholder="Select the device this VM is…"
              error={fieldErrors.represents_device_id}
            />
            <div className="grid gap-3 @md:grid-cols-3">
              <FormText
                label="VMID"
                type="number"
                inputMode="numeric"
                min={0}
                value={vmid}
                onChange={setVmid}
                placeholder="-"
                mono
                error={fieldErrors.vmid}
              />
              <FormText
                label="CPU type"
                value={cpuType}
                onChange={setCpuType}
                placeholder="host"
                mono
                error={fieldErrors.cpu_type}
              />
              <FormText
                label="Sockets"
                type="number"
                inputMode="numeric"
                min={0}
                value={sockets}
                onChange={setSockets}
                placeholder="-"
                error={fieldErrors.sockets}
              />
            </div>
            <div className="grid gap-3 @md:grid-cols-2">
              <FormText
                label="Image"
                value={image}
                onChange={setImage}
                placeholder="local:import/debian-13.qcow2"
                mono
                error={fieldErrors.image}
              />
              <FormText
                label="Storage"
                value={storage}
                onChange={setStorage}
                placeholder="local-lvm"
                mono
                error={fieldErrors.storage}
              />
            </div>
          </FormSection>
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

      <FormTags
        label="Tags"
        value={tagIds}
        onChange={setTagIds}
        current={vm?.tags}
        error={fieldErrors.tag_ids}
      />

      <CustomFieldInputs
        model="virtualmachine"
        value={customFields}
        onChange={setCustomFields}
      />

      <FormFooter
        writes={
          address
            ? "POST /api/discovery/addresses/{}/virtual-machine/"
            : undefined
        }
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create virtual machine"}
      />
    </form>
  )
}
