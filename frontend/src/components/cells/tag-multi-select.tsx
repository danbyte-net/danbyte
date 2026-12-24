import { useMemo, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Check, ChevronsUpDown, Plus, X } from "lucide-react"

import { api } from "@/lib/api"
import type { Tag, TagOption } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { useFieldControlProps } from "@/components/ui/field-control"
import { apiErrorToast } from "@/lib/api-toast"
import { TagBadge } from "@/components/cells/tag-badge"
import { ColorBadge } from "@/components/cells/color-badge"
import { GlobalTagChip } from "@/components/cells/global-tag-chip"
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { cn } from "@/lib/utils"

// Tag multi-select powered by shadcn's Combobox pattern (Command + Popover).
// Renders the selected tags inline as a row of removable colored chips,
// with the picker trigger at the end. Plain controlled state - pass
// `value` (tag IDs) and `onChange`.

export interface TagMultiSelectProps {
  options: TagOption[]
  value: number[]
  onChange: (next: number[]) => void
  className?: string
  placeholder?: string
  /** The object's tags as it was loaded: one a rule set can't be taken off here. */
  current?: Tag[]
  /** Offer to make a tag of a name nobody uses yet. */
  creatable?: boolean
}

export function TagMultiSelect({
  options,
  value,
  onChange,
  className,
  placeholder = "Add tags…",
  current,
  creatable = false,
}: TagMultiSelectProps) {
  const [open, setOpen] = useState(false)
  const valueSet = useMemo(() => new Set(value), [value])
  const byRule = new Map(
    (current ?? []).filter((t) => t.automatic).map((t) => [t.id, t])
  )
  const selected = options.filter(
    (o) => valueSet.has(o.id) && !byRule.has(o.id)
  )
  const [search, setSearch] = useState("")
  const name = search.trim()
  const isNew =
    creatable &&
    name !== "" &&
    !options.some((o) => o.name.toLowerCase() === name.toLowerCase())
  const fieldProps = useFieldControlProps({}, { withOwnText: true })

  function toggle(id: number) {
    const next = valueSet.has(id)
      ? value.filter((v) => v !== id)
      : [...value, id]
    onChange(next)
  }

  return (
    <div className={cn("flex flex-wrap items-center gap-1.5", className)}>
      {[...byRule.values()].map((t) => (
        <span key={t.id} className="inline-flex items-center gap-1.5">
          <TagBadge tag={t} />
          <RuleLinks tag={t} />
        </span>
      ))}
      {selected.map((t) => (
        <span key={t.id} className="inline-flex items-center gap-1">
          <ColorBadge
            name={t.name}
            color={t.color || undefined}
            suffix={
              <button
                type="button"
                onClick={() => toggle(t.id)}
                className="-mr-0.5 inline-flex h-3 w-3 items-center justify-center rounded-full hover:bg-black/10 dark:hover:bg-white/10"
                aria-label={`Remove ${t.name}`}
              >
                <X className="h-2.5 w-2.5" />
              </button>
            }
          />
          {t.is_global && <GlobalTagChip />}
        </span>
      ))}

      <Popover modal open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            {...fieldProps}
            type="button"
            variant="outline"
            size="sm"
            className="h-6 px-2 text-[11px]"
          >
            <ChevronsUpDown className="mr-1 h-3 w-3" />
            {placeholder}
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-64 p-0">
          <Command>
            <CommandInput
              placeholder={creatable ? "Search or add a tag…" : "Search tags…"}
              className="h-8 text-xs"
              value={search}
              onValueChange={setSearch}
            />
            <CommandList>
              <CommandEmpty>{isNew ? null : "No tags."}</CommandEmpty>
              {isNew && (
                <CreateTag
                  name={name}
                  onDone={(tag) => {
                    onChange([...value, tag.id])
                    setSearch("")
                    setOpen(false)
                  }}
                />
              )}
              <CommandGroup>
                {options.map((t) => {
                  if (byRule.has(t.id)) return null
                  const isSel = valueSet.has(t.id)
                  return (
                    <CommandItem
                      key={t.id}
                      // Distinct for a global tag and a tenant tag of one name.
                      value={t.is_global ? `${t.name} global` : t.name}
                      onSelect={() => toggle(t.id)}
                      className="gap-2"
                    >
                      <Check
                        className={cn(
                          "h-3.5 w-3.5",
                          isSel ? "opacity-100" : "opacity-0"
                        )}
                      />
                      <ColorBadge name={t.name} color={t.color || undefined} />
                      {t.is_global && <GlobalTagChip className="ml-auto" />}
                    </CommandItem>
                  )
                })}
              </CommandGroup>
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
    </div>
  )
}

/** Makes the tag that was typed and nobody uses yet. */
function CreateTag({
  name,
  onDone,
}: {
  name: string
  onDone: (tag: Tag) => void
}) {
  const qc = useQueryClient()
  const create = useMutation({
    mutationFn: () =>
      api<Tag>("/api/tags/", {
        method: "POST",
        body: JSON.stringify({ name }),
      }),
    onSuccess: async (tag) => {
      await qc.invalidateQueries({ queryKey: ["tags-picker"] })
      void qc.invalidateQueries({ queryKey: ["tags"] })
      onDone(tag)
    },
    onError: (err) => apiErrorToast(err),
  })
  return (
    <CommandGroup forceMount>
      <CommandItem
        forceMount
        value={`new ${name}`}
        disabled={create.isPending}
        onSelect={() => create.mutate()}
      >
        <Plus className="h-3.5 w-3.5" />
        Add tag “{name}”
      </CommandItem>
    </CommandGroup>
  )
}

/** To the rule that set a tag: there a host can be left out. */
function RuleLinks({ tag }: { tag: Tag }) {
  return tag.automatic?.rules.map((r) => (
    <Link
      key={r.id}
      to={r.kind === "tag_rule" ? "/tag-rules/$id" : "/compliance-rules/$id"}
      params={{ id: r.id }}
      search={
        (r.kind === "tag_rule" ? { tab: "hosts" } : { tab: "results" }) as never
      }
      className="link text-[12px]"
    >
      {r.name}
    </Link>
  ))
}
