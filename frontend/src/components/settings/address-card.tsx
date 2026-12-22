import { useEffect, useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Field } from "@/components/forms"
import { SettingsCard } from "@/components/settings/settings-card"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"

/** The address to offer: the server's word on which host may be offered, with
 * the scheme and port of the address bar. A proxy that drops the port from the
 * Host header would otherwise have it offer an address that leads nowhere. */
export function offered(proposed: string, here: Location | URL): string {
  if (!proposed) return ""
  try {
    return new URL(proposed).hostname === here.hostname ? here.origin : proposed
  } catch {
    return ""
  }
}

/** Danbyte's own address (`public_base_url`): what links in mails and
 * messages start with. Nothing sets it by itself. The one the browser uses is
 * offered, and an administrator confirms it. */
export function AddressCard() {
  const { data, save, savingKey, fieldErrors } = useDeploymentSettings()
  const [value, setValue] = useState("")

  useEffect(() => {
    if (data) setValue(data.public_base_url)
  }, [data])

  if (!data) return null
  const missing = !data.links_to
  const offer = missing ? offered(data.address_proposed, window.location) : ""
  const put = (address: string) =>
    save.mutate({ key: "address", patch: { public_base_url: address } })
  const saving = savingKey === "address"

  return (
    <SettingsCard
      title="Danbyte's address"
      badge={missing && <Badge variant="warning">Links are missing</Badge>}
      description={
        missing
          ? "Mails, chat messages and webhooks have no links until this is set."
          : "Links in mails, chat messages and webhooks start with it."
      }
      onSave={() => put(value.trim())}
      dirty={value.trim() !== data.public_base_url}
      saving={saving}
      saveLabel="Save address"
    >
      <Field label="Address" error={fieldErrors.public_base_url}>
        <Input
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder="https://danbyte.acme.com"
          spellCheck={false}
          className="font-mono text-[13px]"
        />
      </Field>
      {offer && (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            size="sm"
            variant="secondary"
            disabled={saving}
            onClick={() => put(offer)}
          >
            {saving ? "Saving…" : `Use ${offer}`}
          </Button>
          <span className="text-xs text-muted-foreground">
            The address you use now. Everybody who gets mail must reach it.
          </span>
        </div>
      )}
    </SettingsCard>
  )
}

/** For the scopes that can't set it: that links are missing, and who can. */
export function LinksMissing({ linksTo }: { linksTo: string | undefined }) {
  if (linksTo !== "") return null
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
      <Badge variant="warning">Links are missing</Badge>
      Mails have no links until an administrator of the installation sets
      Danbyte's address.
    </div>
  )
}
