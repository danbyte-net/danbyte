import type { QueryClient } from "@tanstack/react-query"

import type { CableTypePart } from "@/lib/api"

/** A length as a person writes it: "2.00" → "2", "0.50" → "0.5". */
export function lengthText(length: string | null, unit: string): string {
  return length ? `${Number(length)} ${unit}` : ""
}

/** The colors "Add several" offers, as the search names them
 * (api/cable_types.py). */
export const CABLE_COLORS: readonly { name: string; hex: string }[] = [
  { name: "Blue", hex: "#2563eb" },
  { name: "Red", hex: "#dc2626" },
  { name: "Green", hex: "#16a34a" },
  { name: "Yellow", hex: "#eab308" },
  { name: "Orange", hex: "#f97316" },
  { name: "Purple", hex: "#9333ea" },
  { name: "Pink", hex: "#ec4899" },
  { name: "Aqua", hex: "#06b6d4" },
  { name: "Brown", hex: "#78350f" },
  { name: "Black", hex: "#18181b" },
  { name: "Grey", hex: "#71717a" },
  { name: "White", hex: "#ffffff" },
]

/** One "Sold in" row while it is edited. */
export interface PartDraft {
  key: string
  id?: string
  part_number: string
  length: string
  length_unit: string
  color: string
}

let drafts = 0
export const newPart = (part: Partial<PartDraft> = {}): PartDraft => ({
  part_number: "",
  length: "",
  length_unit: "m",
  color: "",
  ...part,
  key: `new-${++drafts}`,
})

export const partDraft = (p: CableTypePart): PartDraft => ({
  key: p.id,
  id: p.id,
  part_number: p.part_number,
  length: p.length ? String(Number(p.length)) : "",
  length_unit: p.length_unit,
  color: p.color,
})

/** What is typed for lengths: "0,5 1 2; 3" → 0.5, 1, 2, 3. A comma between
 * digits is a decimal comma, with a space after it a separator. */
export function parseLengths(text: string): string[] {
  const found = text
    .split(/[\s;]+|,(?=\s|$)/)
    .map((t) => t.replace(",", ".").replace(/(m|cm|ft|in)$/i, ""))
    .filter((t) => /^\d+(\.\d+)?$/.test(t) && Number(t) > 0)
  return [...new Set(found.map((t) => String(Number(t))))]
}

/** Every length in every color, less what is there already. */
export function severalParts(
  lengths: readonly string[],
  unit: string,
  colors: readonly string[],
  have: readonly PartDraft[]
): PartDraft[] {
  const taken = new Set(
    have.map((p) => `${p.length}|${p.length_unit}|${p.color.toLowerCase()}`)
  )
  const out: PartDraft[] = []
  for (const color of colors.length ? colors : [""])
    for (const length of lengths.length ? lengths : [""]) {
      if (!color && !length) continue
      if (taken.has(`${length}|${unit}|${color.toLowerCase()}`)) continue
      out.push(newPart({ length, length_unit: unit, color }))
    }
  return out
}

/** Lines pasted into one row's part number go down the rows from there;
 * lines past the last row make new ones. */
export function pasteParts(
  parts: readonly PartDraft[],
  at: number,
  text: string
): PartDraft[] | null {
  const lines = text
    .replace(/\r/g, "")
    .replace(/\n+$/, "")
    .split("\n")
    .map((l) => l.split("\t")[0].trim())
  if (lines.length < 2) return null
  const out = parts.map((p, i) =>
    i >= at && i < at + lines.length ? { ...p, part_number: lines[i - at] } : p
  )
  for (const line of lines.slice(parts.length - at))
    if (line) out.push(newPart({ part_number: line }))
  return out
}

export function invalidateCableTypes(qc: QueryClient) {
  for (const key of ["cable-types", "cable-type", "cable-type-search"])
    void qc.invalidateQueries({ queryKey: [key] })
}
