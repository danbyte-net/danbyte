import { useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { ChevronLeft, ChevronRight } from "lucide-react"

import { api } from "@/lib/api"
import {
  addDays,
  dayIn,
  formatCustom,
  isIsoDate,
  useDateFormat,
} from "@/lib/datetime"
import { ONLY_ME, onlyOf, ownContact } from "@/lib/oncall"
import type {
  OnCallAbsence,
  OnCallGap,
  OnCallSchedule,
  OnCallSpan,
  ShiftDraft,
} from "@/lib/oncall"
import { mondayOf, monthOf, shiftMonth } from "@/lib/oncall-calendar"
import { useMe } from "@/lib/use-me"
import { useUrlEnum, useUrlText } from "@/lib/use-url-state"
import { isOtherZone, offsetAt, placeOf } from "@/lib/zones"
import { Loading } from "@/components/loading"
import { iso, isoWeek, monthCells } from "@/components/planning/calendar-month"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Combobox } from "@/components/ui/combobox"
import { Section } from "@/components/ui/section"
import { AwayDialog, AwayList } from "./away"
import { OnCallCalendar } from "./on-call-calendar"
import { GapList, OnCallNowSection } from "./on-call-now"
import { EditShiftDialog, ShiftDialog } from "./shift-dialog"
import { SpanDialog } from "./span-dialog"
import {
  onCallKey,
  useMinute,
  useOnCallNow,
  useOnCallSchedule,
  useOnCallTeams,
} from "./use-oncall"

const VIEWS = ["month", "week"] as const
const VIEW_ITEMS = [
  { value: "month", label: "Month" },
  { value: "week", label: "Week" },
] as const

const localDay = (day: string) => {
  const { year, month } = monthOf(day)
  return new Date(year, month, Number(day.slice(8)))
}

/** The Schedule tab: who is on call now, the gaps ahead, and the calendar. */
export function OnCallScheduleView({
  adding,
  onAdding,
  away,
  onAway,
}: {
  /** The shift form, opened from the page's header or from here. */
  adding: ShiftDraft | null
  onAdding: (draft: ShiftDraft | null) => void
  away: OnCallAbsence | "new" | null
  onAway: (away: OnCallAbsence | "new" | null) => void
}) {
  const nowQ = useOnCallNow()
  const gapsQ = useQuery({
    queryKey: onCallKey("gaps"),
    queryFn: () => api<OnCallGap[]>("/api/oncall/gaps/?days=30"),
  })
  const [opened, setOpened] = useState<{
    span: OnCallSpan
    team: OnCallSchedule["teams"][number] | undefined
  } | null>(null)
  const [editing, setEditing] = useState<string | null>(null)
  if (nowQ.isError) return <QueryError error={nowQ.error} />
  if (!nowQ.data) return <Loading />
  const teams = nowQ.data.teams
  return (
    <div className="space-y-6">
      <OnCallNowSection teams={teams} />
      {gapsQ.isError && <QueryError error={gapsQ.error} />}
      <GapList gaps={gapsQ.data ?? []} onFill={onAdding} />
      <CalendarSection
        teams={teams}
        onOpen={(span, team) => setOpened({ span, team })}
      />
      <AwayList onEdit={onAway} />
      <SpanDialog
        span={opened?.span ?? null}
        team={opened?.team}
        onClose={() => setOpened(null)}
        onCover={(draft) => {
          setOpened(null)
          onAdding(draft)
        }}
        onEditShift={(id) => {
          setOpened(null)
          setEditing(id)
        }}
      />
      <ShiftDialog
        draft={adding}
        teams={teams}
        onClose={() => onAdding(null)}
      />
      <EditShiftDialog
        id={editing}
        teams={teams}
        onClose={() => setEditing(null)}
      />
      <AwayDialog
        open={away !== null}
        absence={away === "new" ? null : away}
        onClose={() => onAway(null)}
      />
    </div>
  )
}

