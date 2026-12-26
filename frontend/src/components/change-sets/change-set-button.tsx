import { useState } from "react"
import type { ReactElement } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link, useNavigate } from "@tanstack/react-router"
import {
  ChevronDown,
  Eye,
  FileStack,
  ListChecks,
  LogOut,
  Plus,
} from "lucide-react"

import { api } from "@/lib/api"
import type { ChangeSet, Paginated } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { lookAt, showLiveData, useView, useWorkingSet } from "@/lib/change-set"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Button } from "@/components/ui/button"
import {
  Command,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
} from "@/components/ui/command"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import {
  ChangeSetDialog,
  changeCount,
  useFreshPages,
  useWorkIn,
} from "@/components/change-sets/parts"

/** Open change sets, newest work first. */
export function useOpenChangeSets(enabled: boolean) {
  return useQuery({
    queryKey: ["change-sets", "open"],
    queryFn: () =>
      api<Paginated<ChangeSet>>(
        "/api/change-sets/?state=open,submitted,approved&page_size=100"
      ),
    enabled,
  })
}

/** The top bar's way into a change set: pick an open one or start a new one.
 * Gives way to the chip while this tab works in one. */
export function ChangeSetButton() {
  const { canDo } = useMe()
  const set = useWorkingSet()
  const view = useView()
  if (set || view || !canDo("changeset", "change")) return null
  return (
    <ChangeSetMenu tip="Change sets">
      <Button variant="ghost" size="icon" aria-label="Change sets">
        <FileStack className="h-4 w-4" />
      </Button>
    </ChangeSetMenu>
  )
}

/** The sign that this tab does not write live (#582), beside the search box:
 * the set's name and how much is in it. Its menu reviews, leaves or switches. */
export function ChangeSetChip() {
  const set = useWorkingSet()
  const view = useView()
  const detail = useWorkingSetDetail(set?.id)
  if (view?.readOnly) return <LookingChip name={view.name} id={view.id} />
  if (!set) return null
  const n = detail.data ? changeCount(detail.data) : null
  return (
    <div className="flex min-w-0 shrink items-center gap-1">
      <ViewSwitch />
      <ChangeSetMenu tip={`What you save goes into ${set.name}`}>
        <button
          type="button"
          role="status"
          aria-label={`Not live: working in ${set.name}`}
          className="flex h-8 max-w-72 min-w-0 shrink items-center gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-2.5 text-xs whitespace-nowrap text-amber-900 outline-none hover:bg-amber-500/20 focus-visible:ring-2 focus-visible:ring-ring dark:text-amber-200"
        >
          <FileStack className="size-3.5 shrink-0" />
          <span className="shrink-0 font-medium">Not live</span>
          <span className="min-w-0 truncate text-foreground">{set.name}</span>
          {!!n && <span className="num shrink-0 opacity-80">{n}</span>}
          <ChevronDown className="size-3 shrink-0 opacity-60" />
        </button>
      </ChangeSetMenu>
    </div>
  )
}

/** What the pages show while working in a set: live data one press away. */
function ViewSwitch() {
  const view = useView()
  const refresh = useFreshPages()
  return (
    <SegmentedTabs
      label="Pages show"
      className="shrink-0"
      items={[
        { value: "set", label: "With changes" },
        { value: "live", label: "Live" },
      ]}
      value={view ? "set" : "live"}
      onValueChange={(v) => {
        if ((v === "set") === !!view) return
        showLiveData(v === "live")
        refresh()
      }}
    />
  )
}

/** For who only looks at a set: a reviewer. */
function LookingChip({ name, id }: { name: string; id: string }) {
  const refresh = useFreshPages()
  return (
    <div
      role="status"
      className="flex h-8 max-w-96 min-w-0 shrink items-center gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 pr-1 pl-2.5 text-xs whitespace-nowrap text-amber-900 dark:text-amber-200"
    >
      <Eye className="size-3.5 shrink-0" />
      <span className="shrink-0 font-medium">Not live</span>
      <Link
        to="/change-sets/$id"
        params={{ id }}
        className="min-w-0 truncate text-foreground hover:underline"
      >
        {name}
      </Link>
      <Button
        variant="ghost"
        size="sm"
        className="h-6 px-2 text-xs"
        onClick={() => {
          lookAt(null)
          refresh()
        }}
      >
        Back to live
      </Button>
    </div>
  )
}

