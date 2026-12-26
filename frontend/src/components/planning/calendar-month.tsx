import { useMemo } from "react"
import { Link } from "@tanstack/react-router"
import {
  DndContext,
  PointerSensor,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core"
import { CalendarClock, Flag, GitMerge, Truck, Wrench, Zap } from "lucide-react"

import type {
  PlanningCalendar,
  PlanningCalendarChange,
  PlanningCalendarDelivery,
  PlanningCalendarEvent,
  PlanningCalendarMilestone,
  PlanningCalendarTask,
} from "@/lib/api"
import { OnCallLanes } from "@/components/oncall/on-call-calendar"
import type { OnCallSchedule, OnCallSpan } from "@/lib/oncall"
import { changeLink } from "@/components/planning/change-panel"
import { ColorBadge } from "@/components/cells/color-badge"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { wallOf } from "@/lib/date-input"
import { useDateFormat } from "@/lib/datetime"
import { cn } from "@/lib/utils"

/**
 * A month, with work drawn across it.
 *
 * Tasks are *spans*, so they render as bars that run through the days they
 * cover and carry an arrow where they continue past the edge of a week - the
 * thing a list of due dates cannot show. Milestones and planned changes happen
 * on one day, so they sit inside that day's cell.
 *
 * "Today" comes from the caller's effective timezone, not the browser's, so an
 * operator in Copenhagen and a server in UTC agree about which cell is today.
 */

export const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

export function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(
    d.getDate()
  ).padStart(2, "0")}`
}

/** The 6×7 grid a month is drawn on, Monday first, including the days either
 *  side that fill the first and last weeks. */
function nextDay(dayIso: string): string {
  const [y, m, d] = dayIso.split("-").map(Number)
  return iso(new Date(y, m - 1, d + 1))
}

/** ISO-8601 week number - the week containing that date's Thursday. */
export function isoWeek(d: Date): number {
  const date = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()))
  const day = date.getUTCDay() || 7
  date.setUTCDate(date.getUTCDate() + 4 - day)
  const yearStart = new Date(Date.UTC(date.getUTCFullYear(), 0, 1))
  return Math.ceil(((date.getTime() - yearStart.getTime()) / 86400000 + 1) / 7)
}

export function monthCells(year: number, month: number): Date[] {
  const first = new Date(year, month, 1)
  const lead = (first.getDay() + 6) % 7
  return Array.from(
    { length: 42 },
    (_, i) => new Date(year, month, 1 - lead + i)
  )
}

export interface CalendarOnCall {
  schedule: OnCallSchedule
  now: number
  onOpen: (span: OnCallSpan) => void
}

export interface Bar {
  task: PlanningCalendarTask
  /** 1-based grid columns, inclusive start / exclusive end. */
  from: number
  to: number
  continuesBefore: boolean
  continuesAfter: boolean
  lane: number
}

/** Pack a week's task spans into lanes so no two bars overlap on a row. */
export function layOutWeek(week: Date[], tasks: PlanningCalendarTask[]): Bar[] {
  const weekStart = iso(week[0])
  const weekEnd = iso(week[week.length - 1])
  const bars: Omit<Bar, "lane">[] = []

  for (const task of tasks) {
    // A task dated at one end only occupies that single day.
    const start = task.start_date ?? task.due_date
    const end = task.due_date ?? task.start_date
    if (!start || !end) continue
    if (end < weekStart || start > weekEnd) continue
    const fromIndex = week.findIndex((d) => iso(d) >= start)
    const toIndex = week.reduce((last, d, i) => (iso(d) <= end ? i : last), 0)
    bars.push({
      task,
      from: (fromIndex === -1 ? 0 : fromIndex) + 1,
      to: toIndex + 2,
      continuesBefore: start < weekStart,
      continuesAfter: end > weekEnd,
    })
  }

  // Longest first, then by start: the bars that span the week get the top
  // lanes, which keeps a month readable instead of a staircase.
  bars.sort((a, b) => b.to - b.from - (a.to - a.from) || a.from - b.from)

  const laneEnds: number[] = []
  return bars.map((bar) => {
    let lane = laneEnds.findIndex((end) => end <= bar.from)
    if (lane === -1) lane = laneEnds.length
    laneEnds[lane] = bar.to
    return { ...bar, lane }
  })
}

export function CalendarMonth({
  year,
  month,
  data,
  today,
  onPickDay,
  days,
  tall = false,
  onMoveTask,
  onMoveMilestone,
  onCall,
}: {
  year: number
  month: number
  data: PlanningCalendar | undefined
  /** `YYYY-MM-DD` in the viewer's effective timezone. */
  today: string
  onPickDay?: (day: string) => void
  /** Override the drawn days (a multiple of 7) - the week view passes 7. */
  days?: Date[]
  /** Taller cells, for the week view where one row carries a whole week. */
  tall?: boolean
  /** When set, a task bar can be dragged onto another day: the span shifts,
   *  keeping its length. */
  onMoveTask?: (task: PlanningCalendarTask, day: string) => void
  /** Milestones are a single day - dropping one re-dates it. */
  onMoveMilestone?: (m: PlanningCalendarMilestone, day: string) => void
  /** Who is on call, above the tasks of each week. */
  onCall?: CalendarOnCall
}) {
  const cells = useMemo(
    () => days ?? monthCells(year, month),
    [days, year, month]
  )
  const weeks = useMemo(
    () =>
      Array.from({ length: cells.length / 7 }, (_, i) =>
        cells.slice(i * 7, i * 7 + 7)
      ),
    [cells]
  )
  // An 8px activation threshold keeps plain clicks (open the task) working -
  // the same trick the kanban board uses.
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 8 } })
  )
  const handleDragEnd = (ev: DragEndEvent) => {
    const day = ev.over?.id
    const payload = ev.active.data.current as
      | { task?: PlanningCalendarTask; milestone?: PlanningCalendarMilestone }
      | undefined
    if (typeof day !== "string" || !payload) return
    if (payload.task && onMoveTask) onMoveTask(payload.task, day)
    if (payload.milestone && onMoveMilestone)
      onMoveMilestone(payload.milestone, day)
  }

  const { settings } = useDateFormat()
  const byDay = useMemo(() => {
    // The day a moment falls on where the page's times are.
    const dayOf = (at: string) => wallOf(at, settings.timezone)?.date ?? ""
    const milestones = new Map<string, PlanningCalendarMilestone[]>()
    const changes = new Map<string, PlanningCalendarChange[]>()
    const events = new Map<string, PlanningCalendarEvent[]>()
    const deliveries = new Map<string, PlanningCalendarDelivery[]>()
    for (const d of data?.deliveries ?? []) {
      deliveries.set(d.expected_on, [
        ...(deliveries.get(d.expected_on) ?? []),
        d,
      ])
    }
    for (const m of data?.milestones ?? []) {
      if (!m.due_date) continue
      milestones.set(m.due_date, [...(milestones.get(m.due_date) ?? []), m])
    }
    for (const c of data?.changes ?? []) {
      changes.set(c.effective_date, [
        ...(changes.get(c.effective_date) ?? []),
        c,
      ])
    }
    // A window spans days; mark each day it touches. The entry carries times,
    // so the tooltip still says exactly when inside the day.
    for (const e of [...(data?.events ?? []), ...(data?.change_sets ?? [])]) {
      const from = dayOf(e.starts_at)
      const to = dayOf(e.ends_at ?? e.etr ?? e.starts_at)
      for (let d = from; d <= to; d = nextDay(d)) {
        // A repeating event shows once a day, however many of its
        // occurrences touch it.
        const day = events.get(d) ?? []
        if (!day.some((x) => x.id === e.id)) events.set(d, [...day, e])
      }
    }
    return { milestones, changes, events, deliveries }
  }, [data, settings.timezone])

  return (
    <DndContext sensors={sensors} onDragEnd={handleDragEnd}>
      <div className="overflow-hidden rounded-lg border border-border">
        <div className="grid grid-cols-7 border-b border-border bg-muted/30">
          {WEEKDAYS.map((d) => (
            <div
              key={d}
              className="px-2 py-1.5 text-[11px] font-medium text-muted-foreground"
            >
              {d}
            </div>
          ))}
        </div>

        {weeks.map((week, wi) => {
          const bars = layOutWeek(week, data?.tasks ?? [])
          const lanes = bars.reduce((n, b) => Math.max(n, b.lane + 1), 0)
          const turns = (onCall?.schedule.teams.length ?? 0) * 22
          return (
            <div
              key={wi}
              className={cn(
                "relative",
                wi < weeks.length - 1 && "border-b border-border"
              )}
            >
              <div className="grid grid-cols-7">
                {week.map((day, di) => {
                  const key = iso(day)
                  const outside = day.getMonth() !== month
                  const isToday = key === today
                  return (
                    <DroppableCell
                      key={key}
                      id={key}
                      droppable={!!(onMoveTask || onMoveMilestone)}
                      onClick={onPickDay ? () => onPickDay(key) : undefined}
                      className={cn(
                        "relative flex flex-col items-start border-r border-border p-1 text-left last:border-r-0",
                        tall ? "min-h-96" : "min-h-28",
                        outside && "bg-muted/20",
                        onPickDay && "hover:bg-accent/40"
                      )}
                    >
                      <span
                        className={cn(
                          "num inline-flex size-5 items-center justify-center rounded-full text-[11px]",
                          outside
                            ? "text-muted-foreground/60"
                            : "text-muted-foreground",
                          isToday &&
                            "bg-primary font-medium text-primary-foreground"
                        )}
                      >
                        {day.getDate()}
                      </span>
                      {/* The ISO week number, marked on the week's first day -
                          keyed off the row's Thursday so year boundaries
                          (W52/W1) resolve correctly. */}
                      {di === 0 && (
                        <span className="num absolute top-1.5 right-1.5 text-[9px] leading-none text-muted-foreground/60">
                          W{isoWeek(week[3])}
                        </span>
                      )}
                      {/* Reserve the rows the bars are drawn on, so a day's own
                        entries start below them instead of underneath. */}
                      <span
                        aria-hidden
                        style={{ height: turns + lanes * 22 }}
                      />
                      <span className="mt-0.5 w-full space-y-0.5">
                        {(byDay.events.get(key) ?? []).map((e) => (
                          <Tooltip key={e.key}>
                            <TooltipTrigger asChild>
                              <span
                                className={cn(
                                  "flex cursor-default items-center gap-1 truncate text-[11px]",
                                  e.kind === "outage"
                                    ? "text-red-600 dark:text-red-400"
                                    : e.kind === "maintenance"
                                      ? "text-amber-600 dark:text-amber-400"
                                      : "text-muted-foreground",
                                  !e.is_open && "opacity-50"
                                )}
                              >
                                {e.kind === "outage" ? (
                                  <Zap className="h-3 w-3 shrink-0" />
                                ) : e.kind === "maintenance" ? (
                                  <Wrench className="h-3 w-3 shrink-0" />
                                ) : (
                                  <GitMerge className="h-3 w-3 shrink-0 text-primary" />
                                )}
                                {e.kind === "change_set" ? (
                                  <Link
                                    {...changeLink(e)}
                                    className="truncate hover:text-foreground"
                                    // The day behind it opens on a click too.
                                    onClick={(ev) => ev.stopPropagation()}
                                  >
                                    {!e.approved && "Not approved: "}
                                    {e.name}
                                  </Link>
                                ) : (
                                  <span className="truncate">{e.name}</span>
                                )}
                              </span>
                            </TooltipTrigger>
                            <TooltipContent
                              side="top"
                              variant="panel"
                              className="max-w-xs flex-col items-start gap-0.5 text-[11px]"
                            >
                              <EventTip event={e} />
                            </TooltipContent>
                          </Tooltip>
                        ))}
                        {(byDay.milestones.get(key) ?? []).map((m) => (
                          <Tooltip key={m.id}>
                            <TooltipTrigger asChild>
                              <DraggableChip
                                id={`milestone|${m.id}`}
                                data={{ milestone: m }}
                                enabled={!!onMoveMilestone}
                              >
                                <Flag className="h-3 w-3 shrink-0 text-muted-foreground" />
                                <ColorBadge
                                  name={m.name}
                                  color={m.color || undefined}
                                />
                              </DraggableChip>
                            </TooltipTrigger>
                            <TooltipContent
                              side="top"
                              variant="panel"
                              className="max-w-xs flex-col items-start gap-0.5 text-[11px]"
                            >
                              <p className="font-medium">Milestone: {m.name}</p>
                              <p className="text-muted-foreground">
                                {m.board_name} - tasks roll up to this target.
                              </p>
                            </TooltipContent>
                          </Tooltip>
                        ))}
                        {(byDay.changes.get(key) ?? []).map((c) => (
                          <Tooltip key={c.id}>
                            <TooltipTrigger asChild>
                              <span className="flex cursor-default items-center gap-1 truncate text-[11px] text-muted-foreground">
                                <CalendarClock className="h-3 w-3 shrink-0 text-primary" />
                                <span className="truncate">
                                  {c.title || c.fields.join(", ") || "Change"}
                                </span>
                              </span>
                            </TooltipTrigger>
                            <TooltipContent
                              side="top"
                              variant="panel"
                              className="max-w-xs flex-col items-start gap-0.5 text-[11px]"
                            >
                              <p className="font-medium">
                                Planned change -{" "}
                                {c.fields.join(", ") || "fields"}
                              </p>
                              <p className="text-muted-foreground">
                                {c.task
                                  ? `On task “${c.task_title}”.`
                                  : c.title}
                              </p>
                            </TooltipContent>
                          </Tooltip>
                        ))}
                        {(byDay.deliveries.get(key) ?? []).map((d) => (
                          <Link
                            key={d.id}
                            to="/deliveries/$id"
                            params={{ id: d.id }}
                            className="flex items-center gap-1 truncate text-[11px] text-muted-foreground hover:text-foreground"
                          >
                            <Truck className="h-3 w-3 shrink-0" />
                            <span className="truncate">
                              {d.title} · {d.to_name}
                            </span>
                          </Link>
                        ))}
                      </span>
                    </DroppableCell>
                  )
                })}
              </div>

              {onCall && (
                <div className="pointer-events-none absolute inset-x-0 top-7">
                  <OnCallLanes from={iso(week[0])} named {...onCall} />
                </div>
              )}

              {/* Bars live in their own grid layered over the week: a span has to
                cross day boundaries, which a single cell's content cannot. */}
              <div
                className="pointer-events-none absolute inset-x-0 grid auto-rows-[22px] grid-cols-7"
                style={{ top: 28 + turns }}
              >
                {bars.map((bar) => (
                  <Tooltip key={`${bar.task.id}|${wi}`}>
                    <TooltipTrigger asChild>
                      <TaskBar
                        bar={bar}
                        draggable={!!onMoveTask}
                        weekIndex={wi}
                      />
                    </TooltipTrigger>
                    <TooltipContent
                      side="top"
                      variant="panel"
                      className="max-w-xs flex-col items-start gap-0.5 text-[11px]"
                    >
                      <p className="font-medium">{bar.task.title}</p>
                      <p className="text-muted-foreground">
                        {bar.task.board_name} · {bar.task.status_name}
                        {bar.task.assignees.length
                          ? ` · ${bar.task.assignees.join(", ")}`
                          : ""}
                      </p>
                      <p className="text-muted-foreground">
                        {bar.task.start_date ?? "-"} →{" "}
                        {bar.task.due_date ?? "-"}
                      </p>
                    </TooltipContent>
                  </Tooltip>
                ))}
              </div>
            </div>
          )
        })}
      </div>
    </DndContext>
  )
}

const EVENT_LABEL: Record<PlanningCalendarEvent["kind"], string> = {
  outage: "Outage",
  maintenance: "Maintenance",
  change_set: "Change set",
}

function EventTip({ event }: { event: PlanningCalendarEvent }) {
  const { formatSpan } = useDateFormat()
  const when =
    formatSpan(event.starts_at, event.ends_at) +
    (event.ends_at
      ? ""
      : event.etr
        ? ` · ETR ${formatSpan(event.etr)}`
        : " · open-ended")
  return (
    <>
      <p className="font-medium">
        {EVENT_LABEL[event.kind]}: {event.name}
      </p>
      <p className="text-muted-foreground">
        {event.kind !== "change_set" &&
          `${event.provider_name || "Internal"} · `}
        {[event.status_name, ...(event.sites ?? [])].join(" · ")}
        {event.impact_count
          ? ` · ${event.impact_count} object${event.impact_count === 1 ? "" : "s"} impacted`
          : ""}
      </p>
      <p className="text-muted-foreground">{when}</p>
    </>
  )
}

/** A day cell that accepts dropped bars/chips. Renders as the plain cell
 *  button when dragging is off, so month browsing stays untouched. */
function DroppableCell({
  id,
  droppable,
  onClick,
  className,
  children,
}: {
  id: string
  droppable: boolean
  onClick?: () => void
  className?: string
  children: React.ReactNode
}) {
  const { setNodeRef, isOver } = useDroppable({ id, disabled: !droppable })
  return (
    <button
      ref={setNodeRef}
      type="button"
      onClick={onClick}
      disabled={!onClick}
      className={cn(className, droppable && isOver && "bg-accent/60")}
    >
      {children}
    </button>
  )
}

/** A one-day chip (milestone) that can be dragged onto another day. */
function DraggableChip({
  id,
  data,
  enabled,
  children,
}: {
  id: string
  data: Record<string, unknown>
  enabled: boolean
  children: React.ReactNode
}) {
  const drag = useDraggable({ id, data, disabled: !enabled })
  return (
    <span
      ref={drag.setNodeRef}
      {...drag.attributes}
      {...drag.listeners}
      style={
        drag.transform
          ? {
              transform: `translate(${drag.transform.x}px, ${drag.transform.y}px)`,
              zIndex: 30,
              position: "relative",
            }
          : undefined
      }
      className={cn(
        "flex items-center gap-1 truncate text-[11px]",
        enabled ? "cursor-grab touch-none" : "cursor-default",
        drag.isDragging && "opacity-70"
      )}
    >
      {children}
    </span>
  )
}

/** One task bar in the overlay grid - a link, and (with change rights) a
 *  draggable: drop it on a day and the whole span shifts there. */
function TaskBar({
  bar,
  draggable,
  weekIndex,
}: {
  bar: Bar
  draggable: boolean
  weekIndex: number
}) {
  const drag = useDraggable({
    // A long task renders once per week it crosses; each rendering needs its
    // own drag identity or dnd-kit sees duplicate ids.
    id: `task|${bar.task.id}|${weekIndex}`,
    data: { task: bar.task },
    disabled: !draggable,
  })
  return (
    <Link
      ref={drag.setNodeRef}
      {...drag.attributes}
      {...drag.listeners}
      to="/planning/$boardId/tasks/$taskId"
      params={{ boardId: bar.task.board, taskId: bar.task.id }}
      style={{
        gridColumnStart: bar.from,
        gridColumnEnd: bar.to,
        gridRowStart: bar.lane + 1,
        ...(bar.task.status_color
          ? {
              backgroundColor: `${bar.task.status_color}2b`,
              borderColor: `${bar.task.status_color}80`,
            }
          : {}),
        ...(drag.transform
          ? {
              transform: `translate(${drag.transform.x}px, ${drag.transform.y}px)`,
              zIndex: 30,
            }
          : {}),
      }}
      className={cn(
        "pointer-events-auto mx-1 h-[19px] truncate rounded-[5px] border px-1.5 text-[11px] leading-[17px] hover:brightness-125",
        !bar.task.status_color && "border-border bg-muted",
        bar.continuesBefore && "ml-0 rounded-l-none border-l-0",
        bar.continuesAfter && "mr-0 rounded-r-none border-r-0",
        draggable && "touch-none",
        drag.isDragging && "opacity-70"
      )}
    >
      {bar.continuesBefore && "‹ "}
      {bar.task.title}
      {bar.continuesAfter && " ›"}
    </Link>
  )
}
