import { api } from "@/lib/api"
import type { SharedCredential } from "@/lib/api"
import { SHARED_LOGINS_URL } from "@/components/logins/set-login"
import { RevealSecret, secretParts } from "@/components/reveal-secret"

/** The button that shows a shared login's password or key. */
export function RevealSharedLogin({ login }: { login: SharedCredential }) {
  return (
    <RevealSecret
      title={login.name}
      objectType="monitoring.sharedcredential"
      writes="POST /api/monitoring/shared-credentials/{}/reveal/"
      load={async () =>
        secretParts(
          (
            await api<{ secret: Record<string, unknown> }>(
              `${SHARED_LOGINS_URL}${login.id}/reveal/`,
              { method: "POST" }
            )
          ).secret
        )
      }
    />
  )
}
