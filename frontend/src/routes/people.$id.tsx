import { createFileRoute, Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { SlidersHorizontal } from "lucide-react"

import { api, ApiError } from "@/lib/api"
import type { PersonPage } from "@/lib/api"
import { useListCount } from "@/lib/use-list-count"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { EditButton } from "@/components/action-ribbon"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { UserAvatar } from "@/components/user-avatar"
import { PersonAccessTab } from "@/components/people/access-tab"
import { PersonActivityTab } from "@/components/people/activity-tab"
import { PersonChangeSetsTab } from "@/components/people/change-sets-tab"
import { PersonOverviewTab } from "@/components/people/overview-tab"
import { PersonWorkTab, workCount } from "@/components/people/work-tab"
import { MyReportsTab } from "@/components/problems/my-reports"
import { useMyReportCount } from "@/components/problems/use-problems"

// A person's page (docs/features/people-pages.md): who they are, how to reach
// them, what is open for them. `$id` is an id or `@username`.

export const Route = createFileRoute("/people/$id")({ component: PersonRoute })

type Tab =
  "overview" | "change-sets" | "work" | "reports" | "activity" | "access"

function PersonRoute() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["person", id],
    queryFn: () =>
      api<PersonPage>(`/api/people/${encodeURIComponent(id)}/page/`),
  })
  if (q.isLoading) return <Loading />
  // Somebody who left, or whose name this reader doesn't see.
  if (q.error instanceof ApiError && q.error.status === 404)
    return (
      <div className="p-6">
        <EmptyState title="There is no such person here." />
      </div>
    )
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  return q.data ? <Person key={q.data.id} person={q.data} /> : null
}

function Person({ person: p }: { person: PersonPage }) {
  const { canDo, canManageDeployment } = useMe()
  const reports = useMyReportCount(p.is_you)
  // The tab opens on the sets they made.
  const changeSets = useListCount(
    ["change-sets", "person", p.id],
    `/api/change-sets/?author=${p.id}`,
    !!p.change_sets
  )
  const seesDeployments = canDo("blueprintdeployment", "view")
  const deployments = useListCount(
    ["blueprint-deployments", "person", p.id],
    `/api/blueprint-deployments/?person=${p.id}`,
    seesDeployments
  )
  const tabs: { value: Tab; label: string; count?: number }[] = [
    { value: "overview", label: "Overview" },
    ...(p.change_sets
      ? [
          {
            value: "change-sets" as const,
            label: "Change sets",
            count: changeSets,
          },
        ]
      : []),
    ...(Object.keys(p.work).length || seesDeployments
      ? [
          {
            value: "work" as const,
            label: "Work",
            count: workCount(p.work, seesDeployments ? deployments : 0),
          },
        ]
      : []),
    // Only on one's own page: what the team says is for the reporter.
    ...(p.is_you
      ? [{ value: "reports" as const, label: "Reports", count: reports }]
      : []),
    { value: "activity", label: "Activity" },
    ...(p.can_view_access
      ? [{ value: "access" as const, label: "Access" }]
      : []),
  ]
  const [tab, setTab] = useUrlTab<Tab>(
    "overview",
    "tab",
    tabs.map((t) => t.value)
  )
  const back = canDo("user", "view")
    ? ({ to: "/users", label: "Users" } as const)
    : canDo("contact", "view")
      ? ({ to: "/contacts", label: "Contacts" } as const)
      : ({ to: "/", label: "Dashboard" } as const)

  return (
    <DetailShell
      backTo={back.to}
      backLabel={back.label}
      title={p.display_name}
      actions={
        p.is_you && (
          <Button variant="outline" size="sm" asChild>
            <Link to="/preferences">
              <SlidersHorizontal className="h-3.5 w-3.5" /> Preferences
            </Link>
          </Button>
        )
      }
      edit={
        canManageDeployment &&
        canDo("user", "change") && (
          <EditButton to="/users/$id/edit" params={{ id: String(p.id) }} />
        )
      }
      hero={
        <DetailHero
          title={
            <span className="flex items-center gap-2.5">
              <UserAvatar
                name={p.display_name}
                avatar={p.avatar}
                id={p.id}
                size="lg"
              />
              {p.display_name}
            </span>
          }
          badges={
            <>
              {p.is_you && <Badge variant="secondary">You</Badge>}
              {!p.is_active && <Badge variant="secondary">Deactivated</Badge>}
              {p.contact?.title && (
                <span className="text-sm text-muted-foreground">
                  {p.contact.title}
                </span>
              )}
            </>
          }
        />
      }
      tabs={tabs}
      tab={tab}
      onTabChange={setTab}
    >
      <DetailTab value="overview">
        <PersonOverviewTab person={p} />
      </DetailTab>
      <DetailTab value="change-sets" bare>
        <PersonChangeSetsTab person={p} />
      </DetailTab>
      <DetailTab value="work">
        <PersonWorkTab person={p} />
      </DetailTab>
      {p.is_you && (
        <DetailTab value="reports">
          <MyReportsTab />
        </DetailTab>
      )}
      <DetailTab value="activity">
        <PersonActivityTab person={p} />
      </DetailTab>
      {p.can_view_access && (
        <DetailTab value="access">
          <PersonAccessTab person={p} />
        </DetailTab>
      )}
    </DetailShell>
  )
}
