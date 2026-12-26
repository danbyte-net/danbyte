import { useEffect, useRef, useState } from "react"
import { createFileRoute } from "@tanstack/react-router"

import { ApiError, api } from "@/lib/api"
import { usePageTitle } from "@/lib/page-title"

// The words of auth_api/prove.py SAID. By code: text in a link is anybody's.
const PROBLEMS: Record<string, string> = {
  sign_in: "Sign in to Danbyte first.",
  not_sso: "This account doesn't sign in through an identity provider.",
  provider:
    "The identity provider can't be asked now. Tell an administrator if it stays so.",
  refused: "The identity provider didn't confirm it.",
  not_here: "This wasn't started in this browser, or took too long. Try again.",
  no_auth_time:
    "The identity provider doesn't say when you signed in, so this can't be confirmed. Ask an administrator to add the auth_time claim.",
  not_fresh: "The identity provider didn't ask you to sign in again.",
  somebody_else: "You signed in there as somebody else.",
}
const OTHER = "That didn't work."

export const Route = createFileRoute("/confirmed")({
  validateSearch: (
    s: Record<string, unknown>
  ): { problem?: string; ticket?: string } => ({
    ...(typeof s.problem === "string" ? { problem: s.problem } : {}),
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
  const [error, setError] = useState(
    search.problem === undefined ? "" : (PROBLEMS[search.problem] ?? OTHER)
  )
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
        const code =
          err instanceof ApiError
            ? (err.body as { code?: string } | null)?.code
            : undefined
        setError(PROBLEMS[code ?? ""] ?? OTHER)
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
