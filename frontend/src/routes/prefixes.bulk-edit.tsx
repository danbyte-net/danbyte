import { useState } from "react"
import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import {
  type BulkUpdateFields,
  type SiteOption,
  type StatusOption,
  type TagOption,
  type VRFOption,
} from "@/lib/api"
import { refreshPrefixes } from "@/lib/refresh-prefixes"
import { apiAll } from "@/lib/api-all"
import { usePrefixRoleOptions } from "@/components/prefix-role-select"
import { VlanPicker } from "@/components/vlan-picker"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { Combobox } from "@/components/ui/combobox"
import { TagMultiSelect } from "@/components/cells/tag-multi-select"
import { EditPageShell } from "@/components/edit-page-shell"
import { apiErrorToast } from "@/lib/api-toast"
import { sumOf } from "@/lib/bulk-batches"
import { bulkWrite } from "@/lib/bulk-write"

export const Route = createFileRoute("/prefixes/bulk-edit")({
  validateSearch: (s: Record<string, unknown>) => ({
    ids: typeof s.ids === "string" ? s.ids : "",
  }),
  component: BulkEditPrefixesPage,
})

const KEEP = "__keep__"
const NONE = "__none__"
/** VLAN: set to the one picked below (no change until one is). */
const SET = "__set__"

