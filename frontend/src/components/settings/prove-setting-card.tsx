import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { FormSelect, FormText } from "@/components/forms"
import { SettingsCard } from "@/components/settings/settings-card"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"

type Ask = "always" | "secrets" | "off"

interface ProveSetting {
  ask: Ask
  minutes: number
  may_change: boolean
  /** How the reader would prove it; "" for somebody who can't. */
  method: string
}

const URL = "/api/deployment/prove/"
const KEY = ["prove-setting"]

// The strictest first.
const CHOICES: { value: Ask; label: string; hint: string }[] = [
  {
    value: "always",
    label: "Always",
    hint: "Before a stored password or key is shown or sent somewhere new, and every 12 hours for using a login of your own.",
  },
  {
    value: "secrets",
    label: "Only for secrets",
    hint: "Before a stored password or key is shown or sent somewhere new. Using a login of your own on a machine you know doesn't ask.",
  },
  {
    value: "off",
    label: "Off",
    hint: "Never, except for changing an authenticator or this setting. Permissions, accepted host keys and the change log stay as they are.",
  },
]
const rank = (ask: Ask) => CHOICES.findIndex((c) => c.value === ask)

/** How often people prove it's them (auth_api/prove_setting.py). */
export function ProveSettingCard() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: KEY, queryFn: () => api<ProveSetting>(URL) })
  const d = q.data
  const [ask, setAsk] = useState<Ask>("always")
  const [minutes, setMinutes] = useState("5")
  const [sure, setSure] = useState(false)
  useEffect(() => {
    if (!d) return
    setAsk(d.ask)
    setMinutes(String(d.minutes))
  }, [d])
  const save = useMutation({
    mutationFn: () =>
      api<ProveSetting>(URL, {
        method: "PUT",
        body: JSON.stringify({ ask, minutes: Number(minutes) }),
      }),
    onSuccess: (now) => {
      qc.setQueryData(KEY, now)
      toast.success("Saved")
    },
    onError: (err) => apiErrorToast(err),
  })
  if (!d) return null
  const n = Number(minutes)
  const valid = Number.isInteger(n) && n >= 1 && n <= 60
  const less = rank(ask) > rank(d.ask)
  return (
    <SettingsCard
      title="Prove it's you"
      description="A signed-in person types their password or a code again before a stored secret is shown or sent."
      onSave={
        d.may_change ? () => (less ? setSure(true) : save.mutate()) : undefined
      }
      dirty={valid && (ask !== d.ask || n !== d.minutes)}
      saving={save.isPending}
      saveLabel="Save"
      footer={
        d.may_change ? undefined : (
          <span className="text-xs text-muted-foreground">
            Only a superuser can change this.
          </span>
        )
      }
    >
      <FormSelect
        label="Ask"
        value={ask}
        onChange={(v) => setAsk(v as Ask)}
        options={CHOICES.map(({ value, label }) => ({ value, label }))}
        disabled={!d.may_change}
      />
      <p className="text-xs text-muted-foreground">{CHOICES[rank(ask)].hint}</p>
      {ask !== "off" && (
        <FormText
          label="How long a proof counts, in minutes"
          type="number"
          min={1}
          max={60}
          value={minutes}
          onChange={setMinutes}
          disabled={!d.may_change}
          error={valid ? undefined : "1 to 60."}
        />
      )}
      <AlertDialog open={sure} onOpenChange={setSure}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {ask === "off" ? "Stop asking?" : "Ask only for secrets?"}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {ask === "off"
                ? "Somebody with a signed-in browser can then see and use stored passwords without a password."
                : "Somebody with a signed-in browser can then use a person's own logins, on machines they have used them on, without a password."}{" "}
              The other superusers are told.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => save.mutate()}
            >
              {ask === "off" ? "Turn off" : "Ask less"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </SettingsCard>
  )
}
