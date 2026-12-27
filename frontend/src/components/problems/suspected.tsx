import { useState } from "react"

import { partKey } from "@/lib/problem-parts"
import type { PartView } from "@/lib/problem-parts"
import type { ProblemDetail } from "@/lib/problems"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { Field } from "@/components/forms"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { NoFieldControl } from "@/components/ui/field-control"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"
import { PartLink, hiddenText } from "./part-link"
import { AddPart } from "./part-options"
import { useProblemAction } from "./use-problems"

interface Row extends PartView {
  at_fault: boolean
}

function suspectedRows(p: ProblemDetail): Row[] {
  return p.suspected.parts.flatMap((s) =>
    s.id in p.parts ? [{ ...p.parts[s.id], at_fault: s.at_fault }] : []
  )
}

/** Those of today's name: one that was upgraded can be suspected again. */
const keysOf = (rows: Row[]) =>
  new Set(
    rows
      .filter((r) => !r.now)
      .map((r) => partKey({ object_type: r.object_type, id: r.object_id }))
  )

const Hidden = ({ n }: { n: number }) =>
  n > 0 ? (
    <p className="mt-2 text-[13px] text-muted-foreground">{hiddenText(n)}</p>
  ) : null

/** What the team suspects, and once it is solved what was at fault. */
export function SuspectedCard({
  problem: p,
  onFault,
}: {
  problem: ProblemDetail
  onFault: () => void
}) {
  const act = useProblemAction(p.id)
  const rows = suspectedRows(p)
  const { hidden } = p.suspected
  const solved = p.status === "solved"
  if (!p.can.suspect && !rows.length && !hidden) return null
  const connected = rows.some((r) => r.connected)
  return (
    <Section
      title="Suspected"
      actions={
        p.can.suspect && (
          <>
            {solved && rows.length > 0 && (
              <Button size="xs" variant="outline" onClick={onFault}>
                What was at fault
              </Button>
            )}
            <AddPart
              problemId={p.id}
              not={keysOf(rows)}
              disabled={act.isPending}
              onPick={(o) =>
                act.mutate({
                  action: "suspect",
                  body: { object_type: o.object_type, object_id: o.id },
                })
              }
            />
          </>
        )
      }
    >
      {(rows.length > 0 || !hidden) && (
        <SimpleTable
          data={rows}
          getRowKey={(r) => r.id}
          empty="Nothing suspected yet."
          columns={[
            {
              id: "part",
              header: "Part",
              flex: true,
              cellClassName: "whitespace-normal",
              cell: (r) => (
                <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <PartLink part={r} />
                  {r.deleted ? (
                    <Badge variant="secondary">Deleted</Badge>
                  ) : (
                    r.status && (
                      <ColorBadge name={r.status.name} color={r.status.color} />
                    )
                  )}
                </span>
              ),
            },
            ...(solved
              ? [
                  {
                    id: "fault",
                    header: "At fault",
                    cell: (r: Row) =>
                      r.at_fault ? (
                        <Badge variant="destructive">At fault</Badge>
                      ) : (
                        dash
                      ),
                  },
                ]
              : []),
            ...(connected
              ? [
                  {
                    id: "connected",
                    header: "Connected to",
                    cell: (r: Row) => r.connected || dash,
                  },
                ]
              : []),
            ...(p.can.suspect
              ? [
                  {
                    id: "not",
                    header: "",
                    align: "right" as const,
                    cell: (r: Row) => (
                      <Button
                        size="xs"
                        variant="ghost"
                        disabled={act.isPending}
                        onClick={() =>
                          act.mutate({
                            action: "not_suspected",
                            body: { part: r.id },
                          })
                        }
                      >
                        Not this
                      </Button>
                    ),
                  },
                ]
              : []),
          ]}
        />
      )}
      <Hidden n={hidden} />
    </Section>
  )
}

/** The suspected parts to tick. One that is added here is suspected first. */
export function FaultField({
  problem: p,
  value,
  onChange,
  error,
}: {
  problem: ProblemDetail
  value: string[]
  onChange: (next: string[]) => void
  error?: string
}) {
  const act = useProblemAction(p.id)
  const rows = suspectedRows(p)
  // Ticked once the page knows it.
  const [added, setAdded] = useState<string | null>(null)
  const row = added
    ? rows.find(
        (r) =>
          !r.now &&
          partKey({ object_type: r.object_type, id: r.object_id }) === added
      )
    : undefined
  if (row) {
    setAdded(null)
    if (!value.includes(row.id)) onChange([...value, row.id])
  }
  return (
    <Field label="What was at fault" error={error} group>
      <div className="grid gap-2">
        {rows.map((r) => (
          <div key={r.id} className="flex items-center gap-2 text-[13px]">
            <NoFieldControl>
              <Checkbox
                aria-label={r.name}
                checked={value.includes(r.id)}
                onCheckedChange={(on) =>
                  onChange(
                    on ? [...value, r.id] : value.filter((v) => v !== r.id)
                  )
                }
              />
            </NoFieldControl>
            <PartLink part={r} />
          </div>
        ))}
        <Hidden n={p.suspected.hidden} />
        <div>
          <AddPart
            problemId={p.id}
            not={keysOf(rows)}
            disabled={act.isPending}
            onPick={(o) => {
              setAdded(partKey(o))
              act.mutate(
                {
                  action: "suspect",
                  body: { object_type: o.object_type, object_id: o.id },
                },
                { onError: () => setAdded(null) }
              )
            }}
          />
        </div>
      </div>
    </Field>
  )
}

export const faultOf = (p: ProblemDetail) =>
  p.suspected.parts.filter((s) => s.at_fault).map((s) => s.id)
