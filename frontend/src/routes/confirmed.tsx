import { useEffect, useRef, useState } from "react"
import { createFileRoute } from "@tanstack/react-router"

import { ApiError, api } from "@/lib/api"
import { usePageTitle } from "@/lib/page-title"

export const Route = createFileRoute("/confirmed")({
  validateSearch: (
    s: Record<string, unknown>
  ): { error?: string; ticket?: string } => ({
    ...(typeof s.error === "string" ? { error: s.error } : {}),
    ...(typeof s.ticket === "string" ? { ticket: s.ticket } : {}),
  }),
  component: ConfirmedPage,
})

/** Where the identity provider's window lands after "Sign in again"
 * (components/prove-dialog.tsx). A ticket is handed in here: it only counts in
 * the browser and session that asked for the sign-in. The window that asked is
 * waiting for the server's answer, so then this one only has to close. */
function ConfirmedPage() {
  const search = Route.useSearch()
  const [error, setError] = useState(search.error)
  const [busy, setBusy] = useState(!!search.ticket)
  const sent = useRef(false)
  usePageTitle(error ? "Not confirmed" : busy ? "One moment" : "Confirmed")
  useEffect(() => {
    if (!search.ticket || sent.current) return
    sent.current = true
    api("/api/auth/prove/", {
      method: "POST",
      body: JSON.stringify({ ticket: search.ticket }),
    })
      .catch((err: unknown) => {
        const said =
          err instanceof ApiError
            ? (err.body as { detail?: unknown } | null)?.detail
            : null
        setError(typeof said === "string" ? said : "That didn't work.")
      })
      .finally(() => setBusy(false))
  }, [search.ticket])
  useEffect(() => {
    if (!error && !busy) window.close()
  }, [error, busy])
  return (
    <main className="grid min-h-svh place-items-center p-6">
      <p className="max-w-sm text-center text-sm">
        {error
          ? `${error} You can close this window.`
          : busy
            ? "One moment…"
            : "It's you. You can close this window."}
      </p>
    </main>
  )
}
