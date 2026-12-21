import { useEffect, useMemo, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useSiteOptions } from "@/lib/use-site-options"
import { useDefaultSite } from "@/lib/use-working-site"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"

import {
  type Location,
  type Prefix,
  type PrefixWritePayload,
  type Status,
  type VRFOption,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { carveSizes, withLength } from "@/lib/prefix-free"
import { CustomFieldInputs } from "@/components/custom-field-inputs"
import { VlanPicker } from "@/components/vlan-picker"
import { PrefixRoleSelect } from "@/components/prefix-role-select"
import {
  FormCheckbox,
  FormColumn,
  FormColumns,
  FormCombobox,
  FormFooter,
  FormSelect,
  FormSection,
  FormStatusSelect,
  FormTags,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { usePlanTarget, useSaveObject } from "@/lib/save-object"
import {
  ScanExemptField,
  useScanExemptDraft,
} from "@/components/discovery/scan-exempt-field"

// Pure form body - no dialog chrome. Rendered by /prefixes/new and
// /prefixes/$id/edit routes. Replaces PrefixFormDialog.

export interface PrefixFormInitial {
  cidr?: string
  vrfId?: string | null
  siteId?: string | null
  locationId?: string | null
  vlanId?: string | null
  /** A free block (from a free row's Create): the form offers its sizes,
   * each at the block's start. */
  freeBlock?: string
}

export interface PrefixFormProps {
  prefix?: Prefix
  initial?: PrefixFormInitial
  /** Clone seed (create only): carried fields from
   * GET /api/prefixes/<id>/clone/. The CIDR is absent by design (starts blank);
   * classification/VRF/VLAN/site are pre-filled. Distinct from `prefix` so this
   * still POSTs. */
  clone?: Partial<Prefix>
  onSaved: (saved: Prefix) => void
  onCancel: () => void
}

export function PrefixForm({
  prefix,
  initial,
  clone,
  onSaved,
  onCancel,
}: PrefixFormProps) {
  const isEdit = !!prefix
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const saveObject = useSaveObject()
  // Discovery's "Do not scan" (#451): written once the prefix saved; not
  // offered while planning (the exempt call is not staged).
  const planning = !!usePlanTarget()
  const scanExempt = useScanExemptDraft("prefix", planning ? null : prefix)
  // Cloneable fields read from the edit object or the clone seed; the CIDR reads
  // from `prefix`/`initial` only, so a clone starts it blank.
  const seed = prefix ?? clone

  const [cidr, setCidr] = useState(prefix?.cidr ?? initial?.cidr ?? "")
  const freeBlock = isEdit ? undefined : initial?.freeBlock
  const freeSizes = useMemo(
    () => (freeBlock ? carveSizes(freeBlock) : []),
    [freeBlock]
  )
  const [statusId, setStatusId] = useState<string | null>(
    seed?.status?.id ?? null
  )
  const [roleId, setRoleId] = useState<string | null>(seed?.role?.id ?? null)
  const [vrfId, setVrfId] = useState<string | null>(
    seed?.vrf?.id ?? initial?.vrfId ?? null
  )
  const [siteId, setSiteId] = useState<string | null>(
    seed?.site?.id ?? initial?.siteId ?? null
  )
  const [locationId, setLocationId] = useState<string | null>(
    seed?.location?.id ?? initial?.locationId ?? null
  )
  const [autoAssignSite, setAutoAssignSite] = useState<boolean>(
    seed?.auto_assign_site ?? false
  )
  const [allocateFromRanges, setAllocateFromRanges] = useState<boolean>(
    seed?.allocate_from_ranges ?? false
  )
  const [autoGateway, setAutoGateway] = useState<boolean>(
    seed?.auto_gateway ?? true
  )
  const [vlanId, setVlanId] = useState<string | null>(
    seed?.vlan?.id ?? initial?.vlanId ?? null
  )
  const [gateway, setGateway] = useState(prefix?.gateway ?? "")
  const [description, setDescription] = useState(seed?.description ?? "")
  const [tagIds, setTagIds] = useState<number[]>(
    seed?.tags?.map((t) => t.id) ?? []
  )
  const [customFields, setCustomFields] = useState<Record<string, unknown>>(
    seed?.custom_fields ?? {}
  )

  // Re-seed when the prefix prop changes (edit page refetch).
  useEffect(() => {
    if (!prefix) return
    setCidr(prefix.cidr)
    setStatusId(prefix.status?.id ?? null)
    setRoleId(prefix.role?.id ?? null)
    setVrfId(prefix.vrf?.id ?? null)
    setSiteId(prefix.site?.id ?? null)
    setLocationId(prefix.location?.id ?? null)
    setAutoAssignSite(prefix.auto_assign_site)
    setAllocateFromRanges(prefix.allocate_from_ranges)
    setAutoGateway(prefix.auto_gateway)
    setVlanId(prefix.vlan?.id ?? null)
    setGateway(prefix.gateway ?? "")
    setDescription(prefix.description)
    setTagIds(prefix.tags.map((t) => t.id))
    setCustomFields(prefix.custom_fields ?? {})
    reset()
  }, [prefix, reset])

  const statuses = useQuery({
    queryKey: ["statuses", "prefix"],
    queryFn: () =>
      apiAll<Status>("/api/statuses/?available_to=prefix&picker=1"),
    staleTime: 5 * 60_000,
  })
  const vrfs = useQuery({
    queryKey: ["vrfs-picker"],
    queryFn: () => apiAll<VRFOption>("/api/vrfs/"),
    staleTime: 10 * 60_000,
  })
  const sites = useSiteOptions()
  useDefaultSite(
    siteId,
    setSiteId,
    sites.options,
    isEdit || !!clone || !!initial?.locationId
  )
  // Enhanced site separation: a single-site user's creates land in their own
  // site - prefill and lock the picker (useSiteOptions already filtered it).
  const siteLocked = !!sites.lockedId
  useEffect(() => {
    if (!isEdit && sites.lockedId && !siteId) setSiteId(sites.lockedId)
  }, [isEdit, sites.lockedId, siteId])
  // Locations belong to a site - only offer ones in the selected site.
  const locations = useQuery({
    queryKey: ["locations-picker", siteId],
    queryFn: () => apiAll<Location>(`/api/locations/?site=${siteId ?? ""}`),
    enabled: !!siteId,
    staleTime: 5 * 60_000,
  })

  // "Save and add another": keep the form open with the shared context
  // (site, role, table…) and clear only what names this one.
  const againRef = useRef(false)
  const mutation = useMutation({
    mutationFn: async () => {
      const payload: PrefixWritePayload = {
        cidr: cidr.trim(),
        status_id: statusId,
        role_id: roleId,
        vrf_id: vrfId,
        site_id: siteId,
        location_id: locationId,
        vlan_id: vlanId,
        gateway: gateway.trim() || null,
        description: description.trim(),
        auto_assign_site: autoAssignSite,
        allocate_from_ranges: allocateFromRanges,
        auto_gateway: autoGateway,
        tag_ids: tagIds,
        custom_fields: customFields,
      }
      const saved = await saveObject<Prefix>({
        objectType: "api.prefix",
        endpoint: "/api/prefixes/",
        id: isEdit ? prefix!.id : undefined,
        payload,
      })
      await scanExempt.commit()
      return saved
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["prefixes"] })
      qc.invalidateQueries({ queryKey: ["prefix", saved.id] })
      qc.invalidateQueries({ queryKey: ["prefix-space-map"] })
      qc.invalidateQueries({ queryKey: ["site-plan"] })
      qc.invalidateQueries({ queryKey: ["prefix-next-free"] })
      toast.success(isEdit ? `Updated ${saved.cidr}` : `Created ${saved.cidr}`)
      if (againRef.current) {
        againRef.current = false
        setCidr("")
        return
      }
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
      <FormColumns>
        <FormColumn>
          <FormSection title="Prefix" card>
            {freeSizes.length > 1 ? (
              <div className="grid gap-3 @md:grid-cols-[1fr_8rem]">
                <FormText
                  label="Prefix (CIDR)"
                  required
                  autoFocus={!isEdit}
                  value={cidr}
                  onChange={setCidr}
                  mono
                  placeholder="10.0.10.0/24"
                  error={fieldErrors.cidr}
                />
                <FormSelect
                  label="Size"
                  value={
                    freeSizes.some((n) => withLength(freeBlock!, n) === cidr)
                      ? cidr.slice(cidr.indexOf("/") + 1)
                      : null
                  }
                  placeholder="Size"
                  onChange={(v) =>
                    v && setCidr(withLength(freeBlock!, Number(v)))
                  }
                  options={freeSizes.map((n) => ({
                    value: String(n),
                    label: `/${n}`,
                  }))}
                />
              </div>
            ) : (
              <FormText
                label="Prefix (CIDR)"
                required
                autoFocus={!isEdit}
                value={cidr}
                onChange={setCidr}
                mono
                placeholder="10.0.10.0/24"
                error={fieldErrors.cidr}
              />
            )}

            <div className="grid gap-3 @md:grid-cols-2">
              <FormStatusSelect
                value={statusId}
                onChange={setStatusId}
                options={statuses.data?.results ?? []}
                error={fieldErrors.status_id}
              />
              <PrefixRoleSelect
                siteId={siteId}
                value={roleId}
                current={seed?.role}
                onChange={setRoleId}
                error={fieldErrors.role_id}
              />
            </div>

            <div className="grid gap-3 @md:grid-cols-2">
              <FormCombobox
                label="VRF"
                value={vrfId}
                onChange={setVrfId}
                options={(vrfs.data?.results ?? []).map((v) => ({
                  value: v.id,
                  label: v.rd ? `${v.name} · ${v.rd}` : v.name,
                  color: v.color,
                }))}
                noneLabel="Global"
                placeholder="Global"
                searchPlaceholder="Search VRFs…"
                emptyText="No VRFs."
                error={fieldErrors.vrf_id}
              />
              <VlanPicker
                value={vlanId}
                onChange={setVlanId}
                noneLabel="No VLAN"
                placeholder="No VLAN"
                error={fieldErrors.vlan_id}
              />
            </div>

            <div className="grid gap-3 @md:grid-cols-2">
              <FormText
                label="Gateway"
                hint="optional"
                value={gateway}
                onChange={setGateway}
                mono
                placeholder="10.0.10.1"
                error={fieldErrors.gateway}
              />
            </div>
          </FormSection>
        </FormColumn>

        <FormColumn>
          <FormSection title="Placement" card>
            <FormCombobox
              label="Site"
              hint={siteLocked ? "locked to your site" : "optional"}
              value={siteId}
              onChange={(v) => {
                setSiteId(v)
                setLocationId(null) // locations are site-specific
              }}
              noneLabel="No site"
              placeholder="No site"
              disabled={siteLocked}
              options={sites.options.map((s) => ({
                value: s.id,
                label: s.name,
              }))}
              error={fieldErrors.site_id}
              searchPlaceholder="Search sites…"
              emptyText="No sites."
            />

            <FormCombobox
              label="Location"
              hint={
                siteId
                  ? "Optional - a range within the site"
                  : "Pick a site first"
              }
              value={locationId}
              onChange={setLocationId}
              noneLabel="No location"
              placeholder="No location"
              disabled={!siteId}
              options={(locations.data?.results ?? []).map((l) => ({
                value: l.id,
                label: l.name,
              }))}
              error={fieldErrors.location_id}
              searchPlaceholder="Search locations…"
              emptyText="No locations."
            />

            <FormCheckbox
              label="Assign IPs in this range to the site"
              hint="New IPs created here inherit the prefix's site, so site-scoped users and filters pick them up."
              checked={autoAssignSite}
              onChange={setAutoAssignSite}
            />
            <FormCheckbox
              label="Allocate only from ranges"
              hint="Next available, free rows, pools and utilisation come from the IP ranges inside this prefix; an address outside them is refused. For a provider's slice of a subnet that isn't yours."
              checked={allocateFromRanges}
              onChange={setAllocateFromRanges}
            />
            <FormCheckbox
              label="Automatic gateway"
              hint="The site's gateway policy adds a gateway when the prefix is created. Off for loopback blocks and point-to-point links."
              checked={autoGateway}
              onChange={setAutoGateway}
            />
          </FormSection>

          <FormSection title="Notes" card>
            <FormTextarea
              label="Description"
              rows={3}
              value={description}
              onChange={setDescription}
              placeholder="e.g. Prod East - application servers"
              error={fieldErrors.description}
            />
          </FormSection>
          {scanExempt.show && (
            <FormSection title="Discovery" card>
              <ScanExemptField draft={scanExempt} />
            </FormSection>
          )}
        </FormColumn>
      </FormColumns>

      <FormTags
        label="Tags"
        value={tagIds}
        onChange={setTagIds}
        error={fieldErrors.tag_ids}
      />

      <CustomFieldInputs
        model="prefix"
        value={customFields}
        onChange={setCustomFields}
      />

      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create prefix"}
        secondary={
          isEdit ? undefined : (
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
