import type {
  AlertLifecycle,
  AlertSeverity,
  BusinessHours,
  MonitoringAlert,
  Tag,
  UserAvatarInfo,
} from "@/lib/api"
import { momentsOf } from "@/lib/date-input"
import { addDays, dayIn, daysBetween } from "@/lib/datetime"
import { naturalCompare } from "@/lib/natural-sort"
import { joinNights } from "@/lib/nights"
import type { Wall } from "@/lib/date-input"

// On-call schedules (#245): what `/api/oncall/` answers, and the parts of the
// pages that are only arithmetic and words.

export interface OnCallContact {
  id: string
  name: string
  phone: string
  email: string
  user_id: number | null
  /** Its account is turned off. */
  account_off?: boolean
  /** Of the account. Null: initials. */
  avatar?: UserAvatarInfo | null
}

export type OnCallState = "on" | "gap" | "off_hours"
export type OnCallReason =
  "account_off" | "no_access" | "no_email" | "away" | "nobody"
export type OnCallSource = "rotation" | "shift" | "cover" | "away_cover"

export interface OnCallNext {
  contact: OnCallContact | null
  start: string
}

/** What the reader may do about who is on call now. */
export interface OnCallMay {
  /** Set while somebody took over. `instead_of`: who the plan says. */
  cover?: { shift_id: string; instead_of: OnCallContact | null } | null
  can_take_over?: boolean
  can_give_back?: boolean
  /** Their own turn, to somebody who accepts it. */
  can_hand_over?: boolean
  /** Their own turn, in a team that lets people say they can't be on call. */
  can_step_away?: boolean
  /** Whose turn it is by the plan, while they are away. */
  away?: OnCallContact | null
}

/** A turn somebody lets go of: a question to `contact`, or time `away`. */
export interface OnCallHandOver {
  id: string
  state:
    "open" | "accepted" | "declined" | "withdrawn" | "ended" | "away" | "back"
  start: string
  end: string
  team: OnCallTeamMini
  asker: OnCallContact
  contact: OnCallContact | null
  note: string
  /** The reader is the one who is asked. */
  for_me: boolean
}

/** Who gets the alerts while somebody is away. */
export interface OnCallInstead {
  contact: OnCallContact | null
  role: "standby" | "fallback" | "cover"
  problem: "" | "account_off" | "no_access" | "no_email" | "away"
  start: string
  end: string
}

/** The reader's own turn, and what can be done with it. */
export interface OnCallMyTurn {
  start: string
  end: string
  /** The other person has to accept first. */
  asks: boolean
  waiting_for: OnCallContact | null
  /** `problem`: why they can't take it. */
  people: (OnCallContact & { problem: string })[]
  can_step_away: boolean
  instead: OnCallInstead[]
}

/** "The standby", after the name. */
export function alertsGoTo(role: OnCallInstead["role"]): string {
  return { standby: "standby", fallback: "fallback", cover: "covers" }[role]
}

/** Who gets the alerts of a gap. More than one when it changes before the end. */
export interface OnCallAlertsTo {
  contact: OnCallContact
  role: "standby" | "fallback"
  /** Why they can't be reached either. */
  problem: "" | OnCallReason
  start: string
  end: string
}

/** "The standby, Bo": one line for each who gets the alerts of a gap. */
export function alertsToLines(
  rows: OnCallAlertsTo[] | undefined,
  when: (iso: string) => string
): string[] {
  return (rows ?? []).map((r, i) => {
    const who = `The ${r.role}, ${r.contact.name}`
    const why = r.problem ? ` (${reasonText(r.problem).toLowerCase()})` : ""
    return `${who}${why}${i > 0 ? `, from ${when(r.start)}` : ""}`
  })
}

/** What to say when they won't hear of an alert either. */
export function cantReach(r: OnCallInstead): string | null {
  const who = r.contact?.name ?? "The fallback"
  switch (r.problem) {
    case "":
      return null
    case "away":
      return `${who} is away too. Nobody may see the alerts in time.`
    case "no_email":
      return `${who} has no email address. Nobody gets the alerts.`
    case "account_off":
      return `The account of ${who} is turned off. Nobody gets the alerts.`
    case "no_access":
      return `The account of ${who} may not open this tenant. Nobody gets the alerts.`
  }
}

