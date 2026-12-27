import { useState } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { ChangeSet, Paginated } from "@/lib/api"
import type { ProblemDetail, ProblemSet } from "@/lib/problems"
import {
  ChangeSetStateBadge,
  invalidateChangeSets,
  useWorkIn,
} from "@/components/change-sets/parts"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import {
  Command,
  CommandEmpty,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"
import { hiddenText } from "./part-link"
import { useProblemAction } from "./use-problems"

export function SetLink({ set }: { set: { id: string; name: string } }) {
  return (
    <Link
      to="/change-sets/$id"
      params={{ id: set.id }}
      className="link font-medium"
    >
      {set.name}
    </Link>
  )
}

/** The change sets that are to fix it. Preparing and merging them is as
 * everywhere else. */
export function ChangeSetsCard({
  problem: p,
  onSolve,
}: {
  problem: ProblemDetail
  onSolve: () => void
}) {
  const qc = useQueryClient()
  const act = useProblemAction(p.id)
  const work = useWorkIn()
  const { sets, hidden, make, link, ask } = p.change_sets
  if (!sets.length && !hidden && !make && !link) return null
  const asked = p.can.solve ? sets.find((s) => s.id === ask) : undefined
  const change = (action: "link_set" | "unlink_set", id: string) =>
    act.mutate(
      { action, body: { change_set: id } },
      { onSuccess: () => invalidateChangeSets(qc) }
    )
  const start = () =>
    act.mutate(
      { action: "make_set" },
      {
        onSuccess: ({ made }) => {
          if (!made) return
          work(made)
          toast.success(`Now working in ${made.name}`)
        },
      }
    )
  return (
    <Section
      title="Change sets"
      actions={
        (make || link) && (
          <>
            {link && (
              <LinkSet
                not={sets}
                disabled={act.isPending}
                onPick={(id) => change("link_set", id)}
              />
            )}
            {make && (
              <Button
                size="xs"
                variant="outline"
                disabled={act.isPending}
                onClick={start}
              >
                Make a change set
              </Button>
            )}
          </>
        )
      }
    >
      {(sets.length > 0 || !hidden) && (
        <SimpleTable
          data={sets}
          getRowKey={(s) => s.id}
          empty="No change set yet."
          columns={[
            {
              id: "name",
              header: "Name",
              flex: true,
              cellClassName: "whitespace-normal wrap-anywhere",
              cell: (s) => <SetLink set={s} />,
            },
            {
              id: "state",
              header: "State",
              cell: (s) => <ChangeSetStateBadge set={s} />,
            },
            {
              id: "changes",
              header: "Changes",
              align: "right",
              className: "num",
              cell: (s) => s.changes,
            },
            ...(link
              ? [
                  {
                    id: "unlink",
                    header: "",
                    align: "right" as const,
                    cell: (s: ProblemSet) => (
                      <Button
                        size="xs"
                        variant="ghost"
                        disabled={act.isPending}
                        onClick={() => change("unlink_set", s.id)}
                      >
                        Unlink
                      </Button>
                    ),
                  },
                ]
              : []),
          ]}
        />
      )}
      {hidden > 0 && (
        <p className="mt-2 text-[13px] text-muted-foreground">
          {sets.length ? hiddenText(hidden) : `${hidden} that you can't open`}
        </p>
      )}
      {asked && (
        <div className="mt-2 flex items-center gap-2 text-[13px]">
          <span className="min-w-0 wrap-anywhere">
            {asked.name} is merged. Solved?
          </span>
          <Button size="xs" variant="outline" onClick={onSolve}>
            Solve
          </Button>
        </div>
      )}
    </Section>
  )
}

/** A button that opens the list of change sets to link one. */
function LinkSet({
  not,
  disabled,
  onPick,
}: {
  not: ProblemSet[]
  disabled: boolean
  onPick: (id: string) => void
}) {
  const [open, setOpen] = useState(false)
  const q = useQuery({
    queryKey: ["change-sets", "to-link"],
    queryFn: () =>
      api<Paginated<ChangeSet>>(
        "/api/change-sets/?state=open,submitted,approved,merged&page_size=100"
      ),
    enabled: open,
  })
  const rows = (q.data?.results ?? []).filter(
    (s) => !s.origin && !not.some((n) => n.id === s.id)
  )
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button size="xs" variant="outline" disabled={disabled}>
          Link
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-96 gap-0 p-0">
        {q.isError ? (
          <QueryError error={q.error} />
        ) : !q.data ? (
          <Loading />
        ) : (
          <Command>
            <CommandInput autoFocus placeholder="Search change sets…" />
            <CommandList>
              <CommandEmpty>Nothing found.</CommandEmpty>
              {rows.map((s) => (
                <CommandItem
                  key={s.id}
                  value={`${s.name} ${s.id}`}
                  onSelect={() => {
                    setOpen(false)
                    onPick(s.id)
                  }}
                >
                  <span className="min-w-0 flex-1 truncate">{s.name}</span>
                  <ChangeSetStateBadge set={s} />
                </CommandItem>
              ))}
            </CommandList>
          </Command>
        )}
      </PopoverContent>
    </Popover>
  )
}
