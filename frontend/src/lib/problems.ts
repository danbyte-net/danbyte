import type {
  AlertSeverity,
  BusinessHours,
  ChangeSetState,
  ObjectPerms,
  OnCallProgress,
  UserAvatarInfo,
} from "@/lib/api"
import type { OnCallTeamMini } from "@/lib/oncall"
import type { PartView, Piece, Suspected } from "@/lib/problem-parts"

// Report a problem: what `/api/problems/` answers, and the words of its pages.

export type ProblemKind =
  "device" | "virtualmachine" | "application" | "circuit" | "site"

export type ProblemStatus =
  "new" | "taken" | "solved" | "not_a_problem" | "duplicate"

export type Affected = "me" | "several" | "everybody"

/** "now", or the moment the hours of the rule begin. */
export type LookedAt = string

export interface Mini {
  id: string
  name: string
}

export interface ProblemPerson {
  /** Of their contact; null for an account without one. */
  id: string | null
  name: string
  avatar?: UserAvatarInfo | null
}

export interface ProblemObject {
  object_type: ProblemKind
  /** Null when the object was deleted. */
  id: string | null
  name: string
  site?: Mini | null
}

export interface PlannedWork {
  id: string
  title: string
  /** Null: the end isn't known. */
  until: string | null
}

/** An open problem as others see it: never who reported it, or the text. */
export interface KnownProblem {
  id: string
  number: string
  since: string
  state: "reported" | "taken"
  team_name: string
  public_message: string
  reports: number
  /** This user reported it. */
  mine: boolean
  /** This user has it too. */
  joined: boolean
  /** On the host an application runs on. */
  via?: { object_type: ProblemKind; id: string; name: string } | null
  /** This user may open its page. */
  can_open?: boolean
  /** The report of this user, for My reports. */
  report_id?: string | null
  /** The team asked this user something. */
  waiting?: boolean
}

/** What an object's page asks once. */
export interface ProblemsFor {
  can_report: boolean
  rule: { text: string; team: OnCallTeamMini | null } | null
  looked_at: LookedAt | Record<Affected, LookedAt> | null
  problems: KnownProblem[]
  maintenance: PlannedWork[]
  known_down_since: string | null
}

/** The objects of a list with an open problem. */
export interface OpenProblems {
  ids: Record<
    string,
    { state: "reported" | "taken"; since: string; count: number }
  >
}

export interface ReportAnswer {
  id: string
  number: string
  joined: boolean
  looked_at: LookedAt
}

export interface Problem {
  id: string
  number: string
  object: ProblemObject
  rule: Mini | null
  team: OnCallTeamMini | null
  status: ProblemStatus
  affected: Affected
  /** The first report's text, cut short. */
  text?: string
  reports: number
  created_at: string
  taken_by: ProblemPerson | null
  taken_at: string | null
  solved_at: string | null
  solved_text: string
  public_message: string
  looked_at: LookedAt | null
  oncall?: OnCallProgress | null
  can?: Partial<Record<ProblemAction, boolean>>
}

export interface ProblemReport {
  id: string
  reporter: ProblemPerson
  text: string
  affected: Affected
  since: string | null
  created_at: string
  mine?: boolean
  /** Another one than the problem's, after a merge. */
  object?: { object_type: ProblemKind; name: string }
  /** The reporter said that it works again. */
  works_at?: string | null
}

export type ProblemEventKind =
  | "reported"
  | "joined"
  | "raised"
  | "taken"
  | "handed_over"
  | "asked"
  | "answered"
  | "note"
  | "message"
  | "solved"
  | "not_a_problem"
  | "merged"
  | "reopened"
  | "works"
  | "mailed"
  | "suspected"
  | "not_suspected"
  | "at_fault"
  | "set_made"
  | "set_linked"
  | "set_unlinked"
  | "set_merged"
  | "set_undone"

export interface ProblemEvent {
  id: string
  at: string
  kind: ProblemEventKind
  person: ProblemPerson | null
  text: string
  /** The same with the parts apart, when it names some. */
  pieces?: Piece[]
  /** The change set it is about; null when the reader can't open it. */
  change_set?: Mini | null
  team_only: boolean
  /** Of one report; null is about all of them. */
  report_id?: string | null
  /** The reader did it. */
  mine?: boolean
}

/** What Danbyte knows about the object. A key that isn't there is something
 * the reader may not see. */
export interface ProblemFacts {
  address?: string
  type?: string
  serial?: string
  site?: Mini | null
  rack?: Mini | null
  alerts?: {
    id: string
    title: string
    severity: AlertSeverity
    target: string
    opened_at: string
  }[]
  changes?: {
    id: string
    at: string
    user: string
    action: string
    summary: string
  }[]
  maintenance?: PlannedWork[]
  support?: {
    contract: { id: string; name: string; number?: string } | null
    until: string | null
    state?: string
  } | null
}

