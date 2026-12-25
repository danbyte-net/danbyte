import { useEffect, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api, apiErrorMessage } from "@/lib/api"
import type { ComplianceRule, TagRule } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { TagBadge } from "@/components/cells/tag-badge"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Checkbox } from "@/components/ui/checkbox"
import { cn } from "@/lib/utils"

import { invalidateRules } from "./rules"

export interface RuleTarget {
  name: string
  tag?: Pick<TagRule, "id" | "hosts" | "keep" | "steps" | "enabled">
  check?: Pick<ComplianceRule, "id" | "name" | "enabled"> &
    Partial<Pick<ComplianceRule, "fail_tagged" | "pass_tagged" | "made_from">>
}
export type What = "delete" | "off"

export const hosts = (n: number) =>
  `${n.toLocaleString()} ${n === 1 ? "host" : "hosts"}`

/** What happens to the tags a tag rule has set. */
function tagsGo({ hosts: n, keep }: { hosts: number; keep: boolean }): string {
  if (!n) return "No host has it now."
  return keep
    ? `Stays on ${hosts(n)}, as if set by hand.`
    : `Removed from ${hosts(n)}.`
}

/** The requests, the tag rule first: it is the one that can be refused. */
export async function run(
  what: What,
  t: RuleTarget,
  tag: boolean,
  check: boolean
) {
  const both = tag && check
  if (tag && t.tag) {
    const url = `/api/tag-rules/${t.tag.id}/`
    if (what === "delete")
      await api(`${url}${both ? "?with_not_allowed=true" : ""}`, {
        method: "DELETE",
      })
    else
      await api(url, {
        method: "PATCH",
        body: JSON.stringify({ enabled: false, with_not_allowed: both }),
      })
  } else if (t.check) {
    const url = `/api/compliance-rules/${t.check.id}/`
    await (what === "delete"
      ? api(url, { method: "DELETE" })
      : api(url, {
          method: "PATCH",
          body: JSON.stringify({ enabled: false }),
        }))
  }
}

/** Turns a rule on again, with the check that was made from it. */
export const turnOn = (t: RuleTarget, mayTag: boolean) =>
  api(
    t.tag && mayTag
      ? `/api/tag-rules/${t.tag.id}/`
      : `/api/compliance-rules/${t.check!.id}/`,
    { method: "PATCH", body: JSON.stringify({ enabled: true }) }
  )

/** Asks before a rule is deleted or turned off, and names what goes. A tag rule that has
 * a check with it: both, or one of them. */
export function RuleDialog({
  what,
  target,
  onOpenChange,
  onDone,
}: {
  what: What
  target: RuleTarget | null
  onOpenChange: (o: boolean) => void
  onDone?: () => void
}) {
  // Kept while the dialog closes, so its words don't change.
  const [t, setT] = useState(target)
  useEffect(() => {
    if (target) setT(target)
  }, [target])
  const shown = target ?? t
  return (
    <AlertDialog open={!!target} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        {shown && (
          <Body
            key={(shown.tag ?? shown.check)?.id}
            what={what}
            t={shown}
            onDone={() => {
              onOpenChange(false)
              onDone?.()
            }}
          />
        )}
      </AlertDialogContent>
    </AlertDialog>
  )
}