/** A place in a rotation, with who is asked when they don't acknowledge. */
export interface OnCallMember extends OnCallContact {
  standby?: OnCallContact | null
}

export interface OnCallRotation {
  id: string
  team_id: string
  /** Rotations with the same name follow each other; others count beside it. */
  name?: string
  /** When it counts. Empty: always. */
  hours?: BusinessHours
  /** The day of the first handover, `YYYY-MM-DD`. */
  starts_on: string
  /** "08:00", on the clock of the team's zone. */
  handover_time: string
  turn_days: number
  members: OnCallMember[]
}

export interface OnCallTeam {
  id: string
  numid?: number | null
  name: string
  color: string
  description: string
  site: { id: string; name: string } | null
  /** Empty: the tenant's. */
  timezone: string
  /** The zone that counts, when the server says it. */
  effective_timezone?: string
  fallback: OnCallContact
  /** Empty: always. */
  hours: BusinessHours
  outside_hours: "wait" | "fallback"
  step_minutes: number
  /** Mails the person whose turn begins. */
  handover_mail?: boolean
  before_mail?: boolean
  end_mail?: boolean
  /** Mails about turns only in the working hours of the person. */
  workday_mails?: boolean
  /** People can say themselves that they can't be on call. */
  self_away?: boolean
  holiday_calendar?: { id: string; name: string } | null
  /** Null: the next in the rotation. */
  second: OnCallContact | null
  /** Straight to the fallback, without a second. */
  skip_second?: boolean
  rotations: OnCallRotation[]
  now:
    | (OnCallMay & {
        state: OnCallState
        contact: OnCallContact | null
        standby?: OnCallContact | null
        start: string | null
        end: string | null
        reason: OnCallReason | null
        rotation?: string
        next: OnCallNext | null
      })
    | null
  tags?: Tag[]
  custom_fields?: Record<string, unknown>
  created_at?: string
  updated_at?: string
}

export interface OnCallShift {
  id: string
  team_id: string
  contact: OnCallContact
  start: string
  end: string
  is_cover: boolean
  note: string
}

export interface OnCallAbsence {
  id: string
  contact: OnCallContact
  start: string
  end: string
  cover: OnCallContact | null
  /** Null: away in every team. */
  team?: OnCallTeamMini | null
  /** Without a cover only the standby, never the next in the rotation. */
  skip_next?: boolean
  note: string
}

export interface OnCallTeamMini {
  id: string
  name: string
  color: string
}

export interface OnCallSpan {
  team_id: string
  state: OnCallState
  contact: OnCallContact | null
  start: string
  end: string
  source: OnCallSource | null
  reason: OnCallReason | null
  shift_id: string | null
  instead_of: OnCallContact | null
  rotation?: string
  /** Of a gap that isn't over. */
  alerts_to?: OnCallAlertsTo[]
}

export interface OnCallHoliday {
  date: string
  name: string
  team_ids: string[]
}

export interface OnCallSchedule {
  teams: (OnCallTeamMini & {
    timezone: string
    self_away?: boolean
    fallback?: OnCallContact
  })[]
  spans: OnCallSpan[]
  holidays?: OnCallHoliday[]
}

export interface OnCallGap {
  team: OnCallTeamMini
  start: string
  end: string
  reason: OnCallReason
  contact: OnCallContact | null
  fallback: OnCallContact
  /** Why the fallback can't be reached either. */
  fallback_reason?: OnCallReason | null
  alerts_to?: OnCallAlertsTo[]
}

export interface OnCallNowTeam extends OnCallTeamMini, OnCallMay {
  state: OnCallState
  contact: OnCallContact | null
  standby?: OnCallContact | null
  start: string | null
  end: string | null
  reason: OnCallReason | null
  /** Outside the hours, and alerts go to the fallback. */
  uses_fallback: boolean
  /** Nobody can be reached who is on call, and alerts go to the standby. */
  uses_standby?: boolean
  fallback: OnCallContact
  /** The rotation that counts now, of a team with several. */
  rotation?: string
  next: OnCallNext | null
}

