import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { api, type RBACUser, type UserAccessSummary } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { UserForm } from "@/components/user-form"
import { AccessLogTabs } from "@/components/audit/access-log-tabs"
import { EditPageShell } from "@/components/edit-page-shell"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Loading } from "@/components/loading"
import { UserAvatar } from "@/components/user-avatar"

export const Route = createFileRoute("/users/$id_/edit")({
  component: EditUserPage,
})

// A plain-language read of what this user can do, so an admin doesn't decode
// ObjectPermission rows. Admin-only endpoint; failures just hide the banner.
function AccessSummary({ id }: { id: string }) {
  const q = useQuery({
    queryKey: ["user-access", id],
    queryFn: () => api<UserAccessSummary>(`/api/users/${id}/access-summary/`),
    retry: false,
  })
  const s = q.data
  if (!s) return null
  if (s.is_admin)
    return (
      <div className="mb-4 rounded-md border border-border bg-muted/40 px-3 py-2 text-[13px]">
        <span className="font-medium">Administrator</span> - full access in this
        tenant.
      </div>
    )
  const editLabel =
    s.edit_scope === "all"
      ? "edits everything"
      : s.edit_scope === "sites"
        ? "edits their sites"
        : "read-only"
  const readLabel =
    s.read_scope === "all" ? "reads everything" : "reads their sites"
  return (
    <div className="mb-4 flex flex-wrap items-center gap-2 rounded-md border border-border bg-muted/40 px-3 py-2 text-[13px]">
      <span className="text-muted-foreground">Access:</span>
      <span className="font-medium">{editLabel}</span>
      <span className="text-muted-foreground">·</span>
      <span>{readLabel}</span>
      {s.editable_sites.map((site) => (
        <Badge key={site.id} variant="secondary" className="text-[11px]">
          {site.name}
        </Badge>
      ))}
    </div>
  )
}

// A user administrator may take down someone's picture; only the person
// uploads one.
function PictureRow({ user }: { user: RBACUser }) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const remove = useMutation({
    mutationFn: () =>
      api(`/api/users/${user.id}/avatar/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Picture removed")
      qc.invalidateQueries({ queryKey: ["user", user.id] })
      qc.invalidateQueries({ queryKey: ["users"] })
    },
    onError: (err) => apiErrorToast(err),
  })
  if (!user.avatar?.url || !canDo("user", "change")) return null
  return (
    <div className="mb-4 flex items-center gap-3">
      <UserAvatar
        name={user.username}
        avatar={user.avatar}
        id={user.id}
        size="lg"
      />
      <Button
        writes="DELETE /api/users/{}/avatar/"
        type="button"
        variant="outline"
        size="sm"
        disabled={remove.isPending}
        onClick={() => remove.mutate()}
      >
        {remove.isPending ? "Removing…" : "Remove picture"}
      </Button>
    </div>
  )
}

function EditUserPage() {
  const { id } = Route.useParams()
  const nav = useNavigate()
  const q = useQuery({
    queryKey: ["user", Number(id)],
    queryFn: () => api<RBACUser>(`/api/users/${id}/`),
  })
  return (
    <EditPageShell
      wide
      crumbs={[
        { label: "Users", to: "/users" },
        { label: q.data?.username ?? "…" },
        { label: "Edit" },
      ]}
      title="Edit user"
    >
      {q.isLoading && <Loading />}
      {q.isError && <QueryError error={q.error} />}
      {q.data && (
        <AccessLogTabs objectType="auth.user" objectId={id}>
          <AccessSummary id={id} />
          <PictureRow user={q.data} />
          <UserForm
            user={q.data}
            onSaved={() => nav({ to: "/users" })}
            onCancel={() => nav({ to: "/users" })}
          />
        </AccessLogTabs>
      )}
    </EditPageShell>
  )
}
