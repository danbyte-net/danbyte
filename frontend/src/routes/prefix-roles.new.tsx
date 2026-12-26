import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { EditPageShell } from "@/components/edit-page-shell"
import { PrefixRoleForm } from "@/components/prefix-role-form"

export const Route = createFileRoute("/prefix-roles/new")({
  component: NewPrefixRolePage,
})

function NewPrefixRolePage() {
  const nav = useNavigate()
  return (
    <EditPageShell
      crumbs={[
        { label: "Prefix roles", to: "/prefix-roles" },
        { label: "Add" },
      ]}
      title="Add prefix role"
    >
      <PrefixRoleForm
        onSaved={(r) => nav({ to: "/prefix-roles/$id", params: { id: r.id } })}
        onCancel={() => nav({ to: "/prefix-roles" })}
      />
    </EditPageShell>
  )
}
