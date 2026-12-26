import { useState } from "react"
import { Link } from "@tanstack/react-router"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { MessageSquare } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { ChangeSetActivity } from "@/lib/api"
import {
  ActivityList,
  PartTitle,
  WordsDialog,
  WriteBox,
} from "@/components/activity-list"
import type { ActivityVariant } from "@/components/activity-list"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// What happened to a change set, who was told, and what people say about it
// (docs/features/change-sets.md#activity).

export const STEP: Record<ChangeSetActivity["kind"], ActivityVariant> = {
  made: "outline",
  reviewed: "outline",
  changed: "secondary",
  told: "outline",
  comment: "outline",
  submitted: "info",
  approved: "success",
  approved_business: "success",
  sent_back: "warning",
  withdrawn: "warning",
  merged: "success",
  merged_unapproved: "destructive",
  past_rule: "destructive",
  outside_window: "warning",
  closed: "secondary",
  reopened: "secondary",
  undone: "secondary",
  merged_again: "success",
}

const variantOf = (a: ChangeSetActivity): ActivityVariant =>
  a.failed ? "warning" : STEP[a.kind]

const people = (id: string) => `/api/change-sets/${id}/mentions/`

/** Sends to the comments of a set, and reads its activity again. */
function useWords(id: string) {
  const qc = useQueryClient()
  return (path: string, body?: unknown) =>
    api(`/api/change-sets/${id}/comments/${path}`, {
      method: "POST",
      body: body ? JSON.stringify(body) : undefined,
    }).then(() =>
      qc.invalidateQueries({ queryKey: ["change-set", id, "activity"] })
    )
}

function Before({ a, id }: { a: ChangeSetActivity; id: string }) {
  if (a.round)
    return (
      <Link
        to="/change-sets/$id"
        params={{ id: a.round.id }}
        className="link w-fit"
      >
        {a.round.name}
      </Link>
    )
  if (!a.about) return null
  return (
    <span className="text-muted-foreground">
      About{" "}
      {a.about.id ? (
        <Link
          to="/change-sets/$id"
          params={{ id }}
          search={{ tab: "changes", change: a.about.id }}
          className="link text-foreground"
        >
          {a.about.name}
        </Link>
      ) : (
        `${a.about.name}, taken out since`
      )}
    </span>
  )
}

/** The whole list, or with `onAll` its last lines and the way to the rest. */
export function ChangeSetActivityList({
  id,
  onAll,
}: {
  id: string
  onAll?: () => void
}) {
  const words = useWords(id)
  const q = useQuery({
    queryKey: ["change-set", id, "activity"],
    queryFn: () =>
      api<{ results: ChangeSetActivity[] }>(`/api/change-sets/${id}/activity/`),
    // Somebody may answer, and who was told is known only after the mails.
    refetchInterval: 30_000,
  })
  const all = q.data?.results ?? []
  const lines = onAll ? all.filter((a) => a.kind !== "told").slice(0, 3) : all
  return (
    <section className="grid gap-2">
      {onAll && (
        <div className="flex items-center justify-between gap-3">
          <PartTitle>Activity</PartTitle>
          {all.length > lines.length && (
            <Button variant="outline" size="sm" onClick={onAll}>
              All activity
            </Button>
          )}
        </div>
      )}
      <div>
        <WriteBox
          label="Comment"
          placeholder="Write a comment, @name to reach somebody"
          button="Comment"
          people={people(id)}
          onSend={(text) => words("", { text })}
        />
        {q.isError ? (
          <QueryError error={q.error} />
        ) : q.isLoading ? (
          <Loading />
        ) : (
          <ActivityList
            lines={lines}
            variantOf={variantOf}
            word="comment"
            people={people(id)}
            before={(a) => <Before a={a} id={id} />}
            onEdit={(a, text) => words(`${a.note?.id}/edit/`, { text })}
            onDelete={(a) => words(`${a.note?.id}/delete/`)}
          />
        )}
      </div>
    </section>
  )
}

/** A comment on one change, from its row. */
export function AskAbout({
  set,
  change,
}: {
  set: string
  change: { id: string; name: string }
}) {
  const [open, setOpen] = useState(false)
  return (
    <span className="inline-flex" onClick={(e) => e.stopPropagation()}>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            variant="ghost"
            size="icon"
            className="h-7 w-7 text-muted-foreground"
            aria-label={`Ask about ${change.name}`}
            onClick={() => setOpen(true)}
          >
            <MessageSquare className="h-3.5 w-3.5" />
          </Button>
        </TooltipTrigger>
        <TooltipContent>Ask about this</TooltipContent>
      </Tooltip>
      {open && (
        <AskDialog set={set} change={change} onClose={() => setOpen(false)} />
      )}
    </span>
  )
}

function AskDialog({
  set,
  change,
  onClose,
}: {
  set: string
  change: { id: string; name: string }
  onClose: () => void
}) {
  const words = useWords(set)
  return (
    <WordsDialog
      title={`Ask about ${change.name}`}
      label="Comment"
      people={people(set)}
      button="Comment"
      busy="Adding…"
      onSend={(text) =>
        words("", { text, change: change.id }).then(() =>
          toast.success("Comment added")
        )
      }
      onClose={onClose}
    />
  )
}