/** Without teams it is about all of them. */
export interface OnCallMailProblem {
  code:
    "no_server" | "server_failing" | "no_channel" | "no_fallback" | "no_address"
  teams: OnCallTeamMini[]
}

export interface OnCallNow {
  enabled: boolean
  hide_when_empty: boolean
  active: boolean
  teams: OnCallNowTeam[]
  mail_ready?: boolean
  /** What keeps alerts from people. */
  mail_problems?: OnCallMailProblem[]
  /** What is open for the teams the reader is in, up to 100 of each. Null when
   * they are in none. */
  open_work?: { problems: number; alerts: number } | null
}

/** What the tab Work has for the reader. */
export interface OnCallWork {
  sees: { problems: boolean; alerts: boolean }
  teams: (OnCallTeamMini & { mine: boolean })[]
  problems: number
  alerts: number
}

/** An open alert, with its teams and what its address belongs to. */
export type OnCallWorkAlert = MonitoringAlert & {
  teams: OnCallTeamMini[]
  /** Null for a loose address, and for an object the reader may not view. */
  object: {
    object_type: "device" | "virtualmachine"
    id: string
    name: string
  } | null
}

/** "2 open problems, 1 open alert". Empty when there is nothing. */
export function openWorkText(
  work: { problems: number; alerts: number } | null | undefined
): string {
  const some = (n: number, one: string) =>
    n === 0 ? [] : [`${n >= 100 ? "99+" : n} open ${one}${n === 1 ? "" : "s"}`]
  return [
    ...some(work?.problems ?? 0, "problem"),
    ...some(work?.alerts ?? 0, "alert"),
  ].join(", ")
}

/** One mail to somebody on call. */
export interface OnCallDelivery {
  id: string
  /** Null for a turn, a test, a root cause and a reported problem. */
  alert: OnCallAlert | null
  root_cause?: { id: string; name: string } | null
  /** One a user reported. */
  problem?: { id: string; number: string; object: string } | null
  team: OnCallTeamMini | null
  contact: { id: string | null; name: string; avatar?: UserAvatarInfo | null }
  address: string
  /** Null when it isn't one of the steps. */
  step: number | null
  reason:
    | "on_call"
    | "standby"
    | "second"
    | "fallback"
    | "gap"
    | "before"
    | "handover"
    | "ended"
    | "changed"
    | "asked"
    | "answered"
    | "given"
    | "away"
    | "back"
    | "test"
    | "root_cause"
    | "resolved"
  /** "sending": not sent yet, or tried again; `error` then says why. */
  status: "sending" | "sent" | "failed" | "skipped"
  /** Why it failed or was skipped. */
  error: string
  created_at: string
  sent_at: string | null
}

export interface OnCallAlert {
  id: string
  /** "HTTPS is down". */
  title: string
  severity: AlertSeverity
  status: AlertLifecycle
  target: string
}

/** An alert that mails went out for. */
export interface OnCallHistoryAlert extends OnCallAlert {
  state: "open" | "acknowledged" | "resolved"
  teams: OnCallTeamMini[]
  opened_at: string
  acknowledged_at: string | null
  acknowledged_by: string | null
  minutes_to_ack: number | null
  /** Mails its steps sent. */
  steps: number
  last_contact: { id: string | null; name: string } | null
}

export interface OnCallTestAnswer {
  contact: { id: string | null; name: string } | null
  address: string
  status: OnCallDelivery["status"]
  error: string
}

/** Why an alert would not go to somebody now. One that `blocks` keeps every
 * alert away until it is fixed. */
export interface OnCallReachReason {
  code:
    | "no_server"
    | "no_channel"
    | "account_off"
    | "no_access"
    | "no_email"
    | "away"
    | "off_hours"
    | "not_now"
  blocks: boolean
  /** The end of the time away or of the closed hours, or the next turn. */
  until: string | null
}

/** Somebody of a team, as its alerts see them. */
export interface OnCallReach extends OnCallContact {
  /** Their part in an alert that opens now; "first" gets it at once. */
  role: "first" | "standby" | "second" | "fallback" | ""
  reasons: OnCallReachReason[]
}

// ─── Words ──────────────────────────────────────────────────────────────

