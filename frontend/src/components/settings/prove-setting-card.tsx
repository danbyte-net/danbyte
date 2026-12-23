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
    hint: "Also every 12 hours for your own saved logins.",
  },
  {
    value: "secrets",
    label: "Only before showing or sending a password or key",
    hint: "Not for your own saved logins on a host you used before.",
  },
  {
    value: "off",
    label: "Never",
    hint: "Danbyte still asks before you change your authenticator app or this setting.",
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
      title="Confirm it's you"
      description="Danbyte asks before it shows a saved password or key, or sends it to a new host. Users confirm with their password, a code or by signing in again."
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
        label="When"
        value={ask}
        onChange={(v) => setAsk(v as Ask)}
        options={CHOICES.map(({ value, label }) => ({ value, label }))}
        disabled={!d.may_change}
      />
      <p className="text-xs text-muted-foreground">{CHOICES[rank(ask)].hint}</p>
      {ask !== "off" && (
        <FormText
          label="Ask again after (minutes)"
          type="number"
          min={1}
          max={60}
          value={minutes}
          onChange={setMinutes}
          disabled={!d.may_change}
          error={valid ? undefined : "Enter 1 to 60."}
        />
      )}
      <AlertDialog open={sure} onOpenChange={setSure}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {ask === "off"
                ? "Never ask users to confirm?"
                : "Ask only before showing or sending a password or key?"}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {ask === "off"
                ? "Anyone who uses a signed-in browser can then see and use saved passwords."
                : "Anyone who uses a signed-in browser can then use the saved logins of that user, on hosts where that user used them before."}{" "}
              The other superusers get a message.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => save.mutate()}
            >
              {ask === "off" ? "Never ask" : "Save"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </SettingsCard>
  )
}
