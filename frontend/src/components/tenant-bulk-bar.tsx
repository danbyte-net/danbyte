import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Pencil, Trash2, X } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { BackgroundRun, Tenant, TenantGroup } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { refreshTenants } from "@/components/tenant-deleting"
import { Button } from "@/components/ui/button"
import { Combobox } from "@/components/ui/combobox"
import { Label } from "@/components/ui/label"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { apiErrorToast } from "@/lib/api-toast"

// The Select primitive disallows an empty SelectItem value, so "leave
// unchanged" rides on a sentinel and maps back to "" in state.
const KEEP = "__keep__"

export interface TenantBulkBarProps {
  selected: Tenant[]
  onCleared: () => void
}

/** A button that is off while the selection holds tenants it may not touch,
 * and says which. */
function ForAll({
  not,
  verb,
  children,
}: {
  not: Tenant[]
  verb: "change" | "delete"
  children: React.ReactNode
}) {
  if (not.length === 0) return children
  const names = not.slice(0, 5).map((t) => t.name)
  if (not.length > names.length) names.push(`${not.length - names.length} more`)
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span tabIndex={0} className="inline-flex rounded-md">
          {children}
        </span>
      </TooltipTrigger>
      <TooltipContent>
        You don't have permission to {verb}: {names.join(", ")}
      </TooltipContent>
    </Tooltip>
  )
}

export function TenantBulkBar({ selected, onCleared }: TenantBulkBarProps) {
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [editOpen, setEditOpen] = useState(false)
  if (selected.length === 0) return null
  const ids = selected.map((t) => t.id)
  const notEdit = selected.filter((t) => t.permissions?.change === false)
  const notDelete = selected.filter((t) => t.permissions?.delete === false)
  return (
    <>
      <div className="pointer-events-none fixed inset-x-0 bottom-4 z-40 flex justify-center">
        <div className="pointer-events-auto flex items-center gap-2 rounded-lg border border-border bg-popover px-2 py-1.5 text-popover-foreground shadow-lg">
          <span className="pl-2 text-xs font-medium text-foreground">
            {selected.length} selected
          </span>
          <span className="h-4 w-px bg-border" />
          <ForAll not={notEdit} verb="change">
            <Button
              writes="POST /api/tenants/bulk-update/"
              size="sm"
              variant="ghost"
              className="h-7 px-2"
              disabled={notEdit.length > 0}
              onClick={() => setEditOpen(true)}
            >
              <Pencil className="mr-1 h-3 w-3" /> Edit
            </Button>
          </ForAll>
          <ForAll not={notDelete} verb="delete">
            <Button
              writes="POST /api/tenants/bulk-delete/"
              size="sm"
              variant="ghost"
              className="h-7 px-2 text-destructive hover:text-destructive"
              disabled={notDelete.length > 0}
              onClick={() => setDeleteOpen(true)}
            >
              <Trash2 className="mr-1 h-3 w-3" /> Delete
            </Button>
          </ForAll>
          <Button
            size="sm"
            variant="ghost"
            className="h-7 w-7 p-0"
            onClick={onCleared}
            title="Clear selection"
          >
            <X className="h-3 w-3" />
          </Button>
        </div>
      </div>

      <BulkEditDialog
        ids={ids}
        open={editOpen}
        onOpenChange={setEditOpen}
        onDone={onCleared}
      />
      <BulkDeleteConfirm
        selected={selected}
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        onDone={onCleared}
      />
    </>
  )
}