const REASONS: Record<OnCallReason, string> = {
  account_off: "Account turned off",
  no_access: "No access to this tenant",
  no_email: "No email",
  away: "Away",
  nobody: "Nobody planned",
}

export function reasonText(reason: OnCallReason | null): string {
  return reason ? REASONS[reason] : ""
}

const MAIL_REASONS: Record<OnCallDelivery["reason"], string> = {
  on_call: "On call",
  standby: "Standby",
  second: "Next in line",
  fallback: "Fallback",
  gap: "Nobody on call",
  before: "Day before",
  handover: "Handover",
  ended: "End of turn",
  changed: "Take-over",
  asked: "Hand-over: question",
  answered: "Hand-over: answer",
  given: "Hand-over",
  away: "Away",
  back: "Back",
  test: "Test",
  root_cause: "Root cause",
  resolved: "Resolved",
}

/** Why this person got the mail. */
export function mailReasonText(reason: OnCallDelivery["reason"]): string {
  return MAIL_REASONS[reason]
}

const ROLES: Record<OnCallReach["role"], string> = {
  first: "",
  standby: " On standby: gets an alert that nobody acknowledged.",
  second: " Next in line: gets an alert that nobody acknowledged.",
  fallback: " The fallback: gets an alert that nobody acknowledged.",
  "": "",
}

export function reachText(
  { code, until }: OnCallReachReason,
  role: OnCallReach["role"],
  when: (iso: string) => string
): string {
  switch (code) {
    case "no_server":
      return "Email is not set up in the settings."
    case "no_channel":
      return "No email channel sends to this team."
    case "account_off":
      return "The Danbyte account is turned off."
    case "no_access":
      return "The Danbyte account may not open this tenant."
    case "no_email":
      return "The contact has no email address."
    case "away":
      return until ? `Away until ${when(until)}.` : "Away."
    case "off_hours":
      return until
        ? `Outside the hours of the team until ${when(until)}.`
        : "Outside the hours of the team."
    case "not_now":
      return `Not on call now.${until ? ` Next turn: ${when(until)}.` : ""}${ROLES[role]}`
  }
}

/** A test only needs an address and a mail server. */
export function testCanGo({ reasons }: Pick<OnCallReach, "reasons">): boolean {
  return !reasons.some((r) => r.blocks && r.code !== "no_channel")
}

/** Which mails about turns a team sends: "Day before, start". */
export function turnMailsText(
  t: Pick<
    OnCallTeam,
    "before_mail" | "handover_mail" | "end_mail" | "workday_mails"
  >
): string {
  const on = [
    t.before_mail && "day before",
    t.handover_mail && "start",
    t.end_mail && "end",
  ].filter(Boolean)
  if (!on.length) return "Off"
  const text = on.join(", ")
  return (
    text[0].toUpperCase() +
    text.slice(1) +
    (t.workday_mails ? ", in working hours" : "")
  )
}

/** Finds an alert in the list of alerts. Its target is the address or
 * "host:port (name)", then the device. */
export function alertSearch(a: Pick<OnCallAlert, "target" | "status">) {
  const where = a.target.split(/[ ,]/)[0]
  // More than one colon is an IPv6 address, not a port.
  const q = where.split(":").length === 2 ? where.split(":")[0] : where
  return { q, state: a.status }
}

/** "4 min", "1 h 20 min", "2 d 3 h". */
export function minutesText(minutes: number): string {
  const m = Math.max(0, Math.round(minutes))
  const parts: [number, string][] =
    m < 60
      ? [[m, "min"]]
      : m < 24 * 60
        ? [
            [Math.floor(m / 60), "h"],
            [m % 60, "min"],
          ]
        : [
            [Math.floor(m / (24 * 60)), "d"],
            [Math.floor((m % (24 * 60)) / 60), "h"],
          ]
  return parts
    .filter(([n], i) => i === 0 || n > 0)
    .map(([n, unit]) => `${n} ${unit}`)
    .join(" ")
}