function CalendarSection({
  teams,
  onOpen,
}: {
  teams: { id: string; name: string; color: string }[]
  onOpen: (span: OnCallSpan, team?: OnCallSchedule["teams"][number]) => void
}) {
  const { today, settings, formatDate } = useDateFormat()
  const now = useMinute()
  const [view, setView] = useUrlEnum("view", "month", VIEWS)
  const [asked, setDay] = useUrlText("day")
  const [team, setTeam] = useUrlText("team")
  const day = isIsoDate(asked) ? asked : today
  const { me } = useMe()
  const allTeams = useOnCallTeams().data?.results
  const inTeam = ownContact(allTeams ?? [], me.id ?? null) !== null
  const mine = inTeam && team === ONLY_ME
  const picked = teams.some((t) => t.id === team) ? team : ""

  const { year, month } = monthOf(day)
  const days = useMemo(
    () =>
      view === "month"
        ? monthCells(year, month)
        : Array.from({ length: 7 }, (_, i) =>
            localDay(addDays(mondayOf(day), i))
          ),
    [view, year, month, day]
  )
  const q = useOnCallSchedule(iso(days[0]), iso(days[days.length - 1]), {
    team: picked,
  })
  const shown = useMemo(
    () => (q.data && mine && me.id != null ? onlyOf(q.data, me.id) : q.data),
    [q.data, mine, me.id]
  )
  const noTurns =
    mine &&
    shown !== undefined &&
    !shown.spans.some(
      (s) =>
        dayIn(Date.parse(s.end) - 1, settings.timezone) >= iso(days[0]) &&
        dayIn(Date.parse(s.start), settings.timezone) <=
          iso(days[days.length - 1])
    )
  const shift = (by: number) =>
    setDay(view === "month" ? shiftMonth(day, by) : addDays(day, by * 7))
  const label =
    view === "month"
      ? formatCustom(
          `${day.slice(0, 7)}-01`,
          { month: "long", year: "numeric" },
          settings
        )
      : `W${isoWeek(days[3])} · ${formatDate(iso(days[0]))} – ${formatDate(iso(days[6]))}`
  // Whose clock the times are on, when it isn't the computer's or a team here
  // is on another.
  const saysZone =
    isOtherZone(new Date(now).toISOString(), settings.timezone) ||
    (q.data?.teams ?? []).some(
      (t) =>
        t.timezone &&
        offsetAt(now, t.timezone) !== offsetAt(now, settings.timezone)
    )
  return (
    <Section title="Calendar">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <Button
          size="icon-sm"
          variant="ghost"
          aria-label="Previous"
          onClick={() => shift(-1)}
        >
          <ChevronLeft className="h-4 w-4" />
        </Button>
        <Button
          size="icon-sm"
          variant="ghost"
          aria-label="Next"
          onClick={() => shift(1)}
        >
          <ChevronRight className="h-4 w-4" />
        </Button>
        <span className="text-sm font-medium whitespace-nowrap">{label}</span>
        <Button
          size="sm"
          variant="ghost"
          className="text-muted-foreground"
          onClick={() => setDay("")}
        >
          Today
        </Button>
        <div className="ml-auto flex items-center gap-2">
          {saysZone && (
            <Badge variant="warning" className="font-normal">
              {placeOf(settings.timezone)} time
            </Badge>
          )}
          {(teams.length > 1 || inTeam) && (
            <Combobox
              aria-label="Team"
              className="h-8 w-44 shrink-0 text-xs"
              value={mine ? ONLY_ME : picked || null}
              onChange={(v) => setTeam(v ?? "")}
              options={[
                ...(inTeam ? [{ value: ONLY_ME, label: "Only me" }] : []),
                ...teams.map((t) => ({
                  value: t.id,
                  label: t.name,
                  color: t.color,
                  badge: true,
                })),
              ]}
              noneLabel="All teams"
              placeholder="All teams"
            />
          )}
          <SegmentedTabs
            label="Calendar view"
            value={view}
            onValueChange={setView}
            items={VIEW_ITEMS}
          />
        </div>
      </div>
      {noTurns && (
        <p className="mb-2 text-sm text-muted-foreground">
          You are not on call in these weeks.
        </p>
      )}
      {q.isError ? (
        <QueryError error={q.error} />
      ) : shown ? (
        <OnCallCalendar
          days={days}
          month={view === "month" ? month : null}
          schedule={shown}
          mine={mine}
          today={today}
          now={now}
          onOpen={(span) =>
            onOpen(
              span,
              shown.teams.find((t) => t.id === span.team_id)
            )
          }
        />
      ) : (
        <Loading />
      )}
    </Section>
  )
}
