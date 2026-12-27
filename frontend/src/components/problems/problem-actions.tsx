import { useState } from "react"
import { useNavigate } from "@tanstack/react-router"
import { toast } from "sonner"
import {
  ArrowRightLeft,
  CircleSlash,
  GitMerge,
  Hand,
  NotebookPen,
} from "lucide-react"

import { isOpen } from "@/lib/problems"
import type { ProblemAction, ProblemDetail } from "@/lib/problems"
import { withPartIds } from "@/lib/problem-parts"
import type { ChosenParts } from "@/lib/problem-parts"
import {
  Field,
  FormCombobox,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { MentionTextarea } from "@/components/mention-textarea"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import { partsOf } from "./part-options"
import { FaultField, faultOf } from "./suspected"
import { useProblemAccess, useProblemAction, useProblems } from "./use-problems"

/** What opens a dialog. "Not a problem" is another way to solve. */
type Asking =
  | Exclude<
      ProblemAction,
      "take" | "reopen" | "ask" | "suspect" | "not_suspected"
    >
  | "not_a_problem"

const DIALOGS: Record<
  Asking,
  { title: string; label: string; hint?: string; verb: string; busy: string }
> = {
  solve: {
    title: "Solve",
    label: "What was it?",
    hint: "The reporters can read this.",
    verb: "Solve",
    busy: "Solving…",
  },
  not_a_problem: {
    title: "Not a problem",
    label: "Why?",
    hint: "The reporters can read this.",
    verb: "Close problem",
    busy: "Closing…",
  },
  note: {
    title: "Note for the team",
    label: "Note",
    hint: "Only the team can read this.",
    verb: "Save",
    busy: "Saving…",
  },
  at_fault: {
    title: "What was at fault",
    label: "What was at fault",
    verb: "Save",
    busy: "Saving…",
  },
  message: {
    title: "Message for everybody",
    label: "Message",
    hint: "Shown on the page of the object. Empty removes it.",
    verb: "Save",
    busy: "Saving…",
  },
  hand_over: {
    title: "Hand over",
    label: "Team",
    verb: "Hand over",
    busy: "Handing over…",
  },
  merge: {
    title: "Merge",
    label: "Same problem as",
    hint: "This one is closed as a duplicate. Its reporters follow the other.",
    verb: "Merge",
    busy: "Merging…",
  },
}

const DONE: Record<Asking, string> = {
  solve: "Solved",
  not_a_problem: "Closed",
  note: "Saved",
  at_fault: "Saved",
  message: "Saved",
  hand_over: "Handed over",
  merge: "Merged",
}

const OPTIONAL: readonly Asking[] = [
  "solve",
  "not_a_problem",
  "message",
  "at_fault",
]

/** The team's buttons, Take first. What the reader may not do isn't there. */
export function useProblemActions(p: ProblemDetail) {
  const act = useProblemAction(p.id)
  const [asking, setAsking] = useState<Asking | null>(null)
  const { can } = p
  const now = (action: "take" | "reopen", said: string) =>
    act.mutate({ action }, { onSuccess: () => toast.success(said) })
  // Once it is taken, solving it comes next. Somebody else can still take over.
  const taken = p.status === "taken"
  const more = can.note || can.hand_over || can.merge || can.solve

  return {
    note: () => setAsking("note"),
    fault: () => setAsking("at_fault"),
    actions: (
      <>
        {can.take && !taken && (
          <Button
            size="sm"
            disabled={act.isPending}
            onClick={() => now("take", "Taken")}
          >
            {act.isPending ? "Taking…" : "Take"}
          </Button>
        )}
        {can.solve && (
          <Button
            size="sm"
            variant={can.take && !taken ? "outline" : "default"}
            onClick={() => setAsking("solve")}
          >
            Solve
          </Button>
        )}
        {can.message && (
          <Button
            size="sm"
            variant="outline"
            onClick={() => setAsking("message")}
          >
            Message for everybody
          </Button>
        )}
        {can.reopen && !isOpen(p.status) && (
          <Button
            size="sm"
            variant="outline"
            disabled={act.isPending}
            onClick={() => now("reopen", "Reopened")}
          >
            Reopen
          </Button>
        )}
      </>
    ),
    more: more && (
      <>
        {can.note && (
          <DropdownMenuItem onSelect={() => setAsking("note")}>
            <NotebookPen className="h-3.5 w-3.5" /> Note for the team
          </DropdownMenuItem>
        )}
        {can.take && taken && (
          <DropdownMenuItem onSelect={() => now("take", "Taken")}>
            <Hand className="h-3.5 w-3.5" /> Take over
          </DropdownMenuItem>
        )}
        {can.hand_over && (
          <DropdownMenuItem onSelect={() => setAsking("hand_over")}>
            <ArrowRightLeft className="h-3.5 w-3.5" /> Hand over
          </DropdownMenuItem>
        )}
        {can.merge && (
          <DropdownMenuItem onSelect={() => setAsking("merge")}>
            <GitMerge className="h-3.5 w-3.5" /> Merge
          </DropdownMenuItem>
        )}
        {can.solve && (
          <DropdownMenuItem onSelect={() => setAsking("not_a_problem")}>
            <CircleSlash className="h-3.5 w-3.5" /> Not a problem
          </DropdownMenuItem>
        )}
      </>
    ),
    dialog: (
      <Dialog open={!!asking} onOpenChange={(o) => !o && setAsking(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{asking && DIALOGS[asking].title}</DialogTitle>
            <DialogDescription>
              {p.number}, {p.object.name}
            </DialogDescription>
          </DialogHeader>
          {asking && (
            <ActionForm
              key={asking}
              problem={p}
              asking={asking}
              onClose={() => setAsking(null)}
            />
          )}
        </DialogContent>
      </Dialog>
    ),
  }
}

function ActionForm({
  problem: p,
  asking,
  onClose,
}: {
  problem: ProblemDetail
  asking: Asking
  onClose: () => void
}) {
  const d = DIALOGS[asking]
  const [text, setText] = useState(asking === "message" ? p.public_message : "")
  const [picked, setPicked] = useState<string | null>(null)
  const [chosen] = useState<ChosenParts>(() => new Map())
  const [fault, setFault] = useState(() => faultOf(p))
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const act = useProblemAction(p.id, { quiet: true })
  const nav = useNavigate()
  const picks = asking === "hand_over" || asking === "merge"

  const body = (): Record<string, unknown> => {
    if (asking === "hand_over") return { team_id: picked }
    if (asking === "merge") return { into: picked }
    if (asking === "not_a_problem") return { text: text.trim(), as: asking }
    if (asking === "solve")
      return { text: text.trim(), as: "solved", at_fault: fault }
    if (asking === "at_fault") return { at_fault: fault }
    if (asking === "note") return { text: withPartIds(text.trim(), chosen) }
    return { text: text.trim() }
  }
  const ready = picks ? !!picked : OPTIONAL.includes(asking) || !!text.trim()
  const submit = () => {
    if (!ready || act.isPending) return
    reset()
    act.mutate(
      {
        action: asking === "not_a_problem" ? "solve" : asking,
        body: body(),
      },
      {
        onSuccess: (now) => {
          toast.success(DONE[asking])
          onClose()
          if (now.gone) void nav({ to: "/monitoring/problems" })
          else if (now.id && now.id !== p.id)
            void nav({ to: "/monitoring/problems/$id", params: { id: now.id } })
        },
        onError: (e) => {
          const said = handleApiError(e)
          if (said) toast.error(said)
        },
      }
    )
  }

  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
      onKeyDown={(e) => {
        if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
          e.preventDefault()
          submit()
        }
      }}
    >
      {asking === "hand_over" ? (
        <TeamField
          not={p.team?.id}
          value={picked}
          onChange={setPicked}
          error={fieldErrors.team_id}
        />
      ) : asking === "merge" ? (
        <ProblemField
          not={p.id}
          value={picked}
          onChange={setPicked}
          hint={d.hint}
          error={fieldErrors.into}
        />
      ) : asking === "note" ? (
        <Field label={d.label} hint={d.hint} error={fieldErrors.text} required>
          <MentionTextarea
            autoFocus
            rows={5}
            value={text}
            onChange={setText}
            chosen={chosen}
            parts={partsOf(p.id)}
            people={`/api/problems/${p.id}/people/`}
          />
        </Field>
      ) : asking === "at_fault" ? null : (
        <FormTextarea
          label={d.label}
          required={!OPTIONAL.includes(asking)}
          autoFocus
          rows={4}
          hint={d.hint}
          value={text}
          onChange={setText}
          error={fieldErrors.text}
        />
      )}
      {(asking === "solve" || asking === "at_fault") && (
        <FaultField
          problem={p}
          value={fault}
          onChange={setFault}
          error={fieldErrors.at_fault}
        />
      )}
      <div className="flex justify-end gap-2">
        <Button
          type="button"
          variant="ghost"
          onClick={onClose}
          disabled={act.isPending}
        >
          Cancel
        </Button>
        <Button type="submit" disabled={!ready || act.isPending}>
          {act.isPending ? d.busy : d.verb}
        </Button>
      </div>
    </form>
  )
}

interface PickProps {
  not?: string
  value: string | null
  onChange: (v: string | null) => void
  hint?: string
  error?: string
}

function TeamField({ not, ...field }: PickProps) {
  const teams = useProblemAccess().data?.teams ?? []
  return (
    <FormCombobox
      label={DIALOGS.hand_over.label}
      required
      options={teams
        .filter((t) => t.id !== not)
        .map((t) => ({
          value: t.id,
          label: t.name,
          color: t.color,
          badge: true,
        }))}
      placeholder="Select a team…"
      {...field}
    />
  )
}

function ProblemField({ not, ...field }: PickProps) {
  const open = useProblems("status=open&page=1&page_size=100")
  return (
    <FormCombobox
      label={DIALOGS.merge.label}
      required
      options={(open.data?.results ?? [])
        .filter((o) => o.id !== not)
        .map((o) => ({ value: o.id, label: `${o.number} ${o.object.name}` }))}
      placeholder="Select a problem…"
      {...field}
    />
  )
}