function BulkEditPrefixesPage() {
  const { ids: idsCsv } = Route.useSearch()
  const ids = idsCsv.split(",").filter(Boolean)
  const nav = useNavigate()
  const qc = useQueryClient()

  const [statusId, setStatusId] = useState<string>(KEEP)
  const [roleId, setRoleId] = useState<string>(KEEP)
  const [vrfId, setVrfId] = useState<string>(KEEP)
  const [siteId, setSiteId] = useState<string>(KEEP)
  const [vlanId, setVlanId] = useState<string>(KEEP)
  const [vlanPick, setVlanPick] = useState<string | null>(null)
  const [autoGateway, setAutoGateway] = useState<string>(KEEP)
  const [addTags, setAddTags] = useState<number[]>([])
  const [removeTags, setRemoveTags] = useState<number[]>([])

  const statuses = useQuery({
    queryKey: ["prefix-statuses-picker"],
    queryFn: () => apiAll<StatusOption>("/api/statuses/?available_to=prefix"),
    staleTime: 10 * 60_000,
  })
  // Global roles, and the local ones of the site the rows move to: a local
  // role labels only its own site's prefixes (the server checks each row).
  const roles = usePrefixRoleOptions(
    siteId === KEEP || siteId === NONE ? null : siteId
  )
  const vrfs = useQuery({
    queryKey: ["vrfs-picker"],
    queryFn: () => apiAll<VRFOption>("/api/vrfs/"),
    staleTime: 10 * 60_000,
  })
  const sites = useQuery({
    queryKey: ["sites-picker"],
    queryFn: () => apiAll<SiteOption>("/api/sites/"),
    staleTime: 10 * 60_000,
  })
  const tags = useQuery({
    queryKey: ["tags-picker"],
    queryFn: () => apiAll<TagOption>("/api/tags/"),
    staleTime: 10 * 60_000,
  })

  const back = () => nav({ to: "/prefixes" })

  const m = useMutation({
    mutationFn: async () => {
      const fields: BulkUpdateFields = {}
      if (statusId !== KEEP)
        fields.status_id = statusId === NONE ? null : statusId
      if (roleId !== KEEP) fields.role_id = roleId === NONE ? null : roleId
      if (vrfId !== KEEP) fields.vrf_id = vrfId === NONE ? null : vrfId
      if (siteId !== KEEP) fields.site_id = siteId === NONE ? null : siteId
      if (vlanId !== KEEP && vlanId !== SET)
        fields.vlan_id = vlanId === NONE ? null : vlanId
      if (autoGateway !== KEEP) fields.auto_gateway = autoGateway === "on"
      if (addTags.length) fields.add_tag_ids = addTags
      if (removeTags.length) fields.remove_tag_ids = removeTags
      if (Object.keys(fields).length === 0) {
        throw new Error("Pick at least one field to update.")
      }
      const answers = await bulkWrite("/api/prefixes/bulk-update/", ids, {
        fields,
      })
      return { updated: sumOf(answers, (r) => r.updated) }
    },
    onSuccess: (res) => {
      toast.success(
        `Updated ${res.updated} prefix${res.updated === 1 ? "" : "es"}.`
      )
      refreshPrefixes(qc)
      back()
    },
    onError: (err) => apiErrorToast(err),
  })

  if (ids.length === 0) {
    return (
      <EditPageShell
        crumbs={[
          { label: "Prefixes", to: "/prefixes" },
          { label: "Bulk edit" },
        ]}
        title="Bulk edit"
      >
        <p className="text-sm text-muted-foreground">
          No prefixes selected. Go back to the list and pick rows first.
        </p>
      </EditPageShell>
    )
  }

  return (
    <EditPageShell
      crumbs={[
        { label: "Prefixes", to: "/prefixes" },
        { label: `Bulk edit (${ids.length})` },
      ]}
      title={`Bulk edit ${ids.length} prefix${ids.length === 1 ? "" : "es"}`}
      subtitle="Only fields you change are applied. Tags are merged - add or remove these without disturbing the rest."
    >
      <form
        onSubmit={(e) => {
          e.preventDefault()
          m.mutate()
        }}
        className="grid gap-4"
      >
        <Field label="Status">
          <Combobox
            value={statusId}
            onChange={(v) => setStatusId(v ?? KEEP)}
            options={[
              { value: KEEP, label: "(keep)" },
              { value: NONE, label: "- none -" },
              ...(statuses.data?.results ?? []).map((s) => ({
                value: s.id,
                label: s.name,
                color: s.color,
                badge: true,
              })),
            ]}
            searchPlaceholder="Search statuses…"
            emptyText="No matches."
          />
        </Field>

        <Field label="Role">
          <Combobox
            value={roleId}
            onChange={(v) => setRoleId(v ?? KEEP)}
            options={[
              { value: KEEP, label: "(keep)" },
              { value: NONE, label: "No role" },
              ...(roles.data ?? []).map((r) => ({
                value: r.id,
                label: r.name,
                color: r.color,
                badge: true,
              })),
            ]}
            searchPlaceholder="Search roles…"
            emptyText="No matches."
          />
        </Field>

        <div className="grid grid-cols-2 gap-3">
          <Field label="VRF">
            <Combobox
              value={vrfId}
              onChange={(v) => setVrfId(v ?? KEEP)}
              options={[
                { value: KEEP, label: "(keep)" },
                { value: NONE, label: "Global" },
                ...(vrfs.data?.results ?? []).map((v) => ({
                  value: v.id,
                  label: v.name,
                  color: v.color,
                  badge: true,
                })),
              ]}
              searchPlaceholder="Search VRFs…"
              emptyText="No matches."
            />
          </Field>
          <Field label="Site">
            <Combobox
              value={siteId}
              onChange={(v) => setSiteId(v ?? KEEP)}
              options={[
                { value: KEEP, label: "(keep)" },
                { value: NONE, label: "No site" },
                ...(sites.data?.results ?? []).map((s) => ({
                  value: s.id,
                  label: s.name,
                })),
              ]}
              searchPlaceholder="Search sites…"
              emptyText="No matches."
            />
          </Field>
        </div>

        <Field label="VLAN">
          <Combobox
            value={vlanId === KEEP || vlanId === NONE ? vlanId : SET}
            onChange={(v) =>
              setVlanId(v === SET ? (vlanPick ?? SET) : (v ?? KEEP))
            }
            options={[
              { value: KEEP, label: "(keep)" },
              { value: NONE, label: "No VLAN" },
              { value: SET, label: "Set VLAN" },
            ]}
            searchPlaceholder="Search…"
            emptyText="No matches."
          />
        </Field>
        {vlanId !== KEEP && vlanId !== NONE && (
          // The tenant's VLANs, searched on the server (#534).
          <VlanPicker
            label="Set to"
            value={vlanPick}
            onChange={(v) => {
              setVlanPick(v)
              setVlanId(v ?? SET)
            }}
          />
        )}

        <Field label="Automatic gateway">
          <Combobox
            value={autoGateway}
            onChange={(v) => setAutoGateway(v ?? KEEP)}
            options={[
              { value: KEEP, label: "(keep)" },
              { value: "on", label: "On" },
              { value: "off", label: "Off" },
            ]}
            searchPlaceholder="Search…"
            emptyText="No matches."
          />
        </Field>

        <Field label="Add tags">
          <TagMultiSelect
            options={tags.data?.results ?? []}
            value={addTags}
            onChange={setAddTags}
            placeholder="Tags to add…"
          />
        </Field>
        <Field label="Remove tags">
          <TagMultiSelect
            options={tags.data?.results ?? []}
            value={removeTags}
            onChange={setRemoveTags}
            placeholder="Tags to remove…"
          />
        </Field>

        <div className="mt-2 flex items-center justify-end gap-2">
          <Button
            type="button"
            variant="ghost"
            onClick={back}
            disabled={m.isPending}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={m.isPending}>
            {m.isPending ? "Applying…" : `Apply to ${ids.length}`}
          </Button>
        </div>
      </form>
    </EditPageShell>
  )
}

function Field({
  label,
  children,
}: {
  label: string
  children: React.ReactNode
}) {
  return (
    <div className="grid gap-1.5">
      <Label className="text-xs">{label}</Label>
      {children}
    </div>
  )
}
