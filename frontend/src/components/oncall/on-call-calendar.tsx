import { useMemo } from "react"

import type { OnCallSchedule, OnCallSpan } from "@/lib/oncall"
import { sourceText } from "@/lib/oncall"
import { layOutSpans, placeIn } from "@/lib/oncall-calendar"
import type { SpanBar } from "@/lib/oncall-calendar"
import { useDateFormat } from "@/lib/datetime"
import { cn, cssColor } from "@/lib/utils"
import { ColorBadge } from "@/components/cells/color-badge"
import { WEEKDAYS, iso, isoWeek } from "@/components/planning/calendar-month"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { useWhen } from "./use-oncall"

const BAR = 22

/** A bar shorter than a day has room for the person only. */
const DAY = 0.99 / 7

/**
 * Who is on call, a row for each team in every week. The month and the week
 * are the same drawing: the week has the teams' names on the left and the
 * hours in the bars. Days, week numbers and "today" are the planning
 * calendar's.
 */
export function OnCallCalendar({
  days,
  month,
  schedule,
  today,
  now,
  onOpen,
}: {
  /** Whole weeks, Monday first. */
  days: Date[]
  /** The month shown; the days of others are muted. Null for a week. */
  month: number | null
  schedule: OnCallSchedule
  today: string
  now: number
  onOpen: (span: OnCallSpan) => void
}) {
  const { settings } = useDateFormat()
  const week = month === null
  const teams = schedule.teams
  const ids = useMemo(() => teams.map((t) => t.id), [teams])
  const weeks = Array.from({ length: days.length / 7 }, (_, i) =>
    days.slice(i * 7, i * 7 + 7)
  )
  const lane = week ? 32 : BAR
  const height = teams.length * lane
  const names = week && teams.length > 0

  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <div className="flex min-w-160">
        {names && (
          <div className="shrink-0 border-r border-border">
            <div className="h-14 border-b border-border bg-muted/30" />
            {teams.map((t) => (
              <div
                key={t.id}
                className="flex items-center px-2"
                style={{ height: lane }}
              >
                <ColorBadge name={t.name} color={t.color} />
              </div>
            ))}
          </div>
        )}
        <div className="min-w-0 flex-1">
          <div className="grid h-7 grid-cols-7 border-b border-border bg-muted/30">
            {WEEKDAYS.map((d) => (
              <div
                key={d}
                className="px-2 py-1.5 text-[11px] font-medium text-muted-foreground"
              >
                {d}
              </div>
            ))}
          </div>
          {weeks.map((row, wi) => {
            const monday = iso(row[0])
            const at = placeIn(
              monday,
              new Date(now).toISOString(),
              settings.timezone
            )
            return (
              <div
                key={monday}
                className={cn(
                  "relative",
                  wi < weeks.length - 1 && "border-b border-border"
                )}
              >
                <div className="grid grid-cols-7">
                  {row.map((day, di) => (
                    <div
                      key={iso(day)}
                      className={cn(
                        "relative border-r border-border last:border-r-0",
                        !week && day.getMonth() !== month && "bg-muted/20"
                      )}
                      style={{ height: height + 28 + (week ? 0 : 8) }}
                    >
                      <span
                        className={cn(
                          "num m-1 inline-flex size-5 items-center justify-center rounded-full text-[11px]",
                          !week && day.getMonth() !== month
                            ? "text-muted-foreground/60"
                            : "text-muted-foreground",
                          iso(day) === today &&
                            "bg-primary font-medium text-primary-foreground"
                        )}
                      >
                        {day.getDate()}
                      </span>
                      {di === 0 && (
                        <span className="num absolute top-1.5 right-1.5 text-[9px] leading-none text-muted-foreground/60">
                          W{isoWeek(row[3])}
                        </span>
                      )}
                    </div>
                  ))}
                </div>
                <div className="absolute inset-x-0 top-7" style={{ height }}>
                  {layOutSpans(
                    monday,
                    schedule.spans,
                    ids,
                    settings.timezone,
                    now
                  ).map((bar) => (
                    <TurnBar
                      key={`${bar.span.team_id}|${bar.span.start}`}
                      bar={bar}
                      team={teams[bar.lane]}
                      laneHeight={lane}
                      week={week}
                      named={!week && teams.length > 1}
                      onOpen={() => onOpen(bar.span)}
                    />
                  ))}
                </div>
                {at > 0 && at < 1 && (
                  <div
                    aria-hidden
                    data-now
                    className="pointer-events-none absolute top-7 bottom-0 w-px bg-foreground/50"
                    style={{ left: `${at * 100}%` }}
                  />
                )}
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

function TurnBar({
  bar,
  team,
  laneHeight,
  week,
  named,
  onOpen,
}: {
  bar: SpanBar
  team: { name: string; color: string }
  laneHeight: number
  week: boolean
  /** The team's name in the bar, where nothing beside it says it. */
  named: boolean
  onOpen: () => void
}) {
  const { formatTime } = useDateFormat()
  const when = useWhen()
  const { span } = bar
  const gap = span.state === "gap"
  const who = gap ? "Nobody" : (span.contact?.name ?? "")
  const wide = bar.width >= DAY
  const color = cssColor(team.color) ?? "var(--muted-foreground)"
  const times = `${when(span.start)} to ${when(span.end)}`
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          onClick={onOpen}
          aria-label={`${team.name}: ${who}, ${times}`}
          data-turn={gap ? "gap" : "on"}
          className={cn(
            // The left edge is the team's color; the gap between two turns is
            // the pixel each leaves free at its end.
            "absolute flex items-center gap-1 overflow-hidden rounded-[4px] border-l-3 px-1 text-left text-[11px] whitespace-nowrap hover:brightness-95 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none dark:hover:brightness-125",
            bar.continuesBefore && "rounded-l-none",
            bar.continuesAfter && "rounded-r-none",
            gap && "font-medium text-destructive"
          )}
          style={{
            left: `${bar.left * 100}%`,
            width: `calc(${bar.width * 100}% - ${bar.continuesAfter ? 0 : 2}px)`,
            top: bar.lane * laneHeight + (week ? 3 : 0),
            height: laneHeight - (week ? 6 : 3),
            borderLeftColor: color,
            backgroundColor: gap
              ? "color-mix(in srgb, var(--destructive) 12%, var(--background))"
              : `color-mix(in srgb, ${color} 20%, var(--background))`,
          }}
        >
          {named && wide && <span className="font-medium">{team.name}</span>}
          <span className="truncate">{who}</span>
          {week && wide && (
            <span className="num truncate opacity-70">
              {formatTime(span.start)}-{formatTime(span.end)}
            </span>
          )}
        </button>
      </TooltipTrigger>
      <TooltipContent
        side="top"
        variant="panel"
        className="max-w-xs flex-col items-start gap-0.5 text-[11px]"
      >
        <p className="font-medium">
          {team.name}: {who}
        </p>
        <p className="num text-muted-foreground">{times}</p>
        {span.source && (
          <p className="text-muted-foreground">{sourceText(span)}</p>
        )}
      </TooltipContent>
    </Tooltip>
  )
}
