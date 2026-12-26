import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { KeptBy } from "@/components/kept-by"
import {
  type Status,
  type VLANOption,
  type WirelessAuthCipher,
  type WirelessAuthType,
  type WirelessLAN,
  type WirelessLANGroupOption,
  type WirelessLANWritePayload,
  type WirelessPmf,
} from "@/lib/api"
import { allSites } from "@/lib/use-working-site"
import { apiAll } from "@/lib/api-all"
import {
  CIPHER_LABEL,
  PMF_LABEL,
  SECURITY_MODE_GROUPS,
  ciphersFor,
  pmfFor,
  takesPassphrase,
} from "@/lib/wifi-security"
import {
  FormColumn,
  FormColumns,
  FormCombobox,
  FormFooter,
  FormSection,
  FormSelect,
  FormStatusSelect,
  FormTags,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { CustomFieldInputs } from "@/components/custom-field-inputs"
import { useSaveObject } from "@/lib/save-object"

export interface WirelessLANFormProps {
  wlan?: WirelessLAN
  onSaved: (v: WirelessLAN) => void
  onCancel: () => void
}

export function WirelessLANForm({
  wlan,
  onSaved,
  onCancel,
}: WirelessLANFormProps) {
  const isEdit = !!wlan
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const saveObject = useSaveObject()

  const [ssid, setSsid] = useState(wlan?.ssid ?? "")
  const [groupId, setGroupId] = useState<string | null>(wlan?.group?.id ?? null)
  const [statusId, setStatusId] = useState<string | null>(
    wlan?.status?.id ?? null
  )
  const [vlanId, setVlanId] = useState<string | null>(wlan?.vlan?.id ?? null)
  const [authType, setAuthType] = useState<WirelessAuthType>(
    wlan?.auth_type ?? ""
  )
  const [authCipher, setAuthCipher] = useState<WirelessAuthCipher>(
    wlan?.auth_cipher ?? ""
  )
  const [pmf, setPmf] = useState<WirelessPmf>(wlan?.pmf ?? "")
  // A new mode keeps only the cipher and PMF that still fit; where it allows
  // exactly one PMF setting (WPA3, OWE: required), that one is filled in.
  const changeMode = (mode: WirelessAuthType) => {
    setAuthType(mode)
    if (!ciphersFor(mode).includes(authCipher)) setAuthCipher("")
    const pmfs = pmfFor(mode)
    if (pmfs.length === 1) setPmf(pmfs[0])
    else if (!pmfs.includes(pmf)) setPmf("")
  }
  // Leaving a passphrase mode with a key stored removes the key on save.
  const dropsPassphrase = !!wlan?.psk_set && !takesPassphrase(authType)
  const [description, setDescription] = useState(wlan?.description ?? "")
  // Write-only: it is never sent back, so the box always starts empty and a
  // blank one means "leave the stored key alone" (#68).
  const [psk, setPsk] = useState("")
  const [comments, setComments] = useState(wlan?.comments ?? "")
  const [tagIds, setTagIds] = useState<number[]>(
    wlan?.tags.map((t) => t.id) ?? []
  )
  const [customFields, setCustomFields] = useState<Record<string, unknown>>(
    wlan?.custom_fields ?? {}
  )

  useEffect(() => {
    if (!wlan) return
    setSsid(wlan.ssid)
    setGroupId(wlan.group?.id ?? null)
    setStatusId(wlan.status?.id ?? null)
    setVlanId(wlan.vlan?.id ?? null)
    setAuthType(wlan.auth_type)
    setAuthCipher(wlan.auth_cipher)
    setPmf(wlan.pmf)
    setDescription(wlan.description)
    setComments(wlan.comments)
    setTagIds(wlan.tags.map((t) => t.id))
    setCustomFields(wlan.custom_fields ?? {})
    reset()
  }, [wlan, reset])

  const groups = useQuery({
    queryKey: ["wireless-lan-groups-picker"],
    queryFn: () =>
      apiAll<WirelessLANGroupOption>("/api/wireless-lan-groups/?picker=1"),
    staleTime: 10 * 60_000,
  })
  const vlans = useQuery({
    queryKey: ["vlans-picker"],
    queryFn: () => apiAll<VLANOption>(allSites("/api/vlans/")),
    staleTime: 10 * 60_000,
  })
  const statuses = useQuery({
    queryKey: ["statuses", "wirelesslan"],
    queryFn: () =>
      apiAll<Status>("/api/statuses/?available_to=wirelesslan&picker=1"),
    staleTime: 5 * 60_000,
  })

  const mutation = useMutation({
    mutationFn: async () => {
      const payload: WirelessLANWritePayload = {
        ssid: ssid.trim(),
        group_id: groupId,
        status_id: statusId,
        vlan_id: vlanId,
        auth_type: authType,
        auth_cipher: authCipher,
        pmf,
        // Only send it when the operator typed one - an empty box must not
        // read as "clear the key". A mode without a passphrase clears it.
        ...(dropsPassphrase
          ? { psk: null }
          : psk && takesPassphrase(authType)
            ? { psk }
            : {}),
        description: description.trim(),
        comments: comments.trim(),
        tag_ids: tagIds,
        custom_fields: customFields,
      }
      return saveObject<WirelessLAN>({
        objectType: "api.wirelesslan",
        endpoint: "/api/wireless-lans/",
        id: isEdit ? wlan!.id : undefined,
        base: wlan,
        payload,
      })
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["wireless-lans"] })
      qc.invalidateQueries({ queryKey: ["wireless-lan", saved.id] })
      qc.invalidateQueries({ queryKey: ["wireless-lan-groups"] })
      toast.success(isEdit ? `Updated ${saved.ssid}` : `Created ${saved.ssid}`)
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
          <FormSection title="Wireless LAN" card>
            <div className="grid gap-3 @md:grid-cols-2">
              <FormText
                label="SSID"
                required
                autoFocus={!isEdit}
                value={ssid}
                onChange={setSsid}
                error={fieldErrors.ssid}
              />
              <FormStatusSelect
                value={statusId}
                onChange={setStatusId}
                options={statuses.data?.results ?? []}
                noneLabel="No status"
                placeholder="Select a status…"
                error={fieldErrors.status_id}
              />
            </div>

            <div className="grid gap-3 @md:grid-cols-2">
              <FormCombobox
                label="Group"
                hint="optional"
                value={groupId}
                onChange={setGroupId}
                options={(groups.data?.results ?? []).map((g) => ({
                  value: g.id,
                  label: g.name,
                }))}
                noneLabel="No group"
                placeholder="No group"
                searchPlaceholder="Search groups…"
                emptyText="No groups."
                error={fieldErrors.group_id}
              />
              <FormCombobox
                label="VLAN"
                hint="optional bridge"
                value={vlanId}
                onChange={setVlanId}
                options={(vlans.data?.results ?? []).map((v) => ({
                  value: v.id,
                  label: `${v.vlan_id} · ${v.name}`,
                }))}
                noneLabel="No VLAN"
                placeholder="No VLAN"
                searchPlaceholder="Search VLANs…"
                emptyText="No VLANs."
                error={fieldErrors.vlan_id}
              />
            </div>
          </FormSection>
        </FormColumn>

        <FormColumn>
          <FormSection title="Security" card>
            <FormSelect
              label="Security mode"
              value={authType || null}
              onChange={(v) => changeMode((v as WirelessAuthType | null) ?? "")}
              noneLabel="-"
              options={[]}
              groups={SECURITY_MODE_GROUPS}
              error={fieldErrors.auth_type}
            />
            <div className="grid gap-3 @md:grid-cols-2">
              <FormSelect
                label="Cipher"
                value={authCipher || null}
                onChange={(v) => setAuthCipher((v as WirelessAuthCipher) ?? "")}
                noneLabel="-"
                options={ciphersFor(authType).map((c) => ({
                  value: c,
                  label: CIPHER_LABEL[c as Exclude<WirelessAuthCipher, "">],
                }))}
                disabled={ciphersFor(authType).length === 0}
                error={fieldErrors.auth_cipher}
              />
              <FormSelect
                label="PMF"
                info="Protected Management Frames. WPA3 and Enhanced Open require them."
                value={pmf || null}
                onChange={(v) => setPmf((v as WirelessPmf | null) ?? "")}
                noneLabel="-"
                options={pmfFor(authType).map((p) => ({
                  value: p,
                  label: PMF_LABEL[p as Exclude<WirelessPmf, "">],
                }))}
                error={fieldErrors.pmf}
              />
            </div>
            {dropsPassphrase && (
              <p className="text-[12px] text-muted-foreground">
                This mode takes no passphrase; the stored one is removed on
                save.
              </p>
            )}
            {takesPassphrase(authType) && (
              <>
                <FormText
                  label="Pre-shared key"
                  type="password"
                  autoComplete="new-password"
                  value={psk}
                  onChange={setPsk}
                  placeholder={
                    wlan?.psk_set ? "Stored - type to replace" : "Not set"
                  }
                  hint={
                    wlan?.psk_set ? "blank keeps the stored key" : "optional"
                  }
                  error={fieldErrors.psk}
                />
                <KeptBy />
              </>
            )}
          </FormSection>

          <FormSection title="Notes" card>
            <FormText
              label="Description"
              value={description}
              onChange={setDescription}
              error={fieldErrors.description}
            />
            <FormTextarea
              label="Comments"
              value={comments}
              onChange={setComments}
              error={fieldErrors.comments}
            />
          </FormSection>
        </FormColumn>
      </FormColumns>

      <FormTags
        label="Tags"
        value={tagIds}
        onChange={setTagIds}
        error={fieldErrors.tag_ids}
      />

      <CustomFieldInputs
        model="wirelesslan"
        value={customFields}
        onChange={setCustomFields}
      />
      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create wireless LAN"}
      />
    </form>
  )
}
