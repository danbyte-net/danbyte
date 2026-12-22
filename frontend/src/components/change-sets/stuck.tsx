import { useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { ApprovalKind, ApprovalStuck, UserAvatarInfo } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { CheckList } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { UserAvatar } from "@/components/user-avatar"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"

// Nobody can give an approval a rule asks for: why, and the way out for
// whoever may take it (docs/features/change-sets.md#nobody-can-approve).

const URL = "/api/change-sets/rules/"

type Group = { id: number; name: string }

/** Who may approve changed: the rules, the sets, and the access pages. */
function useAccessChanged() {
  const qc = useQueryClient()
  return () => {
    for (const key of [
      "approval-rules",
      "change-set",
      "change-sets",
      "groups",
      "group",
      "users",
      "object-permissions",
    ])
      void qc.invalidateQueries({ queryKey: [key] })
  }
}

export function Stuck({ stuck }: { stuck: ApprovalStuck }) {
  const [doing, setDoing] = useState<"allow" | "people" | null>(null)
  const { group, kind, fixes } = stuck
  return (
    // Not the row's own business: it may open or submit something.
    <span
      className="grid justify-items-start gap-1.5 text-[13px] whitespace-normal"
      onClick={(e) => e.stopPropagation()}
    >
      <span className="text-destructive">{stuck.text}</span>
      {stuck.ask && <span className="text-muted-foreground">{stuck.ask}</span>}
      {fixes.length > 0 && (
        <span className="flex flex-wrap gap-2">
          {fixes.includes("allow") && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setDoing("allow")}
            >
              Let this group approve
            </Button>
          )}
          {fixes.includes("rights") && (
            <Button type="button" variant="outline" size="sm" asChild>
              <Link to="/permissions/new">Give it rights</Link>
            </Button>
          )}
          {fixes.includes("people") && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setDoing("people")}
            >
              Add people
            </Button>
          )}
        </span>
      )}
      {doing === "allow" && group && kind && (
        <AllowDialog group={group} kind={kind} onClose={() => setDoing(null)} />
      )}
      {doing === "people" && group && (
        <PeopleDialog group={group} onClose={() => setDoing(null)} />
      )}
    </span>
  )
}

function Buttons({
  label,
  busy,
  pending,
  disabled,
  onClose,
}: {
  label: string
  busy: string
  pending: boolean
  disabled: boolean
  onClose: () => void
}) {
  return (
    <div className="mt-2 flex justify-end gap-2">
      <Button
        type="button"
        variant="ghost"
        onClick={onClose}
        disabled={pending}
      >
        Cancel
      </Button>
      <Button type="submit" disabled={disabled || pending}>
        {pending ? busy : label}
      </Button>
    </div>
  )
}

/** The right the group would get, in words, before it gets it. */
function AllowDialog({
  group,
  kind,
  onClose,
}: {
  group: Group
  kind: ApprovalKind
  onClose: () => void
}) {
  const changed = useAccessChanged()
  const q = useQuery({
    queryKey: ["approval-allow", group.id, kind],
    queryFn: () =>
      api<{ says: string[] | null }>(
        `${URL}allow/?group=${group.id}&kind=${kind}`
      ),
    staleTime: 0,
    gcTime: 0,
  })
  const save = useMutation({
    mutationFn: () =>
      api(`${URL}allow/`, {
        method: "POST",
        body: JSON.stringify({ group: group.id, kind, says: q.data?.says }),
      }),
    onSuccess: () => {
      toast.success(`${group.name} can approve now`)
      changed()
      onClose()
    },
    onError: (e) => {
      apiErrorToast(e)
      void q.refetch()
    },
  })
  const says = q.data?.says
  return (
    <Dialog open onOpenChange={(o) => !o && !save.isPending && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>Let {group.name} approve?</DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault()
            // Opened from the rule's form, which would take it for its own.
            e.stopPropagation()
            if (says && !save.isPending) save.mutate()
          }}
        >
          {q.isLoading && <Loading />}
          {q.isError && <QueryError error={q.error} />}
          {says && (
            <div className="grid gap-1 text-[13px]">
              <span>Everybody in the group gets the right to:</span>
              <ul className="list-disc pl-5">
                {says.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ul>
            </div>
          )}
          <Buttons
            label="Give this right"
            busy="Saving…"
            pending={save.isPending}
            disabled={!says}
            onClose={onClose}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

function PeopleDialog({
  group,
  onClose,
}: {
  group: Group
  onClose: () => void
}) {
  const changed = useAccessChanged()
  const [picked, setPicked] = useState<number[]>([])
  const [search, setSearch] = useState("")
  const q = useQuery({
    queryKey: ["approval-people", group.id],
    queryFn: () =>
      api<{
        people: { id: number; name: string; avatar: UserAvatarInfo | null }[]
        /** The other tenants the group has rights in. */
        elsewhere: string[]
      }>(`${URL}people/?group=${group.id}`),
    staleTime: 0,
  })
  const save = useMutation({
    mutationFn: () =>
      api(`${URL}people/`, {
        method: "POST",
        body: JSON.stringify({ group: group.id, users: picked }),
      }),
    onSuccess: () => {
      toast.success(
        `Added ${picked.length} ${picked.length === 1 ? "person" : "people"} to ${group.name}`
      )
      changed()
      onClose()
    },
    onError: (e) => apiErrorToast(e),
  })
  const needle = search.trim().toLowerCase()
  // Ticked ones stay in sight whatever is searched for.
  const shown = (q.data?.people ?? []).filter(
    (p) => picked.includes(p.id) || p.name.toLowerCase().includes(needle)
  )
  return (
    <Dialog open onOpenChange={(o) => !o && !save.isPending && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>Add people to {group.name}</DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault()
            e.stopPropagation()
            if (picked.length && !save.isPending) save.mutate()
          }}
        >
          {q.isLoading && <Loading />}
          {q.isError && <QueryError error={q.error} />}
          {q.data && (
            <>
              <Input
                aria-label="Search people"
                placeholder="Search people"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
              <CheckList
                options={shown.map((p) => ({
                  value: p.id,
                  label: p.name,
                  icon: (
                    <UserAvatar
                      name={p.name}
                      avatar={p.avatar}
                      id={p.id}
                      size="sm"
                    />
                  ),
                }))}
                value={picked}
                onChange={setPicked}
                empty={needle ? "Nobody by that name." : "Everybody is in it."}
              />
              <p className="text-[13px] text-muted-foreground">
                They get every right the group has
                {q.data.elsewhere.length > 0 &&
                  `, also in ${q.data.elsewhere.join(", ")}`}
                .
              </p>
            </>
          )}
          <Buttons
            label="Add"
            busy="Adding…"
            pending={save.isPending}
            disabled={!picked.length}
            onClose={onClose}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
