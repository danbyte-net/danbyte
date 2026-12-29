import { useState } from "react"
import { Link, createFileRoute, useNavigate } from "@tanstack/react-router"
import { useMutation, useQuery } from "@tanstack/react-query"
import { CalendarDays, Trash2 } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import { useDateFormat } from "@/lib/datetime"
import {
  WEEKDAY_NAMES,
  hoursText,
  refreshIn,
  rotationEnd,
  rotationLines,
  turnMailsText,
  turnText,
  weekdayOf,
} from "@/lib/oncall"
import type { OnCallRotation, OnCallShift, OnCallTeam } from "@/lib/oncall"
import { naturalCompare } from "@/lib/natural-sort"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { DeleteButton, EditButton } from "@/components/action-ribbon"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { TagList } from "@/components/cells/tag-list"
import { secondText } from "@/components/columns/oncall-team-columns"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { CustomFieldValues } from "@/components/custom-field-display"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { KvCard, dash } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { TeamMails, useTeamMailCount } from "@/components/oncall/alert-mails"
import { CalendarLinkButton } from "@/components/oncall/calendar-link"
import { MailProblem } from "@/components/oncall/mail-problem"
import {
  OnCallNowPerson,
  OnCallMembers,
  OnCallPerson,
  OnCallStateBadge,
} from "@/components/oncall/person"
import { SendTestButton } from "@/components/oncall/send-test-button"
import { EditShiftDialog } from "@/components/oncall/shift-dialog"
import { OnCallTeamDeleteDialog } from "@/components/oncall/team-delete-dialog"
import {
  onCallKey,
  useOnCallWork,
  useRefreshOnCall,
  useWhen,
} from "@/components/oncall/use-oncall"
import { TeamChannels } from "@/components/oncall/team-channels"
import { YourTurns } from "@/components/oncall/own-turn"
import { TakeOverButtons } from "@/components/oncall/take-over"
import { OnCallWorkView, workCount } from "@/components/oncall/work"
import { TeamRules } from "@/components/problems/problems-page"
import { useProblemRules } from "@/components/problems/use-problems"
import { QueryError } from "@/components/query-error"
import { RowActions } from "@/components/row-actions"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"

export const Route = createFileRoute("/on-call/$id")({
  component: OnCallTeamPage,
})

const OBJECT_TYPE = "oncall.oncallteam"

function OnCallTeamPage() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: onCallKey("team", id),
    queryFn: () => api<OnCallTeam>(`/api/oncall/teams/${id}/`),
    // Who is on call changes while the page is open.
    refetchInterval: ({ state }) =>
      refreshIn({ teams: state.data?.now ? [state.data.now] : [] }, Date.now()),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body team={q.data} />
}

