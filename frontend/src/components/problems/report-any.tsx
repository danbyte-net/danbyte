import { useState } from "react"
import { Megaphone } from "lucide-react"

import { KINDS } from "@/lib/problems"
import type { KnownProblem, ProblemKind } from "@/lib/problems"
import { FormRow, FormSelect } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { KnownProblems } from "./object-problems"
import { KindPicker } from "./pick-field"
import { ReportDialog } from "./report-dialog"
import type { ReportTarget } from "./report-dialog"
import { useProblemsFor } from "./use-problems"

/** Report a problem from My reports: choose the object first. */
export function ReportAnyButton() {
  const [choosing, setChoosing] = useState(false)
  const [target, setTarget] = useState<ReportTarget | null>(null)
  return (
    <>
      <Button
        size="sm"
        writes="POST /api/problems/reports/"
        onClick={() => setChoosing(true)}
      >
        <Megaphone className="h-3.5 w-3.5" /> Report a problem
      </Button>
      <Dialog open={choosing} onOpenChange={setChoosing}>
        <DialogContent size="lg">
          <DialogHeader>
            <DialogTitle>Report a problem</DialogTitle>
          </DialogHeader>
          {choosing && (
            <Choose
              onChosen={(t) => {
                setChoosing(false)
                setTarget(t)
              }}
            />
          )}
        </DialogContent>
      </Dialog>
      <ReportDialog target={target} onClose={() => setTarget(null)} />
    </>
  )
}

function Choose({ onChosen }: { onChosen: (target: ReportTarget) => void }) {
  const [kind, setKind] = useState<ProblemKind>("device")
  const [picked, setPicked] = useState<{ id: string; name: string } | null>(
    null
  )
  const about = useProblemsFor(kind, picked?.id ?? "")
  const data = picked ? about.data : undefined
  const go = (join: KnownProblem | null, other: boolean) =>
    data &&
    picked &&
    onChosen({
      kind,
      id: picked.id,
      name: picked.name,
      about: data,
      join,
      other,
    })

  return (
    <div className="grid gap-4">
      <FormRow>
        <FormSelect
          label="What has a problem?"
          value={kind}
          onChange={(v) => {
            setKind((v ?? "device") as ProblemKind)
            setPicked(null)
          }}
          options={KINDS.map((k) => ({ value: k.kind, label: k.one }))}
        />
        <KindPicker
          kind={kind}
          label="Name"
          value={picked?.id ?? null}
          onChange={(id) => !id && setPicked(null)}
          onPickLabel={(id, name) => setPicked({ id, name })}
        />
      </FormRow>
      {picked &&
        (about.isLoading ? (
          <Loading />
        ) : about.isError ? (
          <QueryError error={about.error} />
        ) : data && data.problems.length > 0 ? (
          <KnownProblems
            problems={data.problems}
            onJoin={(p) => go(p, false)}
            onOther={data.can_report ? () => go(null, true) : undefined}
          />
        ) : data && !data.can_report ? (
          <p className="text-[13px] text-muted-foreground">
            No team is responsible for {picked.name}.
          </p>
        ) : null)}
      <div className="flex justify-end">
        <Button
          disabled={!data?.can_report || data.problems.length > 0}
          onClick={() => go(null, false)}
        >
          Next
        </Button>
      </div>
    </div>
  )
}
