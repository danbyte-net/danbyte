import { useEffect } from "react"
import { createFileRoute } from "@tanstack/react-router"

import { usePageTitle } from "@/lib/page-title"

export const Route = createFileRoute("/confirmed")({
  validateSearch: (s: Record<string, unknown>): { error?: string } =>
    typeof s.error === "string" ? { error: s.error } : {},
  component: ConfirmedPage,
})

/** Where the identity provider's window lands after "Sign in again"
 * (components/prove-dialog.tsx). The window that asked is waiting for the
 * server's answer, so this one only has to close. */
function ConfirmedPage() {
  const { error } = Route.useSearch()
  usePageTitle(error ? "Not confirmed" : "Confirmed")
  useEffect(() => {
    if (!error) window.close()
  }, [error])
  return (
    <main className="grid min-h-svh place-items-center p-6">
      <p className="max-w-sm text-center text-sm">
        {error
          ? `${error} You can close this window.`
          : "It's you. You can close this window."}
      </p>
    </main>
  )
}