/** "Cover for Jonas Keller", "Rotation Night", "Shift". */
export function sourceText(
  span: Pick<OnCallSpan, "source" | "instead_of" | "rotation">
): string {
  if (span.source === "rotation")
    return `Rotation ${span.rotation ?? ""}`.trim()
  if (span.source === "shift") return "Shift"
  if (!span.source) return ""
  return span.instead_of ? `Cover for ${span.instead_of.name}` : "Cover"
}

/** "Every day", "Every week", "Every 10 days". */
export function turnText(days: number): string {
  if (days === 1) return "Every day"
  if (days === 7) return "Every week"
  return days % 7 === 0 ? `Every ${days / 7} weeks` : `Every ${days} days`
}

export const WEEKDAY_NAMES = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
]

/** 0 for Monday. */
export function weekdayOf(day: string): number {
  return (new Date(`${day}T00:00:00Z`).getUTCDay() + 6) % 7
}

/** "Mon-Fri 08:00-17:00, Sat 09:00-12:00"; "Always" without hours. */
export function hoursText(hours: BusinessHours): string {
  const shown = joinNights(hours)
  const runs: { from: number; to: number; spans: string }[] = []
  for (let day = 0; day < 7; day++) {
    if (!Object.hasOwn(shown, String(day))) continue
    const spans = shown[String(day)].map((s) => s.join("-")).join(" and ")
    const last = runs.at(-1)
    if (last && last.to === day - 1 && last.spans === spans) last.to = day
    else runs.push({ from: day, to: day, spans })
  }
  const short = (d: number) => WEEKDAY_NAMES[d].slice(0, 3)
  return (
    runs
      .map(
        (r) =>
          `${short(r.from)}${r.to > r.from ? `-${short(r.to)}` : ""} ${r.spans}`
      )
      .join(", ") || "Always"
  )
}

// ─── Who is on call now ─────────────────────────────────────────────────

export type BadgeState = "active" | "nobody" | "off_hours"

/** What the badge in the top bar says; null when it is not shown. */
export function badgeState(now: OnCallNow | undefined): BadgeState | null {
  if (!now?.enabled || now.teams.length === 0) return null
  if (now.active) return "active"
  if (now.hide_when_empty) return null
  return now.teams.some((t) => t.state === "gap") ? "nobody" : "off_hours"
}

const ORDER: Record<OnCallState, number> = { gap: 0, on: 1, off_hours: 2 }

/** Teams with nobody on call first, those outside their hours last. */
export function sortNow(teams: readonly OnCallNowTeam[]): OnCallNowTeam[] {
  return [...teams].sort(
    (a, b) => ORDER[a.state] - ORDER[b.state] || naturalCompare(a.name, b.name)
  )
}

/** Who to call for a team now: the person on call, or the standby or fallback
 * when there is nobody. Null while alerts wait for the hours to start. */
export function reachNow(
  t: Pick<
    OnCallNowTeam,
    | "state"
    | "contact"
    | "fallback"
    | "uses_fallback"
    | "standby"
    | "uses_standby"
  >
): OnCallContact | null {
  if (t.state === "on") return t.contact
  if (t.uses_standby && t.standby) return t.standby
  return t.state === "gap" || t.uses_fallback ? t.fallback : null
}

const MINUTE = 60_000

/** When to ask again, in ms: at the next handover, and once a minute. */
export function refreshIn(
  now: { teams: readonly { end: string | null }[] } | undefined,
  at: number
): number {
  const ends = (now?.teams ?? [])
    .map((t) => (t.end ? Date.parse(t.end) - at : NaN))
    .filter((ms) => ms > 0)
  // A second late, so that the server is past it too.
  return Math.min(MINUTE, ...ends.map((ms) => ms + 1000))
}

// ─── Shifts ─────────────────────────────────────────────────────────────

/** What the shift form starts from. */
export interface ShiftDraft {
  /** Set: an existing shift. */
  id?: string
  team_id: string | null
  contact_id: string | null
  start: string
  end: string
  is_cover: boolean
  note: string
}

/** From now on when it has begun already. */
function fromNowOn(start: string, now: number): string {
  const floor = Math.floor(now / MINUTE) * MINUTE
  return Date.parse(start) < floor ? new Date(floor).toISOString() : start
}

/** The shift that fills a gap. One that somebody was planned for is a cover,
 * or it would not go before that person's own shift. */
