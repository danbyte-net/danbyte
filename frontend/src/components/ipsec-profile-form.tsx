import { useEffect, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Plus, X } from "lucide-react"
import { toast } from "sonner"

import type {
  AdditionalKeyExchange,
  IkeVersion,
  IPSecAuth,
  IPSecEncryption,
  IPSecProfile,
  IPSecProfileWritePayload,
  KeyExchangeMethod,
  KeyPolicy,
} from "@/lib/api"
import {
  FormFooter,
  FormSection,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { Button } from "@/components/ui/button"
import { groupOptions, useKeyExchangeMethods } from "@/lib/key-exchange"
import { useSaveObject } from "@/lib/save-object"

const IKE_VERSIONS: { value: string; label: string }[] = [
  { value: "2", label: "IKEv2" },
  { value: "1", label: "IKEv1" },
]
const ENCRYPTIONS: { value: IPSecEncryption; label: string }[] = [
  { value: "aes-256-gcm", label: "AES-256-GCM" },
  { value: "aes-128-gcm", label: "AES-128-GCM" },
  { value: "aes-256-cbc", label: "AES-256-CBC" },
  { value: "aes-192-cbc", label: "AES-192-CBC" },
  { value: "aes-128-cbc", label: "AES-128-CBC" },
  { value: "3des-cbc", label: "3DES-CBC" },
]
const AUTHS: { value: IPSecAuth; label: string }[] = [
  { value: "hmac-sha256", label: "HMAC-SHA256" },
  { value: "hmac-sha384", label: "HMAC-SHA384" },
  { value: "hmac-sha512", label: "HMAC-SHA512" },
  { value: "hmac-sha1", label: "HMAC-SHA1" },
  { value: "hmac-md5", label: "HMAC-MD5" },
]

const POLICIES: { value: KeyPolicy; label: string }[] = [
  { value: "required", label: "Required" },
  { value: "optional", label: "Optional" },
]
const NO_METHODS: KeyExchangeMethod[] = []

export interface IPSecProfileFormProps {
  item?: IPSecProfile
  onSaved: (v: IPSecProfile) => void
  onCancel: () => void
}

export function IPSecProfileForm({
  item,
  onSaved,
  onCancel,
}: IPSecProfileFormProps) {
  const isEdit = !!item
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const saveObject = useSaveObject()
  const methodsQ = useKeyExchangeMethods()
  const methods = methodsQ.data ?? NO_METHODS

  const [name, setName] = useState(item?.name ?? "")
  const [ikeVersion, setIkeVersion] = useState<IkeVersion>(
    item?.ike_version ?? 2
  )
  const [encryption, setEncryption] = useState<IPSecEncryption>(
    item?.encryption ?? "aes-256-cbc"
  )
  const [authentication, setAuthentication] = useState<IPSecAuth>(
    item?.authentication ?? "hmac-sha256"
  )
  const [dhGroup, setDhGroup] = useState(
    item?.dh_group != null ? String(item.dh_group) : "14"
  )
  const [pfsGroup, setPfsGroup] = useState(
    item?.pfs_group != null ? String(item.pfs_group) : ""
  )
  const [saLifetime, setSaLifetime] = useState(
    item?.sa_lifetime != null ? String(item.sa_lifetime) : ""
  )
  const [description, setDescription] = useState(item?.description ?? "")
  // Write-only (#168): never pre-filled from the record, blank leaves the
  // stored key alone.
  const [psk, setPsk] = useState("")
  // Empty = same as IKE.
  const [ipsecEncryption, setIpsecEncryption] = useState<IPSecEncryption | "">(
    item?.ipsec_encryption ?? ""
  )
  const [ipsecAuth, setIpsecAuth] = useState<IPSecAuth | "">(
    item?.ipsec_authentication ?? ""
  )
  const [ipsecLifetime, setIpsecLifetime] = useState(
    item?.ipsec_lifetime != null ? String(item.ipsec_lifetime) : ""
  )
  const [exchanges, setExchanges] = useState<AdditionalKeyExchange[]>(
    item?.additional_key_exchanges ?? []
  )
  const [kemPolicy, setKemPolicy] = useState<KeyPolicy>(
    item?.kem_policy || "required"
  )
  const [ppkPolicy, setPpkPolicy] = useState<KeyPolicy | "">(
    item?.ppk_policy ?? ""
  )
  const [ppkId, setPpkId] = useState(item?.ppk_id ?? "")
  const [ppk, setPpk] = useState("")

  useEffect(() => {
    if (!item) return
    setName(item.name)
    setIkeVersion(item.ike_version)
    setEncryption(item.encryption)
    setAuthentication(item.authentication)
    setDhGroup(String(item.dh_group))
    setPfsGroup(item.pfs_group != null ? String(item.pfs_group) : "")
    setSaLifetime(item.sa_lifetime != null ? String(item.sa_lifetime) : "")
    setDescription(item.description)
    setIpsecEncryption(item.ipsec_encryption)
    setIpsecAuth(item.ipsec_authentication)
    setIpsecLifetime(
      item.ipsec_lifetime != null ? String(item.ipsec_lifetime) : ""
    )
    setExchanges(item.additional_key_exchanges)
    setKemPolicy(item.kem_policy || "required")
    setPpkPolicy(item.ppk_policy)
    setPpkId(item.ppk_id)
    reset()
  }, [item, reset])

  // Additional key exchanges and the PPK are IKEv2 only.
  const ikev2 = ikeVersion === 2
  const sentExchanges = ikev2 ? exchanges : []
  const sentPpkPolicy = ikev2 ? ppkPolicy : ""

  const mutation = useMutation({
    mutationFn: async () => {
      const payload: IPSecProfileWritePayload = {
        name: name.trim(),
        ike_version: ikeVersion,
        encryption,
        authentication,
        dh_group: dhGroup ? Number(dhGroup) : 14,
        pfs_group: pfsGroup ? Number(pfsGroup) : null,
        sa_lifetime: saLifetime ? Number(saLifetime) : null,
        ipsec_encryption: ipsecEncryption,
        ipsec_authentication: ipsecAuth,
        ipsec_lifetime: ipsecLifetime ? Number(ipsecLifetime) : null,
        additional_key_exchanges: sentExchanges,
        kem_policy: sentExchanges.length ? kemPolicy : "",
        ppk_policy: sentPpkPolicy,
        ppk_id: sentPpkPolicy ? ppkId.trim() : "",
        description: description.trim(),
        ...(psk ? { psk } : {}),
        ...(sentPpkPolicy && ppk ? { ppk } : {}),
      }
      return saveObject<IPSecProfile>({
        objectType: "api.ipsecprofile",
        endpoint: "/api/ipsec-profiles/",
        id: isEdit ? item.id : undefined,
        base: item,
        payload,
      })
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["ipsec-profiles"] })
      qc.invalidateQueries({ queryKey: ["ipsec-profiles-picker"] })
      // A tunnel's key exchange label comes from its profile.
      qc.invalidateQueries({ queryKey: ["tunnels"] })
      qc.invalidateQueries({ queryKey: ["tunnel"] })
      toast.success(isEdit ? `Updated ${saved.name}` : `Created ${saved.name}`)
      onSaved(saved)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  const additional = methods.filter((m) => m.additional)
  const nameOf = (key: AdditionalKeyExchange) =>
    additional.find((m) => m.additional === key)?.name ?? key.toUpperCase()

  const ipsecSummary =
    [
      ENCRYPTIONS.find((e) => e.value === ipsecEncryption)?.label,
      AUTHS.find((a) => a.value === ipsecAuth)?.label,
      ipsecLifetime && `${ipsecLifetime} s`,
    ]
      .filter(Boolean)
      .join(" · ") || "Same as IKE"
  const postQuantumSummary = !ikev2
    ? "Needs IKEv2"
    : [
        exchanges.length > 0 &&
          `${exchanges.map(nameOf).join(", ")} ${kemPolicy}`,
        ppkPolicy && `PPK ${ppkPolicy}`,
      ]
        .filter(Boolean)
        .join(" · ") || "Off"

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        mutation.mutate()
      }}
      className="@container grid gap-4"
    >
      <FormSection title="Profile" card>
        <FormText
          label="Name"
          required
          autoFocus={!isEdit}
          value={name}
          onChange={setName}
          error={fieldErrors.name}
        />
        <FormTextarea
          label="Description"
          value={description}
          onChange={setDescription}
          error={fieldErrors.description}
        />
      </FormSection>

      <FormSection title="Cryptography" card>
        <div className="grid gap-3 @md:grid-cols-3">
          <FormSelect
            label="IKE version"
            value={String(ikeVersion)}
            onChange={(v) => setIkeVersion((Number(v) as IkeVersion) || 2)}
            options={IKE_VERSIONS}
          />
          <FormSelect
            label="Encryption"
            value={encryption}
            onChange={(v) =>
              setEncryption((v as IPSecEncryption | null) ?? "aes-256-cbc")
            }
            options={ENCRYPTIONS}
          />
          <FormSelect
            label="Authentication"
            value={authentication}
            onChange={(v) =>
              setAuthentication((v as IPSecAuth | null) ?? "hmac-sha256")
            }
            options={AUTHS}
          />
        </div>
        <div className="grid gap-3 @md:grid-cols-3">
          <FormSelect
            label="DH group"
            value={dhGroup}
            onChange={(v) => setDhGroup(v ?? "14")}
            {...groupOptions(methods, dhGroup, ikeVersion)}
            error={
              fieldErrors.dh_group ??
              (methodsQ.isError
                ? "Couldn't load the groups. Reload the page to try again."
                : undefined)
            }
          />
          <FormSelect
            label="PFS group"
            value={pfsGroup || null}
            onChange={(v) => setPfsGroup(v ?? "")}
            noneLabel="Off"
            {...groupOptions(methods, pfsGroup, ikeVersion)}
            error={fieldErrors.pfs_group}
          />
          <FormText
            label="SA lifetime (s)"
            type="number"
            value={saLifetime}
            onChange={setSaLifetime}
            error={fieldErrors.sa_lifetime}
          />
        </div>
        <FormText
          label="Pre-shared key"
          type="password"
          autoComplete="new-password"
          value={psk}
          onChange={setPsk}
          placeholder={item?.psk_set ? "Stored - type to replace" : "Not set"}
          hint={item?.psk_set ? "blank keeps the stored key" : "optional"}
          info="The key is written to the deployment's secret store, never to this record. An administrator must enable a store under Settings → Security first."
          error={fieldErrors.psk}
        />
      </FormSection>

      <FormSection
        title="IPsec"
        card
        collapsible
        hasValues={!!(ipsecEncryption || ipsecAuth || ipsecLifetime)}
        summary={ipsecSummary}
      >
        <div className="grid gap-3 @md:grid-cols-3">
          <FormSelect
            label="Encryption"
            value={ipsecEncryption || null}
            onChange={(v) =>
              setIpsecEncryption((v as IPSecEncryption | null) ?? "")
            }
            noneLabel="Same as IKE"
            options={ENCRYPTIONS}
            error={fieldErrors.ipsec_encryption}
          />
          <FormSelect
            label="Authentication"
            value={ipsecAuth || null}
            onChange={(v) => setIpsecAuth((v as IPSecAuth | null) ?? "")}
            noneLabel="Same as IKE"
            options={AUTHS}
            error={fieldErrors.ipsec_authentication}
          />
          <FormText
            label="SA lifetime (s)"
            type="number"
            value={ipsecLifetime}
            onChange={setIpsecLifetime}
            placeholder="Same as IKE"
            error={fieldErrors.ipsec_lifetime}
          />
        </div>
      </FormSection>

      <FormSection
        title="Post-quantum"
        card
        collapsible
        hasValues={exchanges.length > 0 || !!ppkPolicy}
        summary={postQuantumSummary}
      >
        {!ikev2 ? (
          <p className="text-[12px] text-muted-foreground">
            Needs IKEv2.
            {(exchanges.length > 0 || ppkPolicy) &&
              " These settings are removed on save."}
          </p>
        ) : (
          <>
            <div className="grid items-start gap-3 @md:grid-cols-3">
              <FormSelect
                label="Additional key exchange"
                info="Runs after the DH group, so an attacker has to break both. The devices on both ends need support for it."
                value={exchanges[0] ?? null}
                onChange={(v) =>
                  setExchanges([
                    ...(v ? [v as AdditionalKeyExchange] : []),
                    ...exchanges.slice(1),
                  ])
                }
                noneLabel="Off"
                options={exchangeOptions(additional, exchanges, 0)}
                error={fieldErrors.additional_key_exchanges}
              />
              {exchanges.length > 0 && (
                <FormSelect
                  label="Use"
                  info="Required: no tunnel without it. Optional: the ends may connect without it."
                  value={kemPolicy}
                  onChange={(v) =>
                    setKemPolicy((v as KeyPolicy | null) ?? "required")
                  }
                  options={POLICIES}
                  error={fieldErrors.kem_policy}
                />
              )}
            </div>
            {exchanges.slice(1).map((key, i) => (
              <div key={key} className="grid items-end gap-3 @md:grid-cols-3">
                <FormSelect
                  label="Then"
                  value={key}
                  onChange={(v) =>
                    setExchanges(
                      exchanges.map((e, n) =>
                        n === i + 1 && v ? (v as AdditionalKeyExchange) : e
                      )
                    )
                  }
                  options={exchangeOptions(additional, exchanges, i + 1)}
                />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Remove ${nameOf(key)}`}
                  onClick={() =>
                    setExchanges(exchanges.filter((e) => e !== key))
                  }
                >
                  <X className="h-3.5 w-3.5" />
                </Button>
              </div>
            ))}
            {exchanges.length > 0 && exchanges.length < additional.length && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="w-fit"
                onClick={() => {
                  const [next] = exchangeOptions(additional, exchanges, -1)
                  setExchanges([
                    ...exchanges,
                    next.value as AdditionalKeyExchange,
                  ])
                }}
              >
                <Plus className="h-3.5 w-3.5" />
                Add another
              </Button>
            )}
            <div className="grid items-start gap-3 @md:grid-cols-3">
              <FormSelect
                label="PPK"
                info="Post-quantum pre-shared key: a second shared key mixed into the tunnel's keys. Use a random one of at least 256 bits. The ends still sign in with their own pre-shared key or certificate."
                value={ppkPolicy || null}
                onChange={(v) => setPpkPolicy((v as KeyPolicy | null) ?? "")}
                noneLabel="Off"
                options={POLICIES}
                error={fieldErrors.ppk_policy}
              />
              {ppkPolicy && (
                <>
                  <FormText
                    label="PPK ID"
                    value={ppkId}
                    onChange={setPpkId}
                    error={fieldErrors.ppk_id}
                  />
                  <FormText
                    label="Key"
                    type="password"
                    autoComplete="new-password"
                    value={ppk}
                    onChange={setPpk}
                    placeholder={
                      item?.ppk_set ? "Stored - type to replace" : "Not set"
                    }
                    error={fieldErrors.ppk}
                  />
                </>
              )}
            </div>
            {!ppkPolicy && item?.ppk_set && (
              <p className="text-[12px] text-muted-foreground">
                The stored key is removed on save.
              </p>
            )}
          </>
        )}
      </FormSection>

      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create profile"}
      />
    </form>
  )
}

/** The exchanges row `index` can pick: those no other row uses. */
function exchangeOptions(
  additional: KeyExchangeMethod[],
  picked: AdditionalKeyExchange[],
  index: number
) {
  return additional
    .filter((m) => {
      const at = picked.indexOf(m.additional as AdditionalKeyExchange)
      return at === -1 || at === index
    })
    .map((m) => ({ value: m.additional, label: m.name }))
}
