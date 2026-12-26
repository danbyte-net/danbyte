import { UserAvatar } from "@/components/user-avatar"
import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Pencil } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { DeliveryContacts } from "@/lib/api"
import { usePeople, usePeopleGroups } from "@/lib/people"
import { useMe } from "@/lib/use-me"
import {
  CheckList,
  FormFooter,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { KvCard, dash } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

/** Who a site tells about deliveries to it, beside its local IT
 * (docs/features/deliveries.md#who-is-told). */
export function DeliveryContactsCard({
  siteId,
  siteName,
}: {
  siteId: string
  siteName: string
}) {
  const { canDo } = useMe()
  const [editing, setEditing] = useState(false)
  const q = useQuery({
    queryKey: ["delivery-contacts", siteId],
    queryFn: () => api<DeliveryContacts>(`/api/deliveries/contacts/${siteId}/`),
    enabled: canDo("delivery", "view"),
    retry: false,
  })
  const c = q.data
  if (!c) return null
  const names = (xs: string[]) => (xs.length ? xs.join(", ") : dash)
  return (
    <div className="relative">
      <KvCard
        title="Deliveries"
        rows={[
          { label: "Told", value: `${c.told}` },
          {
            label: "People",
            value: names(c.users.map((u) => u.display_name)),
          },
          { label: "Groups", value: names(c.groups.map((g) => g.name)) },
          { label: "Mailbox", value: c.mailbox || dash },
        ]}
      />
      {c.can_change && (
        <Button
          writes="PUT /api/deliveries/contacts/{}/"
          size="icon"
          variant="ghost"
          className="absolute top-0 right-0 h-6 w-6"
          aria-label="Edit who is told"
          onClick={() => setEditing(true)}
        >
          <Pencil className="h-3 w-3" />
        </Button>
      )}
      {editing && (
        <ContactsDialog
          siteId={siteId}
          siteName={siteName}
          contacts={c}
          onClose={() => setEditing(false)}
        />
      )}
    </div>
  )
}

function ContactsDialog({
  siteId,
  siteName,
  contacts,
  onClose,
}: {
  siteId: string
  siteName: string
  contacts: DeliveryContacts
  onClose: () => void
}) {
  const qc = useQueryClient()
  const people = usePeople()
  const groups = usePeopleGroups()
  const [userIds, setUserIds] = useState(contacts.users.map((u) => u.id))
  const [groupIds, setGroupIds] = useState(contacts.groups.map((g) => g.id))
  const [mailbox, setMailbox] = useState(contacts.mailbox)
  const { fieldErrors, handleApiError } = useFieldErrors()
  const save = useMutation({
    mutationFn: () =>
      api<DeliveryContacts>(`/api/deliveries/contacts/${siteId}/`, {
        method: "PUT",
        body: JSON.stringify({ users: userIds, groups: groupIds, mailbox }),
      }),
    onSuccess: (r) => {
      qc.setQueryData(["delivery-contacts", siteId], r)
      toast.success("Saved")
      onClose()
    },
    onError: (e) => {
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="xl">
        <DialogHeader>
          <DialogTitle>Who is told</DialogTitle>
          <DialogDescription>Deliveries to {siteName}</DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
        >
          <div className="grid grid-cols-2 gap-4">
            <div className="grid content-start gap-1">
              <span className="text-[11px] font-medium whitespace-nowrap text-muted-foreground">
                People
              </span>
              {people.isLoading ? (
                <Loading />
              ) : (
                <CheckList
                  className="max-h-60 overflow-y-auto"
                  options={(people.data?.results ?? []).map((p) => ({
                    value: p.id,
                    label: p.display_name || p.username,
                    icon: (
                      <UserAvatar
                        name={p.display_name || p.username}
                        avatar={p.avatar}
                        id={p.id}
                        size="xs"
                      />
                    ),
                  }))}
                  value={userIds}
                  onChange={setUserIds}
                  empty="No people."
                />
              )}
              {fieldErrors.users && (
                <span className="text-[11px] text-destructive">
                  {fieldErrors.users}
                </span>
              )}
            </div>
            <div className="grid content-start gap-1">
              <span className="text-[11px] font-medium whitespace-nowrap text-muted-foreground">
                Groups
              </span>
              {groups.isLoading ? (
                <Loading />
              ) : (
                <CheckList
                  className="max-h-60 overflow-y-auto"
                  options={(groups.data?.results ?? []).map((g) => ({
                    value: g.id,
                    label: g.name,
                  }))}
                  value={groupIds}
                  onChange={setGroupIds}
                  empty="No groups."
                />
              )}
              {fieldErrors.groups && (
                <span className="text-[11px] text-destructive">
                  {fieldErrors.groups}
                </span>
              )}
            </div>
          </div>
          <FormText
            label="Shared mailbox"
            value={mailbox}
            onChange={setMailbox}
            placeholder="goods-in@example.com"
            error={fieldErrors.mailbox}
            info="Gets the facts only: no serials, addresses or links."
          />
          <FormFooter
            writes="PUT /api/deliveries/contacts/{}/"
            onCancel={onClose}
            submitting={save.isPending}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
