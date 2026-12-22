import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import { Check, FileStack, Plus } from "lucide-react"

import { api } from "@/lib/api"
import type { ChangeSet, Paginated } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { useWorkingSet } from "@/lib/change-set"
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

/** The top bar's way into a change set: pick an open one or start a new one. */
export function ChangeSetButton() {
  const { canDo } = useMe()
  const set = useWorkingSet()
  const work = useWorkIn()
  const nav = useNavigate()
  const [open, setOpen] = useState(false)
  const [adding, setAdding] = useState(false)
  const may = canDo("changeset", "change")
  const sets = useOpenChangeSets(open && may)
  if (!may) return null
  const rows = sets.data?.results ?? []
  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <Tooltip>
          <TooltipTrigger asChild>
            <PopoverTrigger asChild>
              <Button variant="ghost" size="icon" aria-label="Change sets">
                <FileStack className="h-4 w-4" />
              </Button>
            </PopoverTrigger>
          </TooltipTrigger>
          <TooltipContent side="bottom" variant="panel">
            Change sets
          </TooltipContent>
        </Tooltip>
        <PopoverContent align="end" className="w-72 gap-0 p-0">
          <Command>
            {rows.length > 7 && (
              <CommandInput placeholder="Search change sets…" />
            )}
            <CommandList>
              {rows.length > 0 && (
                <CommandGroup heading="Work in">
                  {rows.map((r) => (
                    <CommandItem
                      key={r.id}
                      value={`${r.name} ${r.id}`}
                      aria-current={r.id === set?.id || undefined}
                      onSelect={() => {
                        setOpen(false)
                        if (r.id !== set?.id) work(r)
                      }}
                    >
                      <span className="min-w-0 flex-1 truncate">{r.name}</span>
                      <span className="num text-xs text-muted-foreground">
                        {changeCount(r)}
                      </span>
                      {r.id === set?.id && (
                        <Check className="size-4 shrink-0" />
                      )}
                    </CommandItem>
                  ))}
                </CommandGroup>
              )}
              {rows.length > 0 && <CommandSeparator />}
              <CommandGroup>
                {canDo("changeset", "add") && (
                  <CommandItem
                    value="__new"
                    onSelect={() => {
                      setOpen(false)
                      setAdding(true)
                    }}
                  >
                    <Plus className="size-4 shrink-0" />
                    New change set
                  </CommandItem>
                )}
                <CommandItem
                  value="__all"
                  onSelect={() => {
                    setOpen(false)
                    void nav({ to: "/change-sets" })
                  }}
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