export function gapDraft(gap: OnCallGap, now: number): ShiftDraft {
  return {
    team_id: gap.team.id,
    contact_id: null,
    start: fromNowOn(gap.start, now),
    end: gap.end,
    is_cover: gap.reason !== "nobody",
    note: "",
  }
}

/** The shift that covers a turn. */
export function coverDraft(span: OnCallSpan, now: number): ShiftDraft {
  return {
    team_id: span.team_id,
    contact_id: null,
    start: fromNowOn(span.start, now),
    end: span.end,
    is_cover: true,
    note: "",
  }
}

// ─── Turns ──────────────────────────────────────────────────────────────

/** The moment a zone's clock says this: the first when it says it twice, and
 * just after when it skips it. */
export function atWall(wall: Wall, zone: string): string {
  let { date, time } = wall
  // A zone skips an hour, or once in a while a whole day.
  for (let i = 0; i <= 25 * 60; i++) {
    const at = momentsOf({ date, time }, zone).at(0)
    if (at) return at
    const next = Number(time.slice(0, 2)) * 60 + Number(time.slice(3, 5)) + 1
    if (next === 24 * 60) date = addDays(date, 1)
    const m = next % (24 * 60)
    time = `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`
  }
  return ""
}

export interface TurnRule {
  starts_on: string
  handover_time: string
  turn_days: number
}

export function turnStart(r: TurnRule, n: number, zone: string): string {
  return atWall(
    {
      date: addDays(r.starts_on, n * r.turn_days),
      time: r.handover_time.slice(0, 5),
    },
    zone
  )
}

/** The number of the turn at a moment; 0 before the first. */
function turnAt(r: TurnRule, zone: string, now: number): number {
  const days = daysBetween(r.starts_on, dayIn(now, zone))
  let n = Math.max(0, Math.floor(days / r.turn_days) - 1)
  while (Date.parse(turnStart(r, n + 1, zone)) <= now) n++
  return n
}

export interface Turn<T> {
  member: T
  start: string
  end: string
}

/** The turn at a moment and the ones after it, by the rotation alone: no
 * shifts, no time away. */
export function nextTurns<T>(
  r: TurnRule & { members: readonly T[] },
  zone: string,
  now: number,
  count: number
): Turn<T>[] {
  if (r.members.length === 0 || !(r.turn_days >= 1) || !r.starts_on) return []
  const first = turnAt(r, zone, now)
  return Array.from({ length: count }, (_, i) => ({
    member: r.members[(first + i) % r.members.length],
    start: turnStart(r, first + i, zone),
    end: turnStart(r, first + i + 1, zone),
  }))
}

/** The day of the first handover after a moment. */
export function nextHandoverDay(
  r: TurnRule,
  zone: string,
  now: number
): string {
  if (Date.parse(turnStart(r, 0, zone)) > now) return r.starts_on
  return addDays(r.starts_on, (turnAt(r, zone, now) + 1) * r.turn_days)
}

/** The day of the last handover that has been, on the days a rotation from
 * `starts_on` has them: from it on, a change counts at once. */
export function lastHandoverDay(
  r: TurnRule,
  zone: string,
  now: number
): string {
  const days = daysBetween(r.starts_on, dayIn(now, zone))
  let n = Math.floor(days / r.turn_days) + 1
  while (Date.parse(turnStart(r, n, zone)) > now) n--
  return addDays(r.starts_on, n * r.turn_days)
}

/** The day the rotation after this one, of the same name, begins. */
export function rotationEnd(
  r: OnCallRotation,
  rotations: readonly OnCallRotation[]
): string | null {
  return (
    rotations
      .filter((x) => (x.name ?? "") === (r.name ?? ""))
      .map((x) => x.starts_on)
      .filter((day) => day > r.starts_on)
      .sort()
      .at(0) ?? null
  )
}

/** The rotation a form changes: the newest, which may start later. */
export function newestRotation(
  rotations: readonly OnCallRotation[]
): OnCallRotation | null {
  return (
    [...rotations]
      .sort((a, b) => a.starts_on.localeCompare(b.starts_on))
      .at(-1) ?? null
  )
}