function Body({ team: t }: { team: OnCallTeam }) {
  const [tab, setTab] = useUrlTab<
    "overview" | "work" | "shifts" | "rules" | "mails" | "journal" | "history"
  >("overview")
  const nav = useNavigate()
  const { canDo } = useMe()
  const when = useWhen()
  const { today, formatDate } = useDateFormat()
  const refresh = useRefreshOnCall()
  const [deleting, setDeleting] = useState(false)
  const [dropping, setDropping] = useState<OnCallRotation | null>(null)
  const canChange = canDo("oncallteam", "change")
  const work = useOnCallWork(t.id)
  const sees = work.data?.sees
  const shifts = useQuery(shiftsQuery(t.id, today))
  const rules = useProblemRules(t.id, canDo("problemrule", "view"))
  const mails = useTeamMailCount(t.id)
  const drop = useMutation({
    mutationFn: (id: string) =>
      api<void>(`/api/oncall/rotations/${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Rotation deleted")
      setDropping(null)
      void refresh()
    },
    onError: (e) => apiErrorToast(e),
  })
  const counts = new Set(rotationLines(t.rotations, today).map((r) => r.id))
  const rotations = [...t.rotations].sort(
    (a, b) =>
      naturalCompare(a.name ?? "", b.name ?? "") ||
      b.starts_on.localeCompare(a.starts_on)
  )
  const named = rotations.some((r) => r.name)
  const limited = rotations.some((r) => Object.keys(r.hours ?? {}).length > 0)

  return (
    <DetailShell
      backTo="/on-call"
      backLabel="On-call"
      title={t.name}
      presence={{ type: "oncallteam", id: t.id }}
      edit={
        canChange && <EditButton to="/on-call/$id/edit" params={{ id: t.id }} />
      }
      actions={
        <>
          <Button size="sm" variant="outline" asChild>
            <Link
              to="/on-call"
              search={{ tab: "schedule", team: t.id } as never}
            >
              <CalendarDays className="h-3.5 w-3.5" /> Schedule
            </Link>
          </Button>
          <CalendarLinkButton team={t} />
          {canChange && <SendTestButton team={t} />}
        </>
      }
      remove={
        canDo("oncallteam", "delete") && (
          <DeleteButton onClick={() => setDeleting(true)} />
        )
      }
      hero={
        <DetailHero
          title={t.name}
          badges={t.now && <OnCallStateBadge state={t.now.state} />}
          description={t.description}
          tags={!!t.tags?.length && <TagList tags={t.tags} listTo="/on-call" />}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        ...(sees && (sees.problems || sees.alerts)
          ? [{ value: "work", label: "Work", count: workCount(work.data) }]
          : []),
        { value: "shifts", label: "Shifts", count: shifts.data?.count },
        ...(canDo("problemrule", "view")
          ? [
              {
                value: "rules",
                label: "Responsible for",
                count: rules.data?.count,
              },
            ]
          : []),
        { value: "mails", label: "Mails", count: mails },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      <DetailTab value="overview">
        <div className="space-y-6">
          <MailProblem team={t.id} />
          <YourTurns team={t.id} />
          <div className="grid gap-6 lg:grid-cols-2">
            <KvCard
              title="Team"
              rows={[
                {
                  label: "On call now",
                  value: t.now ? (
                    <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
                      <OnCallNowPerson team={t.now} />
                      {t.now.end && (
                        <span className="num text-muted-foreground">
                          until {when(t.now.end)}
                        </span>
                      )}
                      <TakeOverButtons team={{ ...t.now, ...t }} />
                    </span>
                  ) : (
                    dash
                  ),
                },
                {
                  label: "Next handover",
                  value: t.now?.next ? (
                    <span className="num inline-flex items-center gap-2">
                      {when(t.now.next.start)}
                      {t.now.next.contact && (
                        <OnCallPerson contact={t.now.next.contact} />
                      )}
                    </span>
                  ) : (
                    dash
                  ),
                },
                { label: "Site", value: t.site?.name ?? "All sites" },
                { label: "Time zone", value: t.timezone || "The tenant's" },
                ...(t.holiday_calendar
                  ? [{ label: "Holidays", value: t.holiday_calendar.name }]
                  : []),
              ]}
            />
            <KvCard
              title="Alerts"
              rows={[
                ...(canDo("notificationchannel", "view")
                  ? [
                      {
                        label: "Channels",
                        value: <TeamChannels teamId={t.id} />,
                      },
                    ]
                  : []),
                { label: "Hours", value: hoursText(t.hours) },
                ...(Object.keys(t.hours).length > 0
                  ? [
                      {
                        label: "Outside the hours",
                        value:
                          t.outside_hours === "fallback"
                            ? "Go to the fallback"
                            : "Wait until the hours start",
                      },
                    ]
                  : []),
                { label: "If nobody acknowledges", value: secondText(t) },
                {
                  label: "If nobody is on call",
                  value: <OnCallPerson contact={t.fallback} />,
                },
                ...(t.self_away
                  ? [
                      {
                        label: "Can't be on call",
                        value: "People can say so themselves",
                      },
                    ]
                  : []),
                ...(t.handover_mail === undefined
                  ? []
                  : [
                      {
                        label: "Mails about turns",
                        value: turnMailsText(t),
                      },
                    ]),
              ]}
            />
            <CustomFieldValues
              model="oncallteam"
              values={t.custom_fields ?? {}}
              layout="cards"
            />
          </div>
          <Section title={named ? "Rotations" : "Rotation"}>
            <SimpleTable
              data={rotations}
              getRowKey={(r) => r.id}
              empty="No rotation. This team has shifts only."
              columns={[
                ...(named
                  ? [
                      {
                        id: "name",
                        header: "Name",
                        cell: (r: OnCallRotation) => r.name || dash,
                      },
                    ]
                  : []),
                {
                  id: "from",
                  header: "From",
                  className: "num",
                  cell: (r) => (
                    <span className="inline-flex items-center gap-2">
                      {formatDate(r.starts_on)}
                      {counts.has(r.id) && <Badge variant="success">Now</Badge>}
                      {r.starts_on > today && (
                        <Badge variant="secondary">Later</Badge>
                      )}
                    </span>
                  ),
                },
                ...(rotations.some((r) => rotationEnd(r, rotations))
                  ? [
                      {
                        id: "until",
                        header: "Until",
                        className: "num",
                        cell: (r: OnCallRotation) => {
                          const end = rotationEnd(r, rotations)
                          return end ? formatDate(end) : dash
                        },
                      },
                    ]
                  : []),
                {
                  id: "members",
                  header: "People",
                  flex: true,
                  cell: (r) => <OnCallMembers members={r.members} />,
                },
                ...(limited
                  ? [
                      {
                        id: "hours",
                        header: "Hours",
                        className: "num",
                        cell: (r: OnCallRotation) => hoursText(r.hours ?? {}),
                      },
                    ]
                  : []),
                {
                  id: "turn",
                  header: "Turn",
                  cell: (r) => turnText(r.turn_days),
                },
                {
                  id: "handover",
                  header: "Handover",
                  className: "num",
                  cell: (r) =>
                    `${r.turn_days % 7 === 0 ? `${WEEKDAY_NAMES[weekdayOf(r.starts_on)]} ` : ""}${r.handover_time.slice(0, 5)}`,
                },
                {
                  id: "actions",
                  header: "",
                  align: "right",
                  cell: (r) =>
                    canChange && (
                      <Button
                        size="icon-sm"
                        variant="ghost"
                        aria-label="Delete rotation"
                        writes="DELETE /api/oncall/rotations/{}/"
                        onClick={() => setDropping(r)}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    ),
                },
              ]}
            />
          </Section>
        </div>
      </DetailTab>
      <DetailTab value="work">
        {work.data && <OnCallWorkView work={work.data} team={t.id} single />}
      </DetailTab>
      <DetailTab value="shifts">
        <Shifts team={t} canChange={canChange} />
      </DetailTab>
      {canDo("problemrule", "view") && (
        <DetailTab value="rules">
          <TeamRules teamId={t.id} />
        </DetailTab>
      )}
      <DetailTab value="mails">
        <TeamMails teamId={t.id} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType={OBJECT_TYPE} objectId={t.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType={OBJECT_TYPE} objectId={t.id} />
      </DetailTab>

      <OnCallTeamDeleteDialog
        team={deleting ? t : null}
        onClose={() => setDeleting(false)}
        onDeleted={() =>
          nav({ to: "/on-call", search: { tab: "teams" } as never })
        }
      />
      <ConfirmDialog
        open={!!dropping}
        onOpenChange={(o) => !o && setDropping(null)}
        title={`Delete the rotation ${dropping?.name ? `${dropping.name} ` : ""}from ${dropping && formatDate(dropping.starts_on)}?`}
        description={
          t.rotations.length > 1
            ? "The other rotations then count for its time."
            : "The team then has shifts only."
        }
        pending={drop.isPending}
        writes="DELETE /api/oncall/rotations/{}/"
        onConfirm={() => dropping && drop.mutate(dropping.id)}
      />
    </DetailShell>
  )
}

const shiftsQuery = (teamId: string, today: string) => ({
  queryKey: onCallKey("shifts", teamId, today),
  queryFn: () =>
    apiAll<OnCallShift>(`/api/oncall/shifts/?team=${teamId}&from=${today}`),
})

/** The shifts planned by hand, from today on. */
function Shifts({ team, canChange }: { team: OnCallTeam; canChange: boolean }) {
  const when = useWhen()
  const { today } = useDateFormat()
  const refresh = useRefreshOnCall()
  const [editing, setEditing] = useState<string | null>(null)
  const [removing, setRemoving] = useState<OnCallShift | null>(null)
  const q = useQuery(shiftsQuery(team.id, today))
  const remove = useMutation({
    mutationFn: (id: string) =>
      api<void>(`/api/oncall/shifts/${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Shift deleted")
      setRemoving(null)
      void refresh()
    },
    onError: (e) => apiErrorToast(e),
  })
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data) return <Loading />
  return (
    <>
      <SimpleTable
        data={q.data.results}
        getRowKey={(s) => s.id}
        empty="No shifts from today on."
        columns={[
          {
            id: "person",
            header: "Person",
            cell: (s) => <OnCallPerson contact={s.contact} />,
          },
          {
            id: "from",
            header: "From",
            className: "num",
            cell: (s) => when(s.start),
          },
          {
            id: "to",
            header: "To",
            className: "num",
            cell: (s) => when(s.end),
          },
          {
            id: "kind",
            header: "Type",
            cell: (s) => (s.is_cover ? "Cover" : "Shift"),
          },
          {
            id: "note",
            header: "Note",
            flex: true,
            cell: (s) => s.note || dash,
          },
          {
            id: "actions",
            header: "",
            align: "right",
            cell: (s) =>
              canChange && (
                <RowActions
                  onEdit={() => setEditing(s.id)}
                  onDelete={() => setRemoving(s)}
                  edits="PATCH /api/oncall/shifts/{}/"
                  removes="DELETE /api/oncall/shifts/{}/"
                />
              ),
          },
        ]}
      />
      <EditShiftDialog
        id={editing}
        teams={[team]}
        onClose={() => setEditing(null)}
      />
      <ConfirmDialog
        open={!!removing}
        onOpenChange={(o) => !o && setRemoving(null)}
        title={`Delete the shift of ${removing?.contact.name}?`}
        pending={remove.isPending}
        writes="DELETE /api/oncall/shifts/{}/"
        onConfirm={() => removing && remove.mutate(removing.id)}
      />
    </>
  )
}