export type ProblemAction =
  | "take"
  | "hand_over"
  | "ask"
  | "note"
  | "message"
  | "solve"
  | "merge"
  | "reopen"
  | "suspect"
  | "not_suspected"
  | "at_fault"
  | "make_set"
  | "link_set"
  | "unlink_set"

export interface ProblemSet {
  id: string
  name: string
  state: ChangeSetState
  state_label: string
  /** How many changes it holds. */
  changes: number
  /** It is open, and the reader has the right to merge sets. */
  can_merge: boolean
}

export interface ProblemDetail extends Problem {
  reported: ProblemReport[]
  events: ProblemEvent[]
  facts: ProblemFacts
  /** The named parts the reader can open, by id. */
  parts: Record<string, PartView>
  suspected: Suspected
  change_sets: {
    sets: ProblemSet[]
    /** How many more the reader can't open. */
    hidden: number
    make: boolean
    link: boolean
    /** The set that went live: did that solve it? */
    ask: string | null
  }
  /** The problem a duplicate was merged into. */
  merged_into?: { id: string; number: string } | null
  can: Partial<Record<ProblemAction, boolean>>
}

/** A report of the reader, with the talk with the team. */
export interface MyReport {
  id: string
  /** Null for somebody who may not open the problem. */
  problem_id: string | null
  number: string
  object: ProblemObject
  text: string
  affected: Affected
  created_at: string
  status: ProblemStatus
  team_name: string
  public_message: string
  solved_at: string | null
  solved_text: string
  talk: {
    id: string
    at: string
    from: "me" | "team"
    name: string
    text: string
  }[]
  /** The team asked something and waits for the answer. */
  waiting: boolean
  can: { reply?: boolean; works?: boolean; reopen?: boolean }
}

/** The tabs this user has, and the teams a problem can go to. */
export interface ProblemAccess {
  problems: boolean
  rules: boolean
  settings: boolean
  teams: OnCallTeamMini[]
}

export interface RulePick {
  object_type: ProblemKind
  object_id: string
  name: string
  exclude: boolean
}

export type RuleNight = "everybody" | "always" | "never"

export interface ProblemRule {
  id: string
  name: string
  enabled: boolean
  position: number
  team: OnCallTeamMini | null
  object_types: ProblemKind[]
  sites: Mini[]
  roles: (Mini & { color?: string | null })[]
  device_types: Mini[]
  manufacturers: Mini[]
  tags: { id: string; name: string; color?: string }[]
  picks: RulePick[]
  text: string
  night: RuleNight
  /** Empty: always. */
  hours: BusinessHours
  /** Empty: as the tenant. */
  visible: "" | "all" | "some"
  visible_groups: { id: number; name: string }[]
  owning_site?: Mini | null
  /** Why a report reaches nobody. */
  problem: "" | "team_empty" | "mail_off" | "limit_gone" | "never_open"
  permissions?: ObjectPerms
}

export interface RulePreview {
  count: number
  by_type: Partial<Record<ProblemKind, number>>
  first: { object_type: ProblemKind; id: string; name: string }[]
  taken_by_earlier: number
}

export interface UncoveredObject {
  object_type: ProblemKind
  id: string
  name: string
  site: Mini | null
}

export interface ProblemSettings {
  visible: "all" | "some"
  visible_groups: { id: number; name: string }[]
  /** Null: for good. */
  keep_closed_months: number | null
}

// ─── The kinds of objects ───────────────────────────────────────────────

export type RuleField =
  "site_ids" | "role_ids" | "device_type_ids" | "manufacturer_ids" | "tag_ids"

/** One line per kind: its words, its page and what a rule can match it by. */
export const KINDS = [
  {
    kind: "device",
    one: "Device",
    many: "Devices",
    to: "/devices/$id",
    fields: [
      "site_ids",
      "role_ids",
      "device_type_ids",
      "manufacturer_ids",
      "tag_ids",
    ],
  },
  {
    kind: "virtualmachine",
    one: "Virtual machine",
    many: "Virtual machines",
    to: "/virtual-machines/$id",
    fields: ["site_ids", "role_ids", "tag_ids"],
  },
  {
    kind: "application",
    one: "Application",
    many: "Applications",
    to: "/applications/$id",
    fields: ["manufacturer_ids", "tag_ids"],
  },
  {
    kind: "circuit",
    one: "Circuit",
    many: "Circuits",
    to: "/circuits/$id",
    fields: ["site_ids", "tag_ids"],
  },
  {
    kind: "site",
    one: "Site",
    many: "Sites",
    to: "/sites/$id",
    fields: ["site_ids", "tag_ids"],
  },
] as const satisfies readonly {
  kind: ProblemKind
  one: string
  many: string
  to: string
  fields: readonly RuleField[]
}[]

