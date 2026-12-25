import { UserName } from "@/components/user-avatar"
import { type ReactNode, useMemo, useState } from "react"
import { createFileRoute, Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { type ColumnDef } from "@tanstack/react-table"
import { Plus, Trash2 } from "lucide-react"
import { toast } from "sonner"

import {
  api,
  type NotificationChannel,
  type NotificationChannelSummary,
  type NotificationMe,
  type NotificationMeRow,
  type NotificationSubscription,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { usePeople, usePeopleGroups } from "@/lib/people"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { DataTable } from "@/components/data-table"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { NotificationInbox } from "@/components/notification-inbox"
import { QueryError } from "@/components/query-error"
import { apiErrorToast } from "@/lib/api-toast"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { FormCheckbox, FormSelect, FormCombobox } from "@/components/forms"
import { usePageTitle } from "@/lib/page-title"

export const Route = createFileRoute("/notifications")({
  component: NotificationsPage,
  validateSearch: (
    s: Record<string, unknown>
  ): { tab?: string; show?: string } => ({
    ...(typeof s.tab === "string" && { tab: s.tab }),
    ...(typeof s.show === "string" && { show: s.show }),
  }),
})

// ─── helpers ────────────────────────────────────────────────────────────────

function sendsLabel(ch: NotificationChannelSummary): string {
  const bits = ["Alerts"]
  if (ch.send_status_changes)
    bits.push(`Status changes (${ch.status_change_mode})`)
  return bits.join(" · ")
}

function scopeLabel(ch: NotificationChannelSummary): string {
  const parts: string[] = []
  if (ch.scope_label) parts.push(ch.scope_label)
  if (ch.on_statuses?.length) parts.push(ch.on_statuses.join("/"))
  return parts.join(" · ") || "all"
}

function ScopeLink({
  ch,
  children,
  className,
}: {
  ch: NotificationChannelSummary
  children: ReactNode
  className?: string
}) {
  if (ch.scope_kind === "prefix" && ch.scope_id)
    return (
      <Link
        to="/prefixes/$id"
        params={{ id: ch.scope_id }}
        className={className ?? "link"}
      >
        {children}
      </Link>
    )
  if (ch.scope_kind === "ip" && ch.scope_id)
    return (
      <Link
        to="/ips/$id"
        params={{ id: ch.scope_id }}
        className={className ?? "link"}
      >
        {children}
      </Link>
    )
  if (ch.scope_kind === "device" && ch.scope_id)
    return (
      <Link
        to="/devices/$id"
        params={{ id: ch.scope_id }}
        className={className ?? "link"}
      >
        {children}
      </Link>
    )
  return <>{children}</>
}

function SourceBadge({ source }: { source: string }) {
  if (source === "self") return <Badge variant="info">Self</Badge>
  if (source === "assigned") return <Badge variant="secondary">Assigned</Badge>
  if (source === "direct") return <Badge variant="outline">Direct</Badge>
  if (source.startsWith("group:"))
    return <Badge variant="secondary">via {source.slice(6)}</Badge>
  return <Badge variant="outline">{source}</Badge>
}

// ─── page ─────────────────────────────────────────────────────────────────

function NotificationsPage() {
  usePageTitle("Notifications")
  const { canManage, canDo } = useMe()
  const canAdmin = canManage || canDo("notificationsubscription", "view")

  const items = [
    { value: "inbox", label: "Inbox" },
    { value: "subscriptions", label: "Subscriptions" },
    ...(canAdmin ? [{ value: "channels", label: "All channels" }] : []),
  ]
  // "you" and "admin" are the names of older links.
  const channels = canAdmin ? "channels" : "subscriptions"
  const [tab, setTab] = useUrlTab(
    "inbox",
    "tab",
    items.map((i) => i.value),
    { you: "subscriptions", admin: channels, channels }
  )

  return (
    // Own scroll as well as own padding: the root shell clips a top-level
    // route that grows past the viewport.
    <div className="min-h-0 flex-1 overflow-y-auto p-4 lg:p-6">
      <div className="space-y-6">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">
            Notifications
          </h1>
        </div>
        <SegmentedTabs items={items} value={tab} onValueChange={setTab} />
        {tab === "channels" ? (
          <AdminTab />
        ) : tab === "subscriptions" ? (
          <SubscriptionsTab />
        ) : (
          <NotificationInbox />
        )}
      </div>
    </div>
  )
}

// ─── subscriptions ───────────────────────────────────────────────────────────

function SubscriptionsTab() {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["notifications-me"],
    queryFn: () => api<NotificationMe>("/api/monitoring/notifications/me/"),
  })

  const unsub = useMutation({
    mutationFn: (channel: string) =>
      api("/api/monitoring/notifications/unsubscribe/", {
        method: "POST",
        body: JSON.stringify({ channel }),
      }),
    onSuccess: () => {
      toast.success("Unsubscribed")
      qc.invalidateQueries({ queryKey: ["notifications-me"] })
    },
    onError: (e) => apiErrorToast(e),
  })
  const sub = useMutation({
    mutationFn: (channel: string) =>
      api("/api/monitoring/notifications/subscribe/", {
        method: "POST",
        body: JSON.stringify({ channel }),
      }),
    onSuccess: () => {
      toast.success("Subscribed")
      qc.invalidateQueries({ queryKey: ["notifications-me"] })
    },
    onError: (e) => apiErrorToast(e),
  })

  const columns = useMemo<ColumnDef<NotificationMeRow>[]>(
    () => [
      {
        id: "channel",
        header: "Channel",
        cell: ({ row }) => (
          <ScopeLink ch={row.original.channel} className="link font-medium">
            {row.original.channel.name}
          </ScopeLink>
        ),
      },
      {
        id: "sends",
        header: "Sends",
        cell: ({ row }) => (
          <span className="text-muted-foreground">
            {sendsLabel(row.original.channel)}
          </span>
        ),
      },
      {
        id: "scope",
        header: "Scope",
        cell: ({ row }) => (
          <ScopeLink
            ch={row.original.channel}
            className="link font-mono text-[12px]"
          >
            {scopeLabel(row.original.channel)}
          </ScopeLink>
        ),
      },
      {
        id: "source",
        header: "Via",
        cell: ({ row }) => <SourceBadge source={row.original.source} />,
      },
      {
        id: "actions",
        header: "",
        cell: ({ row }) =>
          row.original.can_unsubscribe ? (
            <div className="flex justify-end">
              <Button
                size="sm"
                variant="ghost"
                disabled={unsub.isPending}
                onClick={() => unsub.mutate(row.original.channel.id)}
              >
                Unsubscribe
              </Button>
            </div>
          ) : (
            <div className="flex justify-end pr-2 text-[11px] text-muted-foreground">
              {row.original.mandatory ? "Required" : ""}
            </div>
          ),
      },
    ],
    [unsub]
  )

  if (q.isError) return <QueryError error={q.error} />
  if (q.isPending) return <Loading />
  const data = q.data
  const subs = data?.subscriptions ?? []
  const available = data?.available ?? []

  return (
    <div className="space-y-8">
      <section className="space-y-2">
        <h2 className="text-sm font-semibold">Subscribed</h2>
        {subs.length === 0 ? (
          <EmptyState title="You're not subscribed to anything yet.">
            Admin- and group-assigned notifications appear here automatically.
            Anything you can opt into is listed below.
          </EmptyState>
        ) : (
          <DataTable data={subs} columns={columns} tableId="my-subscriptions" />
        )}
      </section>

      {available.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-sm font-semibold">Available to join</h2>
          <div className="divide-y divide-border rounded-lg border border-border">
            {available.map((ch) => (
              <div
                key={ch.id}
                className="flex items-center justify-between gap-4 px-4 py-3"
              >
                <div>
                  <ScopeLink ch={ch} className="link font-medium">
                    {ch.name}
                  </ScopeLink>
                  <div className="text-[12px] text-muted-foreground">
                    {sendsLabel(ch)} · {scopeLabel(ch)}
                  </div>
                </div>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={!data?.can_subscribe || sub.isPending}
                  onClick={() => sub.mutate(ch.id)}
                >
                  <Plus className="h-3.5 w-3.5" /> Subscribe
                </Button>
              </div>
            ))}
          </div>
          {!data?.can_subscribe && (
            <p className="text-[11px] text-muted-foreground">
              You don't have permission to change your own subscriptions - ask
              an administrator.
            </p>
          )}
        </section>
      )}
    </div>
  )
}