function BulkEditDialog({
  ids,
  open,
  onOpenChange,
  onDone,
}: {
  ids: string[]
  open: boolean
  onOpenChange: (open: boolean) => void
  onDone: () => void
}) {
  const qc = useQueryClient()
  // "" = leave unchanged; "__none__" = clear the group.
  const [group, setGroup] = useState("")
  const [active, setActive] = useState("")

  const groupsQuery = useQuery({
    queryKey: ["tenant-groups"],
    queryFn: () => apiAll<TenantGroup>("/api/tenant-groups/"),
    enabled: open,
  })
  const groups = groupsQuery.data?.results ?? []

  const m = useMutation({
    mutationFn: () => {
      const fields: Record<string, unknown> = {}
      if (group === "__none__") fields.group_id = null
      else if (group) fields.group_id = group
      if (active) fields.is_active = active === "active"
      return api<{ updated: number }>("/api/tenants/bulk-update/", {
        method: "POST",
        body: JSON.stringify({ ids, fields }),
      })
    },
    onSuccess: (res) => {
      toast.success(
        `Updated ${res.updated} tenant${res.updated === 1 ? "" : "s"}.`
      )
      qc.invalidateQueries({ queryKey: ["tenants"] })
      onOpenChange(false)
      onDone()
    },
    onError: (err) => apiErrorToast(err),
  })

  const nothing = !group && !active

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>Edit {ids.length} tenants</DialogTitle>
        </DialogHeader>
        <div className="grid gap-4">
          <div className="grid gap-1.5">
            <Label className="text-xs">Tenant group</Label>
            <Combobox
              aria-label="Tenant group"
              value={group || KEEP}
              onChange={(v) => setGroup(!v || v === KEEP ? "" : v)}
              options={[
                { value: KEEP, label: "Leave unchanged" },
                { value: "__none__", label: "No group (clear)" },
                ...groups.map((g) => ({ value: g.id, label: g.name })),
              ]}
              searchPlaceholder="Search groups…"
              emptyText="No matches."
            />
          </div>
          <div className="grid gap-1.5">
            <Label className="text-xs">Status</Label>
            <Select
              value={active || KEEP}
              onValueChange={(v) => setActive(v === KEEP ? "" : v)}
            >
              <SelectTrigger aria-label="Status" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={KEEP}>Leave unchanged</SelectItem>
                <SelectItem value="active">Active</SelectItem>
                <SelectItem value="inactive">Inactive</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            writes="POST /api/tenants/bulk-update/"
            disabled={nothing || m.isPending}
            onClick={() => m.mutate()}
          >
            {m.isPending ? "Saving…" : "Apply"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function BulkDeleteConfirm({
  selected,
  open,
  onOpenChange,
  onDone,
}: {
  selected: Tenant[]
  open: boolean
  onOpenChange: (open: boolean) => void
  onDone: () => void
}) {
  const qc = useQueryClient()
  const ids = selected.map((t) => t.id)
  const totalObjects = selected.reduce(
    (n, t) =>
      n +
      (t.site_count ?? 0) +
      (t.prefix_count ?? 0) +
      (t.vlan_count ?? 0) +
      (t.ip_count ?? 0),
    0
  )
  const m = useMutation({
    mutationFn: () =>
      api<{
        deleted: number
        /** The large ones, each deleted by a run of its own. */
        runs: BackgroundRun[]
        failed: { id: string; name: string; detail: string }[]
      }>("/api/tenants/bulk-delete/", {
        method: "POST",
        body: JSON.stringify({ ids }),
      }),
    onSuccess: ({ deleted, runs, failed }) => {
      const some = (n: number) => `${n} tenant${n === 1 ? "" : "s"}`
      if (deleted) toast.success(`Deleted ${some(deleted)}.`)
      if (runs.length)
        toast.info(
          `Deleting ${runs.length === 1 ? runs[0].title : some(runs.length)}. You get a notification.`
        )
      for (const f of failed) toast.error(`${f.name}: ${f.detail}`)
      refreshTenants(qc)
      onOpenChange(false)
      onDone()
    },
    onError: (err) => apiErrorToast(err),
  })

  const sample = selected.slice(0, 6).map((t) => t.name)
  const extra = Math.max(0, ids.length - sample.length)
  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            Delete {ids.length} tenant{ids.length === 1 ? "" : "s"}?
          </AlertDialogTitle>
          <AlertDialogDescription>
            This permanently deletes each tenant and{" "}
            <strong>everything it owns</strong>
            {totalObjects > 0
              ? ` - about ${totalObjects.toLocaleString()} sites/prefixes/VLANs/IPs plus all other records`
              : ""}
            . This can't be undone.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <ul className="rounded-md bg-muted/40 px-3 py-2 text-xs text-foreground">
          {sample.map((s) => (
            <li key={s}>{s}</li>
          ))}
          {extra > 0 && (
            <li className="text-muted-foreground">…and {extra} more</li>
          )}
        </ul>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={m.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            writes="POST /api/tenants/bulk-delete/"
            variant="destructive"
            disabled={m.isPending}
            onClick={(e) => {
              e.preventDefault()
              m.mutate()
            }}
          >
            {m.isPending ? "Deleting…" : `Delete ${ids.length}`}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