/** The contact of an account in the teams: in a rotation or on standby in one,
 * the person after it, or the fallback. */
export function ownContact(
  teams: readonly OnCallTeam[],
  userId: number | null
): OnCallContact | null {
  if (userId === null) return null
  const people = teams.flatMap((t) => [
    ...t.rotations.flatMap((r) =>
      r.members.flatMap((m) => [m, m.standby ?? null])
    ),
    t.second,
    t.fallback,
  ])
  return people.find((p) => p?.user_id === userId) ?? null
}

/** The team filter's value for one's own turns. */
export const ONLY_ME = "me"

/** The turns of one account, and the teams they are in. */
export function onlyOf(s: OnCallSchedule, userId: number): OnCallSchedule {
  const spans = s.spans.filter(
    (x) => x.state === "on" && x.contact?.user_id === userId
  )
  const ids = new Set(spans.map((x) => x.team_id))
  return { ...s, spans, teams: s.teams.filter((t) => ids.has(t.id)) }
}

/** The rotation that counts on a day. */
export function rotationOn(
  rotations: readonly OnCallRotation[],
  day: string
): OnCallRotation | null {
  return newestRotation(rotations.filter((r) => r.starts_on <= day))
}

/** The newest rotation of each name, by name: those that count beside each
 * other. With `day`, the ones that count on it. */
export function rotationLines(
  rotations: readonly OnCallRotation[],
  day?: string
): OnCallRotation[] {
  const names = [...new Set(rotations.map((r) => r.name ?? ""))]
  return names
    .sort(naturalCompare)
    .map((name) => {
      const own = rotations.filter((r) => (r.name ?? "") === name)
      return day ? rotationOn(own, day) : newestRotation(own)
    })
    .filter((r) => r !== null)
}

const WEEK = 7 * 24 * 60

const minuteOf = (t: string) =>
  Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5))
const clockAt = (m: number) =>
  `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`

/** Per minute of the week, whether it is in the hours. */
function minutesIn(hours: BusinessHours): boolean[] {
  const all = Object.values(hours).every((spans) => spans.length === 0)
  const out = Array<boolean>(WEEK).fill(all)
  for (const [day, spans] of Object.entries(hours))
    for (const [from, to] of spans)
      out.fill(
        true,
        Number(day) * 1440 + minuteOf(from),
        Number(day) * 1440 + minuteOf(to)
      )
  return out
}

function hoursWhere(test: (minute: number) => boolean): BusinessHours {
  const out: BusinessHours = {}
  for (let day = 0; day < 7; day++) {
    const spans: [string, string][] = []
    for (let m = 0; m < 1440; m++) {
      if (!test(day * 1440 + m)) continue
      const from = m
      while (m < 1440 && test(day * 1440 + m)) m++
      spans.push([clockAt(from), clockAt(m)])
    }
    if (spans.length) out[String(day)] = spans
  }
  return out
}

/** What is wrong with the hours of rotations beside each other: times nobody
 * has, and times two of them have. One that always counts fills in for the
 * others. */
export function rotationHoursProblems(
  rotations: readonly { name: string; hours: BusinessHours }[],
  team: BusinessHours
): string[] {
  if (rotations.length === 0) return []
  const open = minutesIn(team)
  const rows = rotations.map((r) => ({
    name: r.name || "the other rotation",
    always: Object.keys(r.hours).length === 0,
    minutes: minutesIn(r.hours),
  }))
  const out: string[] = []
  const gap = hoursWhere((m) => open[m] && !rows.some((r) => r.minutes[m]))
  if (Object.keys(gap).length) out.push(`Nobody is on call: ${hoursText(gap)}.`)
  rows.forEach((a, i) => {
    for (const b of rows.slice(i + 1)) {
      if (a.always !== b.always) continue
      const both = hoursWhere((m) => open[m] && a.minutes[m] && b.minutes[m])
      if (!Object.keys(both).length) continue
      const first = naturalCompare(a.name, b.name) <= 0 ? a.name : b.name
      out.push(
        `${a.name} and ${b.name} are both on call: ${hoursText(both)}. ${first} then counts.`
      )
    }
  })
  return out
}
