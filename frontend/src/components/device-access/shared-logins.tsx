import { useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { KeyRound } from "lucide-react"

import { api } from "@/lib/api"
import type { Paginated, SharedCredential } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { buildSharedCredentialColumns } from "@/components/columns/shared-credential-columns"
import { DataTable } from "@/components/data-table"
import { ListPageShell } from "@/components/list-page-shell"
import { RevealSharedLogin } from "@/components/logins/reveal-shared-login"
import { SHARED_LOGINS_URL } from "@/components/logins/set-login"
import {
  SharedLoginDelete,
  SharedLoginDialog,
} from "@/components/logins/shared-login-dialog"
import { Button } from "@/components/ui/button"

/** The logins Danbyte uses on many hosts. */
export function SharedLogins() {
  const { canDo, isLoading: meLoading } = useMe()
  const canView = canDo("sharedcredential", "view")
  const canAdd = canDo("sharedcredential", "add")
  const canEdit = canDo("sharedcredential", "change")
  const canDelete = canDo("sharedcredential", "delete")
  const canReveal = canDo("sharedcredential", "reveal")
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<SharedCredential | null>(null)
  const [deleting, setDeleting] = useState<SharedCredential | null>(null)

  const list = useQuery({
    queryKey: ["shared-credentials"],
    queryFn: () =>
      api<Paginated<SharedCredential>>(`${SHARED_LOGINS_URL}?page_size=500`),
    enabled: canView,
  })
  const rows = list.data?.results ?? []
  const columns = useMemo(
    () =>
      buildSharedCredentialColumns({
        onEdit: canEdit ? setEditing : undefined,
        onDelete: canDelete ? setDeleting : undefined,
        reveal: canReveal ? (c) => <RevealSharedLogin login={c} /> : undefined,
      }),
    [canEdit, canDelete, canReveal]
  )

  if (meLoading) return null
  if (!canView)
    return (
      <p className="text-sm text-muted-foreground">
        You don't have permission to see shared logins.
      </p>
    )
  return (
    <>
      <ListPageShell
        title="Shared logins"
        count={rows.length}
        add={
          canAdd && (
            <Button size="sm" onClick={() => setAdding(true)}>
              <KeyRound className="h-3.5 w-3.5" /> Add shared login
            </Button>
          )
        }
        query={list}
      >
        <DataTable
          data={rows}
          columns={columns}
          flexColumn="scope"
          tableId="shared-credentials"
          autoColumns={false}
        />
      </ListPageShell>
      <SharedLoginDialog
        credential={editing}
        open={adding || !!editing}
        onOpenChange={(o) => {
          if (!o) {
            setAdding(false)
            setEditing(null)
          }
        }}
      />
      <SharedLoginDelete
        credential={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </>
  )
}
