import { useMemo, useState } from "react"
import { Link, createFileRoute } from "@tanstack/react-router"

import { atWall } from "@/lib/oncall"
import type { OnCallAbsence, OnCallTeam, ShiftDraft } from "@/lib/oncall"
import { addDays, useDateFormat } from "@/lib/datetime"
import { useMe } from "@/lib/use-me"
import { useUrlEnum } from "@/lib/use-url-state"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { TableActions } from "@/components/table-actions"
import { Button } from "@/components/ui/button"
import { buildOnCallTeamColumns } from "@/components/columns/oncall-team-columns"
import { OnCallHistory } from "@/components/oncall/alert-history"
import { CalendarLinkButton } from "@/components/oncall/calendar-link"
import { MailProblem } from "@/components/oncall/mail-problem"
import { OnCallScheduleView } from "@/components/oncall/on-call-schedule"
import { OnCallTeamDeleteDialog } from "@/components/oncall/team-delete-dialog"
import { useOnCallTeams } from "@/components/oncall/use-oncall"

export const Route = createFileRoute("/on-call/")({
  component: OnCallPage,
})

const TABS = ["schedule", "teams", "history"] as const
const TAB_ITEMS = [
  { value: "schedule", label: "Schedule" },
  { value: "teams", label: "Teams" },
  { value: "history", label: "Alert history" },
] as const

function OnCallPage() {
  const [tab, setTab] = useUrlEnum("tab", "schedule", TABS)
  const { canDo, humanIds } = useMe()
  const { today, settings } = useDateFormat()
  const teams = useOnCallTeams()
  const [adding, setAdding] = useState<ShiftDraft | null>(null)
  const [away, setAway] = useState<OnCallAbsence | "new" | null>(null)
  const [deleting, setDeleting] = useState<OnCallTeam | null>(null)

  const canAdd = canDo("oncallteam", "add")
  const canChange = canDo("oncallteam", "change")
  const canDelete = canDo("oncallteam", "delete")
  const rows = teams.data?.results ?? []
  const schedule = tab === "schedule"
  const none = teams.isSuccess && rows.length === 0

  const columns = useMemo(
    () =>
      buildOnCallTeamColumns({
        humanIds,
        actions: {
          editTo: canChange ? "/on-call/$id/edit" : undefined,
          editParams: (t) => ({ id: t.id }),
          onDelete: canDelete ? setDeleting : undefined,
          removes: "DELETE /api/oncall/teams/{}/",
        },
      }),
    [humanIds, canChange, canDelete]
  )

  const addTeam = canAdd && (
    <Button size="sm" asChild>
      <Link to="/on-call/new">Add team</Link>
    </Button>
  )
  const day = (n: number) =>
    atWall({ date: addDays(today, n), time: "08:00" }, settings.timezone)

  return (
    <ListPageShell
      title="On-call"
      tabs={
        <SegmentedTabs
          label="On-call"
          value={tab}
          onValueChange={setTab}
          items={TAB_ITEMS.map((i) =>
            i.value === "teams" ? { ...i, count: rows.length || undefined } : i
          )}
        />
      }
      add={
        tab === "teams" || none
          ? addTeam
          : schedule &&
            canChange && (
              <Button
                size="sm"
                writes="POST /api/oncall/shifts/"
                onClick={() =>
                  setAdding({
                    team_id: rows.length === 1 ? rows[0].id : null,
                    contact_id: null,
                    start: day(1),
                    end: day(2),
                    is_cover: false,
                    note: "",
                  })
                }
              >
                Add shift
              </Button>
            )
      }
      actions={
        schedule ? (
          !none && (
            <>
              <CalendarLinkButton />
              {canDo("oncallabsence", "add") && (
                <Button
                  size="sm"
                  variant="outline"
                  writes="POST /api/oncall/absences/"
                  onClick={() => setAway("new")}
                >
                  Time away
                </Button>
              )}
            </>
          )
        ) : tab === "teams" ? (
          <TableActions ioType="oncallteam" />
        ) : undefined
      }
      query={teams}
      summary={!none && <MailProblem />}
    >
      {none ? (
        <EmptyState title="No on-call teams yet.">
          {addTeam && <div className="mt-3">{addTeam}</div>}
        </EmptyState>
      ) : schedule ? (
        <OnCallScheduleView
          adding={adding}
          onAdding={setAdding}
          away={away}
          onAway={setAway}
        />
      ) : tab === "history" ? (
        <OnCallHistory teams={rows} />
      ) : (
        <DataTable
          data={rows}
          columns={columns}
          tableId="oncall-teams"
          flexColumn="rotation"
        />
      )}
      <OnCallTeamDeleteDialog
        team={deleting}
        onClose={() => setDeleting(null)}
      />
    </ListPageShell>
  )
}