// ─── admin: all channels + subscriptions ────────────────────────────────────

function AdminTab() {
  const { canDo, canManage } = useMe()
  const canWrite = canManage || canDo("notificationsubscription", "add")
  const qc = useQueryClient()
  const [adding, setAdding] = useState(false)

  const subsQ = useQuery({
    queryKey: ["subscriptions"],
    queryFn: () =>
      apiAll<NotificationSubscription>("/api/monitoring/subscriptions/"),
  })
  const delM = useMutation({
    mutationFn: (id: string) =>
      api(`/api/monitoring/subscriptions/${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Removed")
      qc.invalidateQueries({ queryKey: ["subscriptions"] })
    },
    onError: (e) => apiErrorToast(e),
  })

  const columns = useMemo<ColumnDef<NotificationSubscription>[]>(
    () => [
      {
        id: "channel",
        header: "Channel",
        cell: ({ row }) => (
          <span className="font-medium">{row.original.channel_name}</span>
        ),
      },
      {
        id: "subscriber",
        header: "Subscriber",
        cell: ({ row }) =>
          row.original.group ? (
            <Badge variant="secondary">group · {row.original.group_name}</Badge>
          ) : (
            <UserName
              name={row.original.user_username ?? ""}
              avatar={row.original.user_avatar}
              id={row.original.user}
            />
          ),
      },
      {
        id: "mandatory",
        header: "Type",
        cell: ({ row }) =>
          row.original.mandatory ? (
            <Badge variant="secondary">Mandatory</Badge>
          ) : (
            <Badge variant="outline">Self</Badge>
          ),
      },
      {
        id: "actions",
        header: "",
        cell: ({ row }) =>
          canWrite ? (
            <div className="flex justify-end">
              <Button
                writes="DELETE /api/monitoring/subscriptions/{}/"
                size="sm"
                variant="ghost"
                disabled={delM.isPending}
                onClick={() => delM.mutate(row.original.id)}
              >
                <Trash2 className="h-3.5 w-3.5" /> Remove
              </Button>
            </div>
          ) : null,
      },
    ],
    [canWrite, delM]
  )

  if (subsQ.isError) return <QueryError error={subsQ.error} />
  if (subsQ.isPending) return <Loading />
  const rows = subsQ.data?.results ?? []

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted-foreground">
          Every subscription across channels - the groups and users each channel
          reaches. Group subscriptions fan out to members; mandatory ones can't
          be self-removed.
        </p>
        {canWrite && (
          <Button
            writes="POST /api/monitoring/subscriptions/"
            size="sm"
            onClick={() => setAdding(true)}
          >
            <Plus className="h-3.5 w-3.5" /> Add subscription
          </Button>
        )}
      </div>
      {rows.length === 0 ? (
        <EmptyState title="No subscriptions yet.">
          Attach a group or user to an email channel so they receive its
          notifications. No channels yet?{" "}
          <Link
            to="/channels/new"
            className="font-medium text-primary underline"
          >
            Create one
          </Link>
          . For a single prefix or IP, the quickest path is the{" "}
          <span className="font-medium">Notify me</span> button on its
          Monitoring tab.
        </EmptyState>
      ) : (
        <DataTable data={rows} columns={columns} tableId="subscriptions" />
      )}
      {adding && (
        <AddSubscriptionDialog
          open={adding}
          onOpenChange={setAdding}
          onSaved={() => qc.invalidateQueries({ queryKey: ["subscriptions"] })}
        />
      )}
    </div>
  )
}

function AddSubscriptionDialog({
  open,
  onOpenChange,
  onSaved,
}: {
  open: boolean
  onOpenChange: (o: boolean) => void
  onSaved: () => void
}) {
  const [channel, setChannel] = useState<string | null>(null)
  const [kind, setKind] = useState<"group" | "user">("group")
  const [group, setGroup] = useState<string | null>(null)
  const [user, setUser] = useState<string | null>(null)
  const [mandatory, setMandatory] = useState(true)

  const channelsQ = useQuery({
    queryKey: ["channels"],
    queryFn: () => apiAll<NotificationChannel>("/api/monitoring/channels/"),
  })
  // Tenant members, not /api/users/: adding a subscription is not user
  // administration.
  const groupsQ = usePeopleGroups(open)
  const usersQ = usePeople(open)

  const save = useMutation({
    mutationFn: () =>
      api("/api/monitoring/subscriptions/", {
        method: "POST",
        body: JSON.stringify({
          channel,
          group: kind === "group" ? Number(group) : null,
          user: kind === "user" ? Number(user) : null,
          mandatory,
        }),
      }),
    onSuccess: () => {
      toast.success("Subscription added")
      onSaved()
      onOpenChange(false)
    },
    onError: (e) => apiErrorToast(e),
  })

  const emailChannels = (channelsQ.data?.results ?? []).filter(
    (c) => c.kind === "email"
  )
  const ready = channel && (kind === "group" ? group : user)

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>Add subscription</DialogTitle>
        </DialogHeader>
        <div className="grid gap-4">
          {emailChannels.length === 0 ? (
            <div className="rounded-md border border-border bg-muted/40 px-3 py-2 text-[13px] text-muted-foreground">
              No email channels yet. A channel is the email list a subscription
              points at.{" "}
              <Link
                to="/channels/new"
                className="font-medium text-primary underline"
              >
                Create one
              </Link>{" "}
              first, or use the per-prefix/IP{" "}
              <span className="font-medium">Notify me</span> button on a
              prefix's Monitoring tab.
            </div>
          ) : (
            <FormCombobox
              label="Channel"
              value={channel}
              onChange={setChannel}
              placeholder="Pick an email channel"
              options={emailChannels.map((c) => ({
                value: c.id,
                label: c.name,
              }))}
              searchPlaceholder="Search channels…"
              emptyText="No channels."
            />
          )}
          <FormSelect
            label="Subscriber type"
            value={kind}
            onChange={(v) => setKind((v as "group" | "user") ?? "group")}
            options={[
              { value: "group", label: "Group" },
              { value: "user", label: "User" },
            ]}
          />
          {kind === "group" ? (
            <FormCombobox
              label="Group"
              value={group}
              onChange={setGroup}
              placeholder="Pick a group"
              options={(groupsQ.data?.results ?? []).map((g) => ({
                value: String(g.id),
                label: g.name,
              }))}
              searchPlaceholder="Search groups…"
              emptyText="No groups."
            />
          ) : (
            <FormCombobox
              label="User"
              value={user}
              onChange={setUser}
              placeholder="Pick a user"
              options={(usersQ.data?.results ?? []).map((u) => ({
                value: String(u.id),
                label: u.email ? `${u.username} · ${u.email}` : u.username,
              }))}
              searchPlaceholder="Search users…"
              emptyText="No users."
            />
          )}
          <FormCheckbox
            label="Mandatory"
            checked={mandatory}
            onChange={setMandatory}
            hint="The subscriber can't remove this themselves. Group subscriptions are always mandatory for members."
          />
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            writes="POST /api/monitoring/subscriptions/"
            disabled={!ready || save.isPending}
            onClick={() => save.mutate()}
          >
            {save.isPending ? "Adding…" : "Add"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
