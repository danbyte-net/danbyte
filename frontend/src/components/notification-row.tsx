import { useRef, useState } from "react"
import { useNavigate } from "@tanstack/react-router"

import type { AppNotification } from "@/lib/use-notifications"
import { useMarkRead } from "@/lib/use-notifications"
import { pagePath, useSwitchTenant } from "@/lib/use-switch-tenant"
import { cn } from "@/lib/utils"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { TimeCell } from "@/components/cells/time-ago"

/** A notification in the bell's popup, and `wide` in the Inbox. */
export function NotificationRow({
  n,
  onOpen,
  wide = false,
}: {
  n: AppNotification
  onOpen: (n: AppNotification) => void
  wide?: boolean
}) {
  const from = (
    <span
      className={cn(
        "text-muted-foreground",
        wide
          ? "shrink-0 text-[12px] whitespace-nowrap"
          : "block truncate text-[10.5px]"
      )}
    >
      {wide && n.tenant?.name && `${n.tenant.name} · `}
      <TimeCell iso={n.created_at} />
      {!wide && n.tenant?.name && ` · ${n.tenant.name}`}
    </span>
  )
  return (
    <button
      type="button"
      onClick={() => onOpen(n)}
      className={cn(
        "flex w-full items-start gap-2 border-b border-border px-3 py-2 text-left outline-none last:border-b-0 hover:bg-muted/60 focus-visible:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
        wide && "gap-3 px-4 py-2.5"
      )}
    >
      <span
        className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${
          n.read_at ? "bg-transparent" : "bg-primary"
        }`}
      />
      <span className="min-w-0 flex-1">
        {!n.read_at && <span className="sr-only">Unread: </span>}
        <span
          className={cn(
            "block truncate",
            wide ? "text-[13px]" : "text-[12.5px]",
            !n.read_at && "font-medium"
          )}
        >
          {n.title}
        </span>
        {n.body && (
          <span
            className={cn(
              "block truncate text-muted-foreground",
              wide ? "text-[12px]" : "text-[11.5px]"
            )}
          >
            {n.body}
          </span>
        )}
        {!wide && from}
      </span>
      {wide && from}
    </button>
  )
}

/**
 * Opens the page of a notification and marks it read. One of another tenant
 * asks first: its page opens only in that tenant. Render `question` once, outside
 * a popup that closes. Cancelling puts the focus on the row again, or on `back`.
 */
export function useOpenNotification(
  back?: React.RefObject<HTMLElement | null>
) {
  const nav = useNavigate()
  const markRead = useMarkRead()
  const switchTenant = useSwitchTenant()
  const [elsewhere, setElsewhere] = useState<AppNotification | null>(null)

  const asked = useRef<Element | null>(null)
  const open = (n: AppNotification) => {
    if (n.url && n.tenant) {
      asked.current = document.activeElement
      setElsewhere(n)
      return
    }
    if (!n.read_at) markRead.mutate({ ids: [n.id] })
    if (n.url) nav({ href: pagePath(n.url) })
  }

  const there = elsewhere?.tenant
  const switchAndOpen = async () => {
    if (!elsewhere || !there) return
    // Read first: the page is left as soon as the tenant is switched.
    if (!elsewhere.read_at)
      await markRead.mutateAsync({ ids: [elsewhere.id] }).catch(() => null)
    switchTenant.mutate({ id: there.id, to: elsewhere.url })
  }

  const question = (
    <ConfirmDialog
      open={!!elsewhere}
      onOpenChange={(o) => {
        if (o) return
        setElsewhere(null)
        const to = back?.current ?? asked.current
        if (to instanceof HTMLElement) window.setTimeout(() => to.focus())
      }}
      title={
        there?.reachable ? `Switch to ${there.name}?` : "You can't open this"
      }
      description={
        there?.reachable
          ? `"${elsewhere?.title}" is in the tenant ${there.name}.`
          : "It is in a tenant you don't have access to."
      }
      confirmLabel="Switch and open"
      pendingLabel="Switching…"
      destructive={false}
      confirmDisabled={!there?.reachable}
      pending={markRead.isPending || switchTenant.isPending}
      onConfirm={switchAndOpen}
    />
  )
  return { open, question }
}
