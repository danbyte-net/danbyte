import { api } from "@/lib/api"
import { RevealSecret } from "@/components/reveal-secret"

const OBJECT_TYPE: Record<string, string> = {
  "/api/wireless-lans": "api.wirelesslan",
  "/api/ipsec-profiles": "api.ipsecprofile",
  "/api/fhrp-groups": "api.fhrpgroup",
  "/api/routing/keychains": "routing.routingkeychain",
  "/api/routing/rpki-caches": "routing.rpkicache",
}

/** Fetch a pre-shared key on demand - an SSID's (#68), an IPsec
 * profile's (#168) or an FHRP group's authentication key (#383);
 * `endpoint` is the object's collection, `label` what the key is called.
 *
 * The key is never part of the page payload: it lives in the deployment's
 * secret store and each reveal is its own audited request, so the change log
 * records who looked and when. */
export function RevealPskButton({
  id,
  endpoint = "/api/wireless-lans",
  label = "Pre-shared key",
  field = "psk",
}: {
  id: string
  endpoint?: string
  label?: string
  /** Which key: the action is `reveal-<field>/` and answers `{<field>}`. */
  field?: "psk" | "ppk"
}) {
  return (
    <RevealSecret
      title={label}
      label={`Show the ${label.toLowerCase()}`}
      objectType={OBJECT_TYPE[endpoint]}
      load={async () => {
        const r = await api<Partial<Record<"psk" | "ppk", string>>>(
          `${endpoint}/${id}/reveal-${field}/`,
          { method: "POST" }
        )
        return r[field] ? [{ label, value: r[field] }] : []
      }}
    />
  )
}
