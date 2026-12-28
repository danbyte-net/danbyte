import { useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Plus, X } from "lucide-react"
import { toast } from "sonner"

import type { SiteAccessDirectory, SiteAccessMapping } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { FormCombobox, FormText } from "@/components/forms"
import { QueryError } from "@/components/query-error"

import {
  addDirectoryMapping,
  removeDirectoryMapping,
  useSiteAccessDirectory,
} from "./site-access"

type Group = SiteAccessDirectory["groups"][number]

const KEY = ["site-access"]

/** A site's Access tab: the directory and SSO groups whose members join the
 * site's local IT group and Head office at sign-in. Hidden when no directory
 * or SSO provider is set up that the caller may manage. */
export function SiteDirectoryGroups({ siteId }: { siteId: string }) {
  const q = useSiteAccessDirectory(siteId)
  const [adding, setAdding] = useState(false)
  if (q.isError) return <QueryError error={q.error} />
  const data = q.data
  if (!data || !data.groups.length) return null
  const mapped = data.groups.some((g) => g.mappings.length)
  if (!data.sources.length && !mapped) return null
  return (
    <section className="space-y-2" aria-label="Directory groups">
      <div className="flex items-center gap-3">
        <h3 className="text-sm font-medium whitespace-nowrap">
          Directory groups
        </h3>
        {data.sources.length > 0 && (
          <Button
            size="sm"
            variant="outline"
            className="ml-auto shrink-0"
            onClick={() => setAdding(true)}
          >
            <Plus className="h-3.5 w-3.5" /> Add mapping
          </Button>
        )}
      </div>
      <ul className="divide-y divide-border rounded-lg border border-border">
        {data.groups.map((g) => (
          <GroupRow key={g.id} group={g} />
        ))}
      </ul>
      {adding && (
        <AddMappingDialog data={data} onClose={() => setAdding(false)} />
      )}
    </section>
  )
}

function GroupRow({ group }: { group: Group }) {
  return (
    <li className="flex items-start gap-3 px-3 py-2">
      <Link
        to="/groups/$id/edit"
        params={{ id: String(group.id) }}
        className="link w-40 shrink-0 truncate pt-0.5 text-[13px] font-medium"
      >
        {group.name}
      </Link>
      <div className="flex min-w-0 flex-1 flex-wrap gap-1.5">
        {group.mappings.length ? (
          group.mappings.map((m) => <MappingChip key={m.id} mapping={m} />)
        ) : (
          <span className="pt-0.5 text-xs text-muted-foreground">None</span>
        )}
      </div>
    </li>
  )
}

function MappingChip({ mapping }: { mapping: SiteAccessMapping }) {
  const qc = useQueryClient()
  const m = useMutation({
    mutationFn: () => removeDirectoryMapping(mapping.id),
    onSuccess: () => {
      toast.success("Removed")
      void qc.invalidateQueries({ queryKey: KEY })
    },
    onError: (e) => apiErrorToast(e),
  })
  return (
    <Badge variant="secondary" className="max-w-full gap-1 pr-0.5">
      <Tooltip>
        <TooltipTrigger asChild>
          <span className="min-w-0 truncate font-mono">{mapping.value}</span>
        </TooltipTrigger>
        <TooltipContent variant="default">
          {mapping.source_name}: {mapping.value}
        </TooltipContent>
      </Tooltip>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            size="icon-xs"
            variant="ghost"
            className="size-4"
            aria-label={`Remove ${mapping.value}`}
            disabled={m.isPending}
            onClick={() => m.mutate()}
          >
            <X className="size-3" />
          </Button>
        </TooltipTrigger>
        <TooltipContent variant="default">Remove</TooltipContent>
      </Tooltip>
    </Badge>
  )
}

function AddMappingDialog({
  data,
  onClose,
}: {
  data: SiteAccessDirectory
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [source, setSource] = useState<string | null>(
    data.sources[0]?.id ?? null
  )
  const [group, setGroup] = useState<string | null>(
    String(data.groups[0]?.id ?? "")
  )
  const [value, setValue] = useState("")
  const kind = data.sources.find((s) => s.id === source)?.kind
  const m = useMutation({
    mutationFn: () =>
      addDirectoryMapping({
        source: source ?? "",
        group_id: Number(group),
        value: value.trim(),
      }),
    onSuccess: () => {
      toast.success("Mapped")
      void qc.invalidateQueries({ queryKey: KEY })
      onClose()
    },
    onError: (e) => apiErrorToast(e),
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>Add mapping</DialogTitle>
        </DialogHeader>
        <form
          className="grid min-w-0 gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            m.mutate()
          }}
        >
          <FormCombobox
            label="Source"
            required
            value={source}
            onChange={setSource}
            options={data.sources.map((s) => ({ value: s.id, label: s.name }))}
          />
          <FormCombobox
            label="Group"
            required
            value={group}
            onChange={setGroup}
            options={data.groups.map((g) => ({
              value: String(g.id),
              label: g.name,
            }))}
          />
          <FormText
            label={kind === "sso" ? "SSO group" : "Directory group DN"}
            mono
            required
            autoFocus
            placeholder={kind === "sso" ? "Group name or id" : "CN=…,OU=…,DC=…"}
            value={value}
            onChange={setValue}
          />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={!source || !group || !value.trim() || m.isPending}
            >
              {m.isPending ? "Adding…" : "Add"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
