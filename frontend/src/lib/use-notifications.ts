import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"

/** One in-app notification, as /api/notifications/ serves it. */
export interface AppNotification {
  id: string
  kind: string
  title: string
  body: string
  url: string
  actor_name: string
  read_at: string | null
  created_at: string
  /** Set when it belongs to another tenant than the one you work in. */
  tenant: { id: string; name: string; reachable: boolean } | null
}

export interface NotificationPayload {
  unread: number
  results: AppNotification[]
}

const KEY = ["app-notifications"]

/** How many are kept per person (`Notification.KEEP` on the server). */
export const KEPT = 200

/** The newest ones for the bell, or all that are kept for the Inbox. */
export function useNotifications(all = false) {
  return useQuery({
    queryKey: all ? [...KEY, "all"] : KEY,
    queryFn: () =>
      api<NotificationPayload>(
        all ? `/api/notifications/?limit=${KEPT}` : "/api/notifications/"
      ),
    refetchInterval: 60_000,
    staleTime: 30_000,
  })
}

/** Marks some or all as read: in the bell and the Inbox at once, then on the
 * server. */
export function useMarkRead() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: KEY,
    mutationFn: (body: { ids?: string[]; all?: boolean }) =>
      api<NotificationPayload>("/api/notifications/read/", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onMutate: async ({ ids, all }) => {
      // An answer from before the click would mark them unread again.
      await qc.cancelQueries({ queryKey: KEY })
      const now = new Date().toISOString()
      qc.setQueriesData<NotificationPayload>({ queryKey: KEY }, (was) => {
        if (!was) return was
        const hit = was.results.filter(
          (n) => !n.read_at && (all || ids?.includes(n.id))
        )
        return {
          unread: all ? 0 : Math.max(0, was.unread - hit.length),
          results: was.results.map((n) =>
            hit.includes(n) ? { ...n, read_at: now } : n
          ),
        }
      })
    },
    onError: (e) => apiErrorToast(e),
    // Of several quick clicks the last one asks what the server has.
    onSettled: () => {
      if (qc.isMutating({ mutationKey: KEY }) === 1)
        void qc.invalidateQueries({ queryKey: KEY })
    },
  })
}
