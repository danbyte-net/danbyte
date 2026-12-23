import { useState } from "react"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { ConfirmDialog } from "@/components/confirm-dialog"

type Source = "deployment" | "tenant" | "provider"

/**
 * Before saving where people sign in: another address, or a less safe
 * connection, locks the logins those people keep for themselves
 * (monitoring/personal_logins.py). `ask` says how many first, and saves right
 * away when it is nobody.
 */
export function useLocksLogins(source: Source, id?: string) {
  const [asked, setAsked] = useState<{ n: number; go: () => void } | null>(null)
  const [checking, setChecking] = useState(false)

  const ask = async (values: object, go: () => void) => {
    setChecking(true)
    try {
      const { people } = await api<{ people: number }>(
        "/api/personal-logins/locks/preview/",
        { method: "POST", body: JSON.stringify({ source, id, values }) }
      )
      if (people) setAsked({ n: people, go })
      else go()
    } catch (err) {
      apiErrorToast(err)
    } finally {
      setChecking(false)
    }
  }
  const who = asked?.n === 1 ? "1 user" : `${asked?.n ?? 0} users`
  const dialog = (
    <ConfirmDialog
      open={!!asked}
      onOpenChange={(o) => !o && setAsked(null)}
      title={`Save and lock the saved logins of ${who}?`}
      description="These users will sign in through another server or a less safe connection. They must enter their saved logins again."
      confirmLabel="Save and lock"
      onConfirm={() => {
        asked?.go()
        setAsked(null)
      }}
    />
  )
  return { ask, checking, dialog }
}
