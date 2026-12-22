import { useEffect, useState } from "react"
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { toast } from "sonner"

import { ApiError, api, firstErrorText } from "@/lib/api"
import type { Status, VRFOption } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import {
  FormCombobox,
  FormFooter,
  FormStatusSelect,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import {
  PREFIX_ROLE_KEYS,
  PrefixRoleSelect,
} from "@/components/prefix-role-select"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

// POST /api/prefixes/site-space/ (api/prefix_space_views.py site_space).
export interface SiteSpaceResult {
  cidrs: string[]
  size: string
  dry_run: boolean
  created: { id: string; cidr: string }[]
}

/** Settles `value` once typing has stopped. */
function useSettled(value: string, ms = 300) {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setSettled(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return settled
}

/**
 * Give a site more address space: one block, or a from-to range that becomes
 * the fewest aligned prefixes. The prefixes show before anything is written,
 * and are created all or none.
 */
export function SiteAddSpaceDialog({
  siteId,
  onClose,
}: {
  siteId: string
  onClose: () => void
}) {
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const [space, setSpace] = useState("")
  const [vrfId, setVrfId] = useState<string | null>(null)
  // Undefined until picked: the default for prefixes.
  const [picked, setPicked] = useState<string | null | undefined>()
  const [roleId, setRoleId] = useState<string | null>(null)
  const [description, setDescription] = useState("")

  const statuses = useQuery({
    queryKey: ["statuses", "prefix"],
    queryFn: () =>
      apiAll<Status>("/api/statuses/?available_to=prefix&picker=1"),
    staleTime: 5 * 60_000,
  })
  const options = statuses.data?.results ?? []
  const statusId =
    picked === undefined
      ? (options.find((s) => s.default_for.includes("prefix"))?.id ?? null)
      : picked
  const vrfs = useQuery({
    queryKey: ["vrfs-picker"],
    queryFn: () => apiAll<VRFOption>("/api/vrfs/"),
    staleTime: 5 * 60_000,
  })

  const post = (body: object) =>
    api<SiteSpaceResult>("/api/prefixes/site-space/", {
      method: "POST",
      body: JSON.stringify({ site_id: siteId, ...body }),
    })
  const typed = space.trim()
  const settled = useSettled(typed)
  const preview = useQuery({
    queryKey: ["site-space-preview", siteId, settled, vrfId],
    queryFn: () => post({ space: settled, vrf_id: vrfId, dry_run: true }),
    enabled: !!settled,
    retry: false,
    // What exists can change between two looks at the same range.
    staleTime: 0,
    gcTime: 0,
    placeholderData: keepPreviousData,
  })
  const current = settled === typed && !preview.isPlaceholderData
  const found = typed && !preview.isError ? preview.data : undefined
  const refused =
    typed && current && preview.error ? spaceError(preview.error) : undefined

  const create = useMutation({
    mutationFn: () =>
      post({
        space: typed,
        vrf_id: vrfId,
        status_id: statusId,
        role_id: roleId,
        description: description.trim(),
        dry_run: false,
      }),
    onSuccess: (res) => {
      toast.success(
        res.created.length === 1
          ? `Created ${res.created[0].cidr}`
          : `Created ${res.created.length} prefixes`
      )
      for (const queryKey of [
        ["site-plan", siteId],
        ["site-prefixes", siteId],
        ["site", siteId],
        ["prefix-space-map"],
        ...PREFIX_ROLE_KEYS,
      ])
        qc.invalidateQueries({ queryKey: [...queryKey] })
      onClose()
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="md" aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>Add address space</DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault()
            reset()
            create.mutate()
          }}
        >
          <FormText
            label="Prefix or range"
            mono
            autoFocus
            value={space}
            onChange={(v) => {
              setSpace(v)
              reset()
            }}
            placeholder="10.20.64.0/18 or 10.20.64.0 - 10.20.111.255"
            error={refused ?? fieldErrors.space}
          />
          {found && (
            <div
              className="rounded-md border border-border px-3 py-2 text-xs"
              data-slot="space-preview"
            >
              <p className="mb-1 text-muted-foreground">
                {found.cidrs.length === 1
                  ? "Creates 1 prefix"
                  : `Creates ${found.cidrs.length} prefixes`}
              </p>
              <ul className="grid max-h-40 grid-cols-2 gap-x-4 overflow-y-auto font-mono">
                {found.cidrs.map((c) => (
                  <li key={c} className="whitespace-nowrap">
                    {c}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <FormStatusSelect
              value={statusId}
              onChange={setPicked}
              options={options}
              error={fieldErrors.status_id}
            />
            <PrefixRoleSelect
              siteId={siteId}
              value={roleId}
              onChange={setRoleId}
              error={fieldErrors.role_id}
            />
          </div>
          <FormCombobox
            label="VRF"
            value={vrfId}
            onChange={setVrfId}
            options={(vrfs.data?.results ?? []).map((v) => ({
              value: v.id,
              label: v.rd ? `${v.name} · ${v.rd}` : v.name,
              color: v.color,
            }))}
            noneLabel="Global"
            placeholder="Global"
            searchPlaceholder="Search VRFs…"
            emptyText="No VRFs."
            error={fieldErrors.vrf_id}
          />
          <FormText
            label="Description"
            value={description}
            onChange={setDescription}
            error={fieldErrors.description}
          />
          <FormFooter
            onCancel={onClose}
            submitting={create.isPending}
            submitLabel="Create"
            disabled={!found || !current}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** The refusal of a preview, for the field. */
function spaceError(err: unknown): string {
  const body = err instanceof ApiError ? err.body : null
  const own = (body as { space?: unknown } | null)?.space
  const text = firstErrorText(own ?? body)
  return text ?? "Couldn't check that range."
}
