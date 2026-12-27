import type { ProblemObject, ProblemStatus } from "@/lib/problems"

// Naming the parts of a problem: what `/api/problems/<id>/` answers of them,
// and how one is written in a note.

/** A named part, as this reader may read it. One they can't open is never in
 * an answer. */
export interface PartView {
  id: string
  object_type: string
  object_id: string
  /** Its kind in words: "Interface". */
  label: string
  /** The name and version it had when it was named. */
  name: string
  version: string
  /** The device it is on, when that isn't the problem's own object. */
  where: string
  url: string | null
  deleted: boolean
  status: { name: string; color: string } | null
  /** The other end of its cable. */
  connected: string
  /** What is different by now: the name, the version. */
  now: string
}

/** A text in pieces; null is a part the reader can't open. */
export type Piece = string | { part: string | null }

export interface Suspected {
  parts: { id: string; at_fault: boolean }[]
  hidden: number
}

/** One the field offers. */
export interface PartOption {
  object_type: string
  id: string
  label: string
  name: string
  version: string
  where: string
  note: string
  fact: { kind: "alert" | "changed"; at: string } | null
}

export interface PartGroup {
  title: string
  more: boolean
  parts: PartOption[]
}

export type NamedAs = "at_fault" | "reported" | "suspected" | "mentioned"

export interface ProblemBefore {
  id: string
  number: string
  status: ProblemStatus
  created_at: string
  solved_at: string | null
  solved_text: string
  object: ProblemObject
  named_as: NamedAs
  versions: string[]
  at_fault: PartView[]
  at_fault_hidden: number
}

export const NAMED_AS = {
  at_fault: { label: "At fault", variant: "destructive" },
  reported: { label: "Reported", variant: "secondary" },
  suspected: { label: "Suspected", variant: "warning" },
  mentioned: { label: "Only mentioned", variant: "outline" },
} as const satisfies Record<NamedAs, unknown>

/** The pages that list the problems an object had. */
export const BEFORE_KINDS: Record<string, string | undefined> = {
  "api.device": "device",
  "api.virtualmachine": "virtualmachine",
  "api.interface": "interface",
  "api.devicetype": "devicetype",
  "api.moduletype": "moduletype",
  "api.platform": "platform",
  "api.application": "application",
  "api.circuit": "circuit",
}

export const HIDDEN_PART = "a part you can't open"

export const partKey = (p: { object_type: string; id: string }) =>
  `${p.object_type}:${p.id}`

export const partText = (p: { where: string; name: string; version: string }) =>
  [p.where, p.name, p.version].filter(Boolean).join(" ")

// ─── In a note ──────────────────────────────────────────────────────────

/** The parts chosen while a note is written, by how they read in it. The
 * writer sees "#Eth1/1"; what is sent names the object. */
export type ChosenParts = Map<string, string>

/** How the part reads in the note; another one of the same name gets its
 * kind after it, then a number. */
export function wordsFor(p: PartOption, chosen: ChosenParts): string {
  const plain = partText(p)
  const free = (w: string) => (chosen.get(w) ?? partKey(p)) === partKey(p)
  if (free(plain)) return plain
  const kind = `${plain} ${p.label.toLowerCase()}`
  let words = kind
  for (let n = 2; !free(words); n++) words = `${kind} ${n}`
  return words
}

const escaped = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")

/** `text` with each chosen "#name" as `#[kind:id]`. "#Eth1/1" isn't found in
 * "#Eth1/10", and a "#12" nobody chose stays text. */
export function withPartIds(text: string, chosen: ChosenParts): string {
  if (!chosen.size) return text
  const names = [...chosen.keys()].sort((a, b) => b.length - a.length)
  const any = new RegExp(
    `#(${names.map(escaped).join("|")})(?![\\p{L}\\p{N}_/:-]|\\.[\\p{L}\\p{N}])`,
    "gu"
  )
  return text.replace(any, (_, name: string) => `#[${chosen.get(name)}]`)
}