export const kindOf = (kind: ProblemKind) =>
  KINDS.find((k) => k.kind === kind) ?? KINDS[0]

/** "1 device", "12 virtual machines". */
export const countOf = (kind: ProblemKind, n: number) => {
  const k = kindOf(kind)
  return `${n} ${(n === 1 ? k.one : k.many).toLowerCase()}`
}

/** `api.device` → `device`, for the kinds a problem can be about. */
export function problemKind(
  objectType: string | undefined
): ProblemKind | null {
  const slug = objectType?.startsWith("api.") ? objectType.slice(4) : ""
  return KINDS.find((k) => k.kind === slug)?.kind ?? null
}

/** The fields every chosen kind has: with another one the rule could never
 * match one of them. */
export function fieldsFor(kinds: readonly ProblemKind[]): RuleField[] {
  if (kinds.length === 0) return []
  const [first, ...rest] = kinds.map(
    (k) => kindOf(k).fields as readonly RuleField[]
  )
  return first.filter((f) => rest.every((fields) => fields.includes(f)))
}

// ─── Words ──────────────────────────────────────────────────────────────

export const STATUS = {
  new: { label: "New", variant: "destructive" },
  taken: { label: "Taken", variant: "info" },
  solved: { label: "Solved", variant: "success" },
  not_a_problem: { label: "Not a problem", variant: "secondary" },
  duplicate: { label: "Duplicate", variant: "secondary" },
} as const satisfies Record<ProblemStatus, unknown>

export const isOpen = (s: ProblemStatus) => s === "new" || s === "taken"

/** As the reporter chooses it. */
export const AFFECTED: { value: Affected; label: string }[] = [
  { value: "me", label: "Only me" },
  { value: "several", label: "Several people" },
  { value: "everybody", label: "Everybody" },
]

/** As the team reads it. */
export function affectedText(a: Affected): string {
  return a === "me"
    ? "One person"
    : a === "several"
      ? "Several people"
      : "Everybody"
}

export const NIGHT: { value: RuleNight; label: string }[] = [
  { value: "everybody", label: "Only when everybody is affected" },
  { value: "always", label: "Always" },
  { value: "never", label: "Never, wait for the hours" },
]

/** By kind. One the page doesn't know yet shows its own name. */
const EVENTS: Record<string, string | undefined> = {
  reported: "reported the problem",
  joined: "has it too",
  raised: "everybody is affected now",
  taken: "took it",
  handed_over: "handed it over",
  asked: "wrote to the reporter",
  answered: "answered",
  note: "wrote a note for the team",
  message: "wrote a message for everybody",
  solved: "solved it",
  not_a_problem: "closed it, not a problem",
  merged: "merged it",
  reopened: "reopened it",
  works: "says it works again",
  mailed: "got a mail",
  suspected: "suspects",
  not_suspected: "no longer suspects",
  at_fault: "said what was at fault",
  set_made: "made a change set",
  set_linked: "linked a change set",
  set_unlinked: "unlinked a change set",
  set_merged: "merged a change set",
  set_undone: "undid a change set",
}

export const eventText = (kind: string): string => EVENTS[kind] ?? kind

/** When the team looks at a report of somebody who chose `affected`. */
export function lookedAt(
  answer: ProblemsFor["looked_at"],
  affected: Affected | null
): LookedAt | null {
  if (!answer || typeof answer === "string") return answer
  return answer[affected ?? "me"]
}

const names = (rows: readonly { name: string }[]) =>
  rows.map((r) => r.name).join(", ")
/** Up to three names, else how many there are. */
const few = (rows: readonly { name: string }[]) =>
  rows.length > 3 ? `${rows.length} objects` : names(rows)

/** "Devices · Aarhus · Core switch, except sw-lab-01". */
export function ruleMatchText(r: ProblemRule): string {
  const except = r.picks.filter((p) => p.exclude)
  const match = [
    r.object_types.map((k) => kindOf(k).many).join(", "),
    names(r.sites),
    names(r.roles),
    names(r.device_types),
    names(r.manufacturers),
    names(r.tags),
  ].filter(Boolean)
  const all = [
    match.join(" · "),
    few(r.picks.filter((p) => !p.exclude)),
  ].filter(Boolean)
  return all.join(" and ") + (except.length ? `, except ${few(except)}` : "")
}

export const RULE_PROBLEM: Record<
  Exclude<ProblemRule["problem"], "">,
  string
> = {
  team_empty: "Nobody in the team",
  mail_off: "No mail server",
  limit_gone: "Filter deleted",
  never_open: "Hours never meet",
}
