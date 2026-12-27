import { useRef, useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import { toast } from "sonner"

import { AFFECTED, lookedAt } from "@/lib/problems"
import type {
  Affected,
  KnownProblem,
  LookedAt,
  ProblemKind,
  ProblemsFor,
} from "@/lib/problems"
import {
  Field,
  FormDateTime,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { ColorBadge } from "@/components/cells/color-badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { ProblemLine } from "./problem-line"
import {
  joinProblem,
  sendReport,
  useMoment,
  useRefreshProblems,
} from "./use-problems"

export interface ReportTarget {
  kind: ProblemKind
  id: string
  name: string
  about: ProblemsFor
  /** "I have this too": the problem it is about. */
  join: KnownProblem | null
  /** Another problem on an object that has an open one. */
  other: boolean
}

/** What is wrong, who is affected, send. */
export function ReportDialog({
  target,
  onClose,
}: {
  target: ReportTarget | null
  onClose: () => void
}) {
  // Typed text is not lost to a press beside the dialog.
  const typed = useRef(false)
  return (
    <Dialog open={!!target} onOpenChange={(o) => !o && onClose()}>
      <DialogContent
        size="lg"
        onInteractOutside={(e) => typed.current && e.preventDefault()}
      >
        <DialogHeader>
          <DialogTitle>
            {target?.join
              ? "I have this too"
              : target?.other
                ? "Report something else"
                : "Report a problem"}
          </DialogTitle>
          <DialogDescription>{target?.name}</DialogDescription>
        </DialogHeader>
        {target && (
          <ReportForm
            target={target}
            onTyped={(v) => (typed.current = v)}
            onClose={() => {
              typed.current = false
              onClose()
            }}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

function ReportForm({
  target: { kind, id, about, join, other },
  onTyped,
  onClose,
}: {
  target: ReportTarget
  onTyped: (typed: boolean) => void
  onClose: () => void
}) {
  const [text, setText] = useState("")
  const [affected, setAffected] = useState<Affected | null>(null)
  const [since, setSince] = useState("")
  const [missing, setMissing] = useState(false)
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const refresh = useRefreshProblems()
  const navigate = useNavigate()
  const moment = useMoment()
  const team = about.rule?.team ?? null

  const send = useMutation({
    mutationFn: async (chosen: Affected): Promise<LookedAt | null> => {
      if (join) {
        await joinProblem(join.id, { text: text.trim(), affected: chosen })
        return null
      }
      const answer = await sendReport({
        object_type: kind,
        object_id: id,
        text: text.trim(),
        affected: chosen,
        ...(since ? { since } : {}),
        other,
      })
      return answer.looked_at
    },
    onSuccess: (at) => {
      const to = join?.team_name ?? team?.name
      toast.success(to ? `Sent to ${to}` : "Sent", {
        description:
          at && at !== "now"
            ? `They look at it from ${moment(at)}.`
            : undefined,
        action: {
          label: "My reports",
          onClick: () =>
            void navigate({
              to: "/monitoring/problems",
              search: { tab: "mine" } as never,
            }),
        },
      })
      void refresh()
      onClose()
    },
    onError: (e) => {
      const said = handleApiError(e)
      if (said) toast.error(said)
    },
  })

  const noText = !join && !text.trim()
  const submit = () => {
    if (send.isPending) return
    reset()
    setMissing(noText || !affected)
    if (!noText && affected) send.mutate(affected)
  }
  const at = lookedAt(about.looked_at, affected)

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
      <Before about={about} join={join} other={other} />
      <FormTextarea
        label="What is wrong?"
        hint={join ? "optional" : undefined}
        required={!join}
        autoFocus
        rows={4}
        value={text}
        onChange={(v) => {
          setText(v)
          onTyped(!!v.trim())
        }}
        error={missing && noText ? "Write what is wrong." : fieldErrors.text}
      />
      <Field
        label="Who is affected?"
        required
        group
        error={
          missing && !affected
            ? "Choose who is affected."
            : fieldErrors.affected
        }
      >
        <ToggleGroup
          type="single"
          variant="outline"
          spacing={0}
          value={affected ?? ""}
          // A second press on the choice keeps it.
          onValueChange={(v) => v && setAffected(v as Affected)}
          aria-label="Who is affected?"
        >
          {AFFECTED.map((a) => (
            <ToggleGroupItem key={a.value} value={a.value} className="px-3!">
              {a.label}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
      </Field>
      {!join && (
        <FormDateTime
          label="Since"
          hint="optional"
          value={since}
          onChange={setSince}
          error={fieldErrors.since}
        />
      )}
      <div className="flex items-center gap-3">
        {!join && team && (
          <p
            aria-live="polite"
            className="min-w-0 text-[13px] text-muted-foreground"
          >
            <ColorBadge name={team.name} color={team.color} />{" "}
            {!at || at === "now" ? (
              "looks at this now"
            ) : (
              <>
                looks at this from <span className="num">{moment(at)}</span>
              </>
            )}
          </p>
        )}
        <div className="ml-auto flex shrink-0 gap-2">
          <Button
            type="button"
            variant="ghost"
            onClick={onClose}
            disabled={send.isPending}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={send.isPending}>
            {send.isPending ? "Sending…" : "Send"}
          </Button>
        </div>
      </div>
    </form>
  )
}

/** What is good to know before writing: it may save the report. */
function Before({
  about,
  join,
  other,
}: Pick<ReportTarget, "about" | "join" | "other">) {
  const moment = useMoment()
  const known = join ? [join] : other ? about.problems : []
  const lines = [
    ...known.map((p) => <ProblemLine key={p.id} problem={p} />),
    ...about.maintenance.map((m) => (
      <span key={m.id}>
        Planned work
        {m.until && (
          <>
            {" "}
            until <span className="num">{moment(m.until)}</span>
          </>
        )}
        : {m.title}
      </span>
    )),
    ...(about.known_down_since
      ? [
          <span key="down">
            Danbyte sees this as down since{" "}
            <span className="num">{moment(about.known_down_since)}</span>.
          </span>,
        ]
      : []),
  ]
  const text = !join && about.rule?.text
  if (!text && lines.length === 0) return null
  return (
    // As wide as the form: a long text must not widen the dialog.
    <div className="w-0 min-w-full space-y-2 text-[13px]">
      {lines.length > 0 && (
        <ul className="space-y-1">
          {lines.map((l) => (
            <li key={l.key}>{l}</li>
          ))}
        </ul>
      )}
      {text && <p className="wrap-anywhere whitespace-pre-line">{text}</p>}
    </div>
  )
}
