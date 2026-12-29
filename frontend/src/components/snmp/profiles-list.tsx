import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import type { ColumnDef } from "@tanstack/react-table"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  MacVlanContexts,
  SnmpProfileOption,
  SnmpProfileParams,
} from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { KeptBy } from "@/components/kept-by"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Field, FormCheckbox } from "@/components/forms"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Badge } from "@/components/ui/badge"
import { ComponentDeleteDialog } from "@/components/component-delete-dialog"
import { DataTable, SortHeader } from "@/components/data-table"
import { actionsColumn } from "@/components/columns/actions-column"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { ListPageShell } from "@/components/list-page-shell"
import { apiErrorToast } from "@/lib/api-toast"

type Version = "v1" | "v2c" | "v3"

/** The params this form edits; the rest ride along untouched. */
const KEEP = "Leave empty to keep the saved value"

const FORM_PARAMS = [
  "username",
  "auth_proto",
  "priv_proto",
  "mac_vlan_contexts",
]

const PER_VLAN_OPTIONS: { value: MacVlanContexts; label: string }[] = [
  { value: "auto", label: "Auto" },
  { value: "always", label: "Always" },
  { value: "off", label: "Off" },
]

/** SNMP communities and users that devices share. */
export function SnmpProfiles() {
  // Every other settings page guards in-component; this one relied on the
  // hidden nav link + backend RBAC only - close the gap.
  const { canManage, isLoading: meLoading } = useMe()
  const qc = useQueryClient()
  const list = useQuery({
    queryKey: ["snmp-profiles"],
    queryFn: () => apiAll<SnmpProfileOption>("/api/monitoring/snmp-profiles/"),
  })

  const [editingId, setEditingId] = useState<string | null>(null)
  const [name, setName] = useState("")
  const [version, setVersion] = useState<Version>("v2c")
  const [community, setCommunity] = useState("")
  const [username, setUsername] = useState("")
  const [authProto, setAuthProto] = useState("sha256")
  const [authKey, setAuthKey] = useState("")
  const [privProto, setPrivProto] = useState("aes")
  const [privKey, setPrivKey] = useState("")
  const [isDefault, setIsDefault] = useState(false)
  // MAC tracking (#284): whether per-VLAN MAC tables are read.
  const [perVlan, setPerVlan] = useState<MacVlanContexts>("auto")
  // Params set over the API that the form has no field for (mac_max_vlans,
  // mac_budget_s, a port) - an edit must not drop them.
  const [otherParams, setOtherParams] = useState<SnmpProfileParams>({})

  const [open, setOpen] = useState(false)
  const [deleting, setDeleting] = useState<SnmpProfileOption | null>(null)
  // The dialog keeps its title while it closes.
  const [editingName, setEditingName] = useState("")

  const reset = () => {
    setOpen(false)
    setEditingId(null)
    setPerVlan("auto")
    setOtherParams({})
    setName("")
    setCommunity("")
    setUsername("")
    setAuthKey("")
    setPrivKey("")
    setIsDefault(false)
    setVersion("v2c")
    setAuthProto("sha256")
    setPrivProto("aes")
  }

  const startEdit = (p: SnmpProfileOption) => {
    setOpen(true)
    setEditingId(p.id)
    setEditingName(p.name)
    setName(p.name)
    setVersion((p.version as Version) || "v2c")
    setIsDefault(p.is_default)
    // Non-secret v3 params can be pre-filled; secrets are write-only, so the key
    // fields stay blank and are only sent when the user types a new value.
    setUsername(p.params?.username ?? "")
    setAuthProto(p.params?.auth_proto ?? "sha")
    setPrivProto(p.params?.priv_proto ?? "aes")
    setPerVlan(p.params?.mac_vlan_contexts ?? "auto")
    setOtherParams(
      Object.fromEntries(
        Object.entries(p.params ?? {}).filter(([k]) => !FORM_PARAMS.includes(k))
      )
    )
    setCommunity("")
    setAuthKey("")
    setPrivKey("")
  }

  const save = useMutation({
    mutationFn: () => {
      const params: SnmpProfileParams = {
        ...otherParams,
        mac_vlan_contexts: perVlan,
      }
      const secret_params: Record<string, unknown> = {}
      if (version === "v3") {
        params.username = username
        params.auth_proto = authProto
        params.priv_proto = privProto
        if (authKey) secret_params.auth_key = authKey
        if (privKey) secret_params.priv_key = privKey
      } else if (community) {
        secret_params.community = community
      }
      const body: Record<string, unknown> = {
        name,
        version,
        params,
        is_default: isDefault,
      }
      // Only send secrets when the user actually entered one - otherwise an edit
      // would wipe the encrypted credential. (On create, v2c needs a community.)
      if (Object.keys(secret_params).length > 0)
        body.secret_params = secret_params
      return editingId
        ? api<SnmpProfileOption>(
            `/api/monitoring/snmp-profiles/${editingId}/`,
            {
              method: "PATCH",
              body: JSON.stringify(body),
            }
          )
        : api<SnmpProfileOption>("/api/monitoring/snmp-profiles/", {
            method: "POST",
            body: JSON.stringify({ ...body, secret_params }),
          })
    },
    onSuccess: () => {
      toast.success(editingId ? "Saved" : "SNMP profile created")
      qc.invalidateQueries({ queryKey: ["snmp-profiles"] })
      reset()
    },
    onError: (e) => apiErrorToast(e),
  })

  const profiles = list.data?.results ?? []

  const columns: ColumnDef<SnmpProfileOption>[] = [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row: { original: p } }) => (
        <span className="inline-flex items-center gap-2">
          <span className="font-medium">{p.name}</span>
          {p.is_default && <Badge variant="success">Default</Badge>}
          {!p.has_secrets && (
            <Badge variant="destructive">No community or keys</Badge>
          )}
        </span>
      ),
    },
    {
      id: "version",
      accessorKey: "version",
      header: ({ column }) => <SortHeader column={column} label="Version" />,
      cell: ({ row }) => (
        <Badge variant="secondary">{row.original.version}</Badge>
      ),
    },
    actionsColumn<SnmpProfileOption>({
      onEdit: startEdit,
      onDelete: setDeleting,
      edits: "PATCH /api/monitoring/snmp-profiles/{}/",
      removes: "DELETE /api/monitoring/snmp-profiles/{}/",
    }),
  ]

  if (meLoading)
    return <p className="text-sm text-muted-foreground">Loading…</p>
  if (!canManage)
    return (
      <p className="text-sm text-muted-foreground">
        Only tenant administrators can open this page.
      </p>
    )

  return (
    <>
      <ListPageShell
        title="SNMP profiles"
        count={profiles.length}
        add={
          <Button
            writes="POST /api/monitoring/snmp-profiles/"
            size="sm"
            onClick={() => {
              reset()
              setOpen(true)
            }}
          >
            Add profile
          </Button>
        }
        query={list}
      >
        <DataTable
          data={profiles}
          columns={columns}
          tableId="snmp-profiles"
          flexColumn="name"
        />
      </ListPageShell>

      <Dialog open={open} onOpenChange={(o) => !o && reset()}>
        <DialogContent size="lg">
          <DialogHeader>
            <DialogTitle>
              {editingId ? `Edit ${editingName}` : "Add SNMP profile"}
            </DialogTitle>
          </DialogHeader>
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault()
              if (name) save.mutate()
            }}
          >
            <div className="grid grid-cols-2 gap-3">
              <Field label="Name">
                <Input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Prod read-only"
                />
              </Field>
              <Field label="Version">
                <Select
                  value={version}
                  onValueChange={(v) => setVersion(v as Version)}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="v2c">v2c</SelectItem>
                    <SelectItem value="v1">v1</SelectItem>
                    <SelectItem value="v3">v3</SelectItem>
                  </SelectContent>
                </Select>
              </Field>
            </div>

            {version === "v3" ? (
              <div className="grid gap-3">
                <Field label="Username">
                  <Input
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                  />
                </Field>
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Auth protocol">
                    <Select value={authProto} onValueChange={setAuthProto}>
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {["sha256", "sha512", "sha", "md5"].map((p) => (
                          <SelectItem key={p} value={p}>
                            {p}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </Field>
                  <Field label="Auth key" hint={editingId ? KEEP : undefined}>
                    <Input
                      type="password"
                      value={authKey}
                      onChange={(e) => setAuthKey(e.target.value)}
                    />
                  </Field>
                  <Field label="Privacy protocol">
                    <Select value={privProto} onValueChange={setPrivProto}>
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {["aes", "aes256", "des"].map((p) => (
                          <SelectItem key={p} value={p}>
                            {p}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </Field>
                  <Field
                    label="Privacy key"
                    hint={editingId ? KEEP : undefined}
                  >
                    <Input
                      type="password"
                      value={privKey}
                      onChange={(e) => setPrivKey(e.target.value)}
                    />
                  </Field>
                </div>
              </div>
            ) : (
              <Field label="Community" hint={editingId ? KEEP : undefined}>
                <Input
                  type="password"
                  value={community}
                  onChange={(e) => setCommunity(e.target.value)}
                  placeholder={editingId ? undefined : "public"}
                />
              </Field>
            )}

            <KeptBy inDatabase />

            <div className="grid grid-cols-2 gap-3">
              <Field
                label="MAC table per VLAN"
                info="Some switches have one MAC table for each VLAN. Auto reads them if the switch lists them."
              >
                <Select
                  value={perVlan}
                  onValueChange={(v) => setPerVlan(v as MacVlanContexts)}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {PER_VLAN_OPTIONS.map((o) => (
                      <SelectItem key={o.value} value={o.value}>
                        {o.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
            </div>

            <FormCheckbox
              label="Default profile"
              checked={isDefault}
              onChange={setIsDefault}
              hint="Used for devices without their own profile."
            />

            <div className="flex justify-end gap-2">
              <Button
                type="button"
                size="sm"
                variant="secondary"
                onClick={reset}
              >
                Cancel
              </Button>
              <Button
                writes="POST /api/monitoring/snmp-profiles/"
                type="submit"
                size="sm"
                disabled={save.isPending || !name}
              >
                {save.isPending ? "Saving…" : editingId ? "Save" : "Create"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      <ComponentDeleteDialog
        endpoint="monitoring/snmp-profiles"
        queryKeys={[["snmp-profiles"]]}
        item={
          deleting
            ? { id: deleting.id, name: deleting.name, cable: null }
            : null
        }
        warning="Devices that use this profile then use the default profile."
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </>
  )
}
