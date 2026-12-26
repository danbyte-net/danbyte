import { api } from "@/lib/api"
import type { ComplianceRule, Tag, TagRule } from "@/lib/api"

import type { RuleRow } from "./rules"

/** What a rule's name can hold. */
const LONGEST = 120

/** "Old Windows (copy)", then "(copy 2)": a name no rule has. */
export function copyName(name: string, taken: Set<string>): string {
  const base = name.replace(/ \(copy(?: \d+)?\)$/, "")
  for (let n = 1; ; n++) {
    const end = n === 1 ? " (copy)" : ` (copy ${n})`
    const made = base.slice(0, LONGEST - end.length).trimEnd() + end
    if (!taken.has(made.toLowerCase())) return made
  }
}

const ids = (tags?: Tag[]) => (tags ?? []).map((t) => t.id)

/** A new rule like `row`, turned off: nothing gets a tag or fails before somebody has
 * looked at it. A tag rule takes its check along where `withCheck`. */
export async function copyRule(
  row: RuleRow,
  name: string,
  withCheck: boolean
): Promise<{ kind: "tag" | "check"; id: string }> {
  const { tag, check } = row
  if (tag) {
    const made = await api<TagRule>("/api/tag-rules/", {
      method: "POST",
      body: JSON.stringify({
        name,
        description: tag.description,
        enabled: false,
        object_types: tag.object_types,
        condition: tag.condition,
        steps: tag.steps.map((s) => ({
          version: s.version,
          tag_ids: ids(s.tags),
        })),
        keep: tag.keep,
        take_over: tag.take_over,
        not_allowed_severity:
          (withCheck && tag.not_allowed?.severity) || undefined,
      }),
    })
    return { kind: "tag", id: made.id }
  }
  const made = await api<ComplianceRule>("/api/compliance-rules/", {
    method: "POST",
    // All a rule has, so a new setting is copied too. What can't be written is ignored.
    body: JSON.stringify({
      ...check,
      id: undefined,
      name,
      enabled: false,
      fail_tag_ids: ids(check!.fail_tags),
      pass_tag_ids: ids(check!.pass_tags),
    }),
  })
  return { kind: "check", id: made.id }
}
