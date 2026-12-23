import { useMutation } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { Field, FormCheckbox, FormSelect } from "@/components/forms"
import { LevelCard, useMirrored } from "@/components/settings/levels"
import { Button } from "@/components/ui/button"

interface Digest extends Record<string, unknown> {
  digest_enabled: boolean
  digest_frequency: "daily" | "weekly"
  digest_weekday: number
  digest_recipients: string
  cert_digest_enabled: boolean
  cert_digest_recipients: string
}

const DAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
].map((label, i) => ({ value: String(i), label }))

const AREA =
  "min-h-16 w-full rounded-md border border-border bg-transparent px-3 py-2 text-sm"

/** The regular email with status and alerts, for all tenants or one. */
export function SummaryEmailCard() {
  const { me } = useMe()
  const mirrored = useMirrored<Digest>("override_digest", [
    "digest_enabled",
    "digest_frequency",
    "digest_weekday",
    "digest_recipients",
    "cert_digest_enabled",
    "cert_digest_recipients",
  ])
  const { defaults } = mirrored.tenant
  const stores = {
    ...mirrored,
    tenant: {
      ...mirrored.tenant,
      // The server does not say who gets the email for all tenants.
      defaults: defaults && {
        ...defaults,
        digest_recipients: "",
        cert_digest_recipients: "",
      },
    },
  }
  const test = useMutation({
    mutationFn: () =>
      api("/api/tenant-settings/digest/test/", { method: "POST", body: "{}" }),
    onSuccess: () => toast.success("Test sent"),
    onError: (e) => apiErrorToast(e),
  })
  return (
    <LevelCard<Digest>
      title="Summary email"
      description="A regular email with status, alerts and recent changes. Each tenant gets its own."
      group="digest"
      stores={stores}
    >
      {(f) => {
        const v = f.value
        return (
          <>
            <FormCheckbox
              label="Send a summary email"
              checked={v.digest_enabled}
              onChange={(on) => f.set("digest_enabled", on)}
              hint="Sent at 07:00, time of the server."
            />
            {(v.digest_enabled || v.cert_digest_enabled) && (
              <>
                <FormSelect
                  label="Frequency"
                  value={v.digest_frequency}
                  onChange={(x) =>
                    x &&
                    f.set("digest_frequency", x as Digest["digest_frequency"])
                  }
                  options={[
                    { value: "daily", label: "Daily" },
                    { value: "weekly", label: "Weekly" },
                  ]}
                />
                {v.digest_frequency === "weekly" && (
                  <FormSelect
                    label="Day of week"
                    value={String(v.digest_weekday)}
                    onChange={(x) => x && f.set("digest_weekday", Number(x))}
                    options={DAYS}
                  />
                )}
                {!f.locked && (
                  <Field
                    label="Recipients"
                    hint={
                      v.digest_recipients.trim()
                        ? "Separate with commas, or one per line."
                        : "No email is sent until you add an address."
                    }
                    error={f.errors.digest_recipients}
                  >
                    <textarea
                      className={AREA}
                      value={v.digest_recipients}
                      onChange={(e) =>
                        f.set("digest_recipients", e.target.value)
                      }
                      placeholder="ops@example.com, oncall@example.com"
                    />
                  </Field>
                )}
              </>
            )}
            {v.digest_enabled && (
              <div>
                <Button
                  writes="POST /api/tenant-settings/digest/test/"
                  variant="outline"
                  size="sm"
                  disabled={test.isPending || f.dirty}
                  onClick={() => test.mutate()}
                >
                  {test.isPending ? "Sending…" : "Send test"}
                </Button>
                <p className="mt-1 text-[11px] text-muted-foreground">
                  {f.dirty
                    ? "Save first."
                    : `Sends the summary of ${me.active_tenant?.name ?? "this tenant"} to ${me.email || "the recipients"}.`}
                </p>
              </div>
            )}
            <div className="mt-2 border-t border-border pt-4">
              <FormCheckbox
                label="Send a separate email about certificates"
                checked={v.cert_digest_enabled}
                onChange={(on) => f.set("cert_digest_enabled", on)}
                hint="Lists certificates that expire soon. Uses the same schedule. Expiry alerts are still sent."
              />
              {v.cert_digest_enabled && !f.locked && (
                <Field
                  label="Recipients for certificates"
                  hint="Empty uses the recipients above."
                  className="mt-3"
                >
                  <textarea
                    className={AREA}
                    value={v.cert_digest_recipients}
                    onChange={(e) =>
                      f.set("cert_digest_recipients", e.target.value)
                    }
                    placeholder="security@example.com"
                  />
                </Field>
              )}
            </div>
          </>
        )
      }}
    </LevelCard>
  )
}
