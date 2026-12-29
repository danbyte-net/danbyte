import { useState } from "react"
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { SharedCredential, SharedLoginHolder } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { DeleteButton, EditButton } from "@/components/action-ribbon"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { TimeCell } from "@/components/cells/time-ago"
import { kindLabel } from "@/components/columns/shared-credential-columns"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { KeptBy } from "@/components/kept-by"
import { KvCard, dash, mono } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { RevealSharedLogin } from "@/components/logins/reveal-shared-login"
import { SHARED_LOGINS_URL } from "@/components/logins/set-login"
import {
  SharedLoginDelete,
  SharedLoginDialog,
} from "@/components/logins/shared-login-dialog"
import { SharedLoginHostsTab } from "@/components/logins/shared-login-hosts"
import { ruleInWords } from "@/components/logins/why-here"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { SimpleTable } from "@/components/ui/simple-table"
import { PersonLink } from "@/components/user-avatar"

// One shared login: what it is, the hosts it is used on, and who may use it.
export const Route = createFileRoute("/device-access_/$id")({
  component: SharedLoginPage,
})

function SharedLoginPage() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["shared-credentials", id],
    queryFn: () => api<SharedCredential>(`${SHARED_LOGINS_URL}${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (!q.data)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  return <Body login={q.data} />
}

type Tab = "overview" | "hosts" | "who" | "history"

function Body({ login: c }: { login: SharedCredential }) {
  const [tab, setTab] = useUrlTab<Tab>("overview")
  const nav = useNavigate()
  const { canDo } = useMe()
  const [editing, setEditing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const canEdit = canDo("sharedcredential", "change")
  // Who holds which permission is for who manages users.
  const seesWho = canDo("user", "change")
  const who = useQuery({ ...whoQuery(c.id), enabled: seesWho })
  const whoCount = who.data?.results.length
  const hosts = c.hosts ?? { count: 0, hidden: 0 }
  const toHosts = (
    <Link
      to="/device-access/$id"
      params={{ id: c.id }}
      search={{ tab: "hosts" } as never}
      className="link"
    >
      {hosts.count.toLocaleString()} host{hosts.count === 1 ? "" : "s"}
    </Link>
  )
  return (
    <DetailShell
      backTo="/device-access"
      backLabel="Shared logins"
      title={c.name}
      actions={
        c.secret_set &&
        canDo("sharedcredential", "reveal") && <RevealSharedLogin login={c} />
      }
      edit={canEdit && <EditButton onClick={() => setEditing(true)} />}
      remove={
        canDo("sharedcredential", "delete") && (
          <DeleteButton onClick={() => setDeleting(true)} />
        )
      }
      hero={
        <DetailHero
          title={c.name}
          badges={
            <Badge variant={c.enabled ? "success" : "secondary"}>
              {c.enabled ? "Enabled" : "Disabled"}
            </Badge>
          }
          description={c.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "hosts", label: "Hosts", count: hosts.count },
        ...(seesWho
          ? [{ value: "who", label: "Who can use it", count: whoCount }]
          : []),
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v)}
    >
      <DetailTab value="overview">
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          <KvCard
            title="Login"
            rows={[
              { label: "Kind", value: kindLabel(c.kind) },
              {
                label: "Username",
                value: mono(c.username),
                copy: c.username || undefined,
              },
              { label: "Port", value: c.port ?? "Default" },
              {
                label: "Password or key",
                value: c.secret_set ? (
                  <KeptBy
                    managed={c.secret_managed}
                    store={c.secret_provider}
                    label={false}
                  />
                ) : (
                  "Not set yet"
                ),
              },
              {
                label: "Weight",
                value: (
                  <>
                    {c.weight}{" "}
                    <span className="text-muted-foreground">
                      · lowest is tried first
                    </span>
                  </>
                ),
              },
              {
                label: "If it is refused",
                value: c.fall_through
                  ? "Try the next login"
                  : "Stop, and try no other login",
              },
            ]}
          />
          <KvCard
            title="Hosts"
            rows={[
              {
                label: "Used on",
                value: (
                  <>
                    {toHosts}
                    {hosts.hidden > 0 && (
                      <span className="text-muted-foreground">
                        {" "}
                        and {hosts.hidden.toLocaleString()} you can't see
                      </span>
                    )}
                  </>
                ),
              },
              { label: "Rule", value: ruleInWords(c) || dash },
              { label: "Set by hand", value: c.named_hosts || dash },
              {
                label: "Last used",
                value: c.last_used_at ? (
                  <TimeCell iso={c.last_used_at} />
                ) : (
                  dash
                ),
              },
              { label: "Times used", value: c.times_used || dash },
            ]}
          />
        </div>
      </DetailTab>
      <DetailTab value="hosts">
        <SharedLoginHostsTab
          login={c}
          onAdd={canEdit ? () => setEditing(true) : undefined}
        />
      </DetailTab>
      {seesWho && (
        <DetailTab value="who">
          <Who id={c.id} />
        </DetailTab>
      )}
      <DetailTab value="history">
        <ChangeLogPanel
          objectType="monitoring.sharedcredential"
          objectId={c.id}
        />
      </DetailTab>
      <SharedLoginDialog
        credential={c}
        open={editing}
        onOpenChange={setEditing}
      />
      <SharedLoginDelete
        credential={deleting ? c : null}
        onOpenChange={setDeleting}
        onDeleted={() => void nav({ to: "/device-access" })}
      />
    </DetailShell>
  )
}

/** "Yes", "At Aarhus" or nothing. */
function where(sites: string[] | null) {
  if (!sites) return dash
  return sites.length ? `At ${sites.join(", ")}` : "Yes"
}

const whoQuery = (id: string) => ({
  queryKey: ["shared-credentials", id, "who"],
  queryFn: () =>
    api<{ results: SharedLoginHolder[] }>(`${SHARED_LOGINS_URL}${id}/who/`),
})

function Who({ id }: { id: string }) {
  const q = useQuery(whoQuery(id))
  if (q.isLoading) return <Loading />
  if (!q.data) return <QueryError error={q.error} />
  return (
    <div className="max-w-3xl space-y-2">
      <p className="text-xs text-muted-foreground">
        Superusers can always use and show it. Others need a permission.
      </p>
      <SimpleTable
        data={q.data.results}
        getRowKey={(h) => `${h.kind}-${h.id}`}
        empty="Nobody else."
        columns={[
          {
            id: "name",
            header: "Name",
            flex: true,
            cell: (h) =>
              h.kind === "user" ? (
                <PersonLink name={h.name} id={h.id} />
              ) : (
                <Link
                  to="/groups/$id/edit"
                  params={{ id: String(h.id) }}
                  className="link"
                >
                  {h.name}
                </Link>
              ),
          },
          {
            id: "kind",
            header: "Kind",
            cell: (h) => (h.kind === "user" ? "User" : "Group"),
          },
          {
            id: "use",
            header: "Use in the SSH terminal",
            cell: (h) => where(h.use),
          },
          {
            id: "reveal",
            header: "Show the password or key",
            cell: (h) => where(h.reveal),
          },
        ]}
      />
    </div>
  )
}