function Body({
  what,
  t,
  onDone,
}: {
  what: What
  t: RuleTarget
  onDone: () => void
}) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const mayTag = canDo("tag", "change")
  const mayCheck = canDo(
    "compliancerule",
    what === "delete" ? "delete" : "change"
  )
  // Only what is on can be turned off.
  const tagRule = what === "off" && !t.tag?.enabled ? undefined : t.tag
  const checkRule = what === "off" && !t.check?.enabled ? undefined : t.check
  const [tag, setTag] = useState(!!tagRule && mayTag)
  const [check, setCheck] = useState(!!checkRule && mayCheck)
  const verb = what === "delete" ? "Delete" : "Turn off"
  const m = useMutation({
    mutationFn: () => run(what, t, tag, check),
    onSuccess: () => {
      const part =
        t.tag && t.check && !(tag && check)
          ? `the ${tag ? "tag" : "check"} of `
          : ""
      toast.success(
        what === "delete"
          ? `Deleted ${part}${t.name}`
          : `Turned off ${part}${t.name}`
      )
      invalidateRules(qc)
      onDone()
    },
  })
  const own = (checkRule?.fail_tagged ?? 0) + (checkRule?.pass_tagged ?? 0)
  const single = tagRule
    ? !tagRule.hosts
      ? "No host has a tag of this rule."
      : tagRule.keep
        ? `Its tags stay on ${hosts(tagRule.hosts)}, as if set by hand.`
        : `Its tags are removed from ${hosts(tagRule.hosts)}.`
    : [
        what === "delete"
          ? "Nothing is checked against it any more."
          : "Nothing is checked against it until you turn it on again.",
        own > 0 && `Its tags are removed from ${hosts(own)}.`,
        t.check?.made_from &&
          !t.tag &&
          `The tag rule ${t.check.made_from.name} stays and goes on tagging.`,
      ]
        .filter(Boolean)
        .join(" ")
  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>
          {verb} {t.name}?
        </AlertDialogTitle>
        <AlertDialogDescription>
          {tagRule && checkRule
            ? `This rule tags hosts and has a check. Untick what you want to keep${what === "off" ? " on" : ""}.`
            : single}
        </AlertDialogDescription>
      </AlertDialogHeader>
      {tagRule && checkRule && (
        <div className="divide-y divide-border rounded-md border border-border">
          <Choice
            checked={tag}
            onChange={setTag}
            title={
              <>
                The tag{" "}
                {tagRule.steps
                  .flatMap((s) => s.tags)
                  .map((x) => (
                    <TagBadge key={x.id} tag={x} byRule />
                  ))}
              </>
            }
            about={tag ? tagsGo(tagRule) : `Stays on ${hosts(tagRule.hosts)}.`}
            refused={
              !mayTag &&
              `Stays${what === "off" ? " on" : ""}. You don't have the right to change tags.`
            }
          />
          <Choice
            checked={check}
            onChange={setCheck}
            title={`The check ${checkRule.name}`}
            about={
              check
                ? "No longer counted under Compliance."
                : "Still counted under Compliance."
            }
            refused={
              !mayCheck &&
              `Stays${what === "off" ? " on" : ""}. You don't have the right to ${
                what === "delete" ? "delete" : "change"
              } compliance rules.`
            }
          />
        </div>
      )}
      {m.isError && (
        <p role="alert" className="text-[13px] text-destructive">
          {apiErrorMessage(m.error).replace(/^\w+: /, "")}
        </p>
      )}
      <AlertDialogFooter>
        <AlertDialogCancel disabled={m.isPending}>Cancel</AlertDialogCancel>
        <AlertDialogAction
          writes={
            what === "delete"
              ? tag
                ? "DELETE /api/tag-rules/{}/"
                : "DELETE /api/compliance-rules/{}/"
              : tag
                ? "PATCH /api/tag-rules/{}/"
                : "PATCH /api/compliance-rules/{}/"
          }
          variant={what === "delete" ? "destructive" : "default"}
          disabled={m.isPending || (!tag && !check)}
          onClick={(e) => {
            e.preventDefault()
            m.mutate()
          }}
        >
          {m.isPending
            ? what === "delete"
              ? "Deleting…"
              : "Turning off…"
            : verb}
        </AlertDialogAction>
      </AlertDialogFooter>
    </>
  )
}

function Choice({
  checked,
  onChange,
  title,
  about,
  refused,
}: {
  checked: boolean
  onChange: (on: boolean) => void
  title: React.ReactNode
  about: string
  refused: string | false
}) {
  return (
    <label
      className={cn(
        "flex items-start gap-3 px-3 py-2.5",
        refused ? "cursor-default" : "cursor-pointer"
      )}
    >
      <Checkbox
        className="mt-0.5"
        checked={checked}
        disabled={!!refused}
        onCheckedChange={(on) => onChange(on === true)}
      />
      <span className="min-w-0 space-y-0.5">
        <span className="flex flex-wrap items-center gap-1 text-[13px] font-medium">
          {title}
        </span>
        <span className="block text-[12px] text-muted-foreground">
          {refused || about}
        </span>
      </span>
    </label>
  )
}