/** The set this tab works in, as the server has it. */
export function useWorkingSetDetail(id: string | undefined) {
  return useQuery({
    queryKey: ["change-set", id],
    queryFn: () => api<ChangeSet>(`/api/change-sets/${id}/`),
    enabled: !!id,
  })
}

const NOTE: Partial<Record<ChangeSet["state"], string>> = {
  approved: "Approved. Any change withdraws that.",
  submitted: "Waiting for approval. Any change takes it back.",
}

function ChangeSetMenu({
  tip,
  children,
}: {
  tip: string
  children: ReactElement
}) {
  const { canDo } = useMe()
  const set = useWorkingSet()
  const work = useWorkIn()
  const nav = useNavigate()
  const [open, setOpen] = useState(false)
  const [adding, setAdding] = useState(false)
  const sets = useOpenChangeSets(open)
  const detail = useWorkingSetDetail(set?.id)
  const others = (sets.data?.results ?? []).filter(
    // An undo takes no other changes, so there is nothing to work on in it.
    (r) => r.id !== set?.id && !r.origin
  )
  const note = detail.data && NOTE[detail.data.state]
  const pick = (run: () => void) => () => {
    setOpen(false)
    run()
  }
  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <Tooltip>
          <TooltipTrigger asChild>
            <PopoverTrigger asChild>{children}</PopoverTrigger>
          </TooltipTrigger>
          <TooltipContent side="bottom" variant="panel">
            {tip}
          </TooltipContent>
        </Tooltip>
        <PopoverContent align="end" className="w-72 gap-0 p-0">
          <Command>
            {others.length > 7 && (
              <CommandInput placeholder="Search change sets…" />
            )}
            <CommandList>
              {set && (
                <>
                  <CommandGroup heading={set.name}>
                    {note && (
                      <p className="px-2 pb-1.5 text-xs text-muted-foreground">
                        {note}
                      </p>
                    )}
                    <CommandItem
                      value="__review"
                      onSelect={pick(
                        () =>
                          void nav({
                            to: "/change-sets/$id",
                            params: { id: set.id },
                          })
                      )}
                    >
                      <ListChecks className="size-4 shrink-0" />
                      Review changes
                    </CommandItem>
                    <CommandItem
                      value="__leave"
                      onSelect={pick(() => work(null))}
                    >
                      <LogOut className="size-4 shrink-0" />
                      Leave change set
                    </CommandItem>
                  </CommandGroup>
                  <CommandSeparator />
                </>
              )}
              {others.length > 0 && (
                <>
                  <CommandGroup heading={set ? "Switch to" : "Work in"}>
                    {others.map((r) => (
                      <CommandItem
                        key={r.id}
                        value={`${r.name} ${r.id}`}
                        onSelect={pick(() => work(r))}
                      >
                        <span className="min-w-0 flex-1 truncate">
                          {r.name}
                        </span>
                        <span className="num text-xs text-muted-foreground">
                          {changeCount(r)}
                        </span>
                      </CommandItem>
                    ))}
                  </CommandGroup>
                  <CommandSeparator />
                </>
              )}
              <CommandGroup>
                {canDo("changeset", "add") && (
                  <CommandItem
                    value="__new"
                    onSelect={pick(() => setAdding(true))}
                  >
                    <Plus className="size-4 shrink-0" />
                    New change set
                  </CommandItem>
                )}
                <CommandItem
                  value="__all"
                  onSelect={pick(() => void nav({ to: "/change-sets" }))}
                >
                  <FileStack className="size-4 shrink-0" />
                  All change sets
                </CommandItem>
              </CommandGroup>
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
      {adding && <ChangeSetDialog onOpenChange={setAdding} />}
    </>
  )
}
