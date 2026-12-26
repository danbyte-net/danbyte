import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import type { SiteAccessRequest, SiteAccessSee } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { CheckList, Field } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

import {
  NO_DIRECTORY,
  afterSiteAccess,
  applySiteAccess,
  directoryRequest,
  useSettled,
  useSiteAccess,
  useSiteAccessDirectory,
  useSiteAccessPreview,
} from "./site-access"
import type { DirectoryDraft } from "./site-access"
import {
  DirectorySourceSelect,
  SiteAccessOptions,
  SiteAccessPreviewList,
  directoryChanges,
  directoryTaken,
} from "./site-access-fields"

/** **Set up local IT** on the Sites page: the setup window's step for the
 * sites picked here - the table's selection, else all. */
export function SiteAccessDialog({
  open,
  onOpenChange,
  siteIds,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  siteIds: string[]
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="lg" aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>Set up local IT</DialogTitle>
        </DialogHeader>
        {/* Mounted per opening, so it starts from the current selection. */}
        {open && (
          <Body selected={siteIds} onClose={() => onOpenChange(false)} />
        )}
      </DialogContent>
    </Dialog>
  )
}

function Body({
  selected,
  onClose,
}: {
  selected: string[]
  onClose: () => void
}) {
  const qc = useQueryClient()
  const state = useSiteAccess(true)
  const [sites, setSites] = useState<string[] | null>(
    selected.length ? selected : null
  )
  const [seePick, setSee] = useState<SiteAccessSee | null>(null)
  const [headOffice, setHeadOffice] = useState(false)
  const [directory, setDirectory] = useState<DirectoryDraft>(NO_DIRECTORY)
  const sources = useSiteAccessDirectory(undefined).data?.sources ?? []
  const settled = useSettled(directory)

  const data = state.data
  const picked = sites ?? data?.sites.map((s) => s.id) ?? []
  const see = seePick ?? data?.see ?? "all"
  const body: SiteAccessRequest = {
    sites: [...picked].sort(),
    see,
    head_office: headOffice,
    directory: directoryRequest(settled),
  }
  const asks = !!data && (picked.length > 0 || headOffice)
  const preview = useSiteAccessPreview(asks ? body : null)
  const made =
    preview.data?.groups.filter((g) => g.action === "create").length ?? 0
  const changes =
    made + directoryChanges(preview.data) + (preview.data?.changes.length ?? 0)
  const taken = directoryTaken(preview.data)

  const m = useMutation({
    mutationFn: () => applySiteAccess(body),
    onSuccess: (r) => {
      const n = r.groups.filter((g) => g.action === "create").length
      toast.success(n ? `Created ${n} group${n === 1 ? "" : "s"}` : "Saved")
      afterSiteAccess(qc)
      onClose()
    },
    onError: (e) => apiErrorToast(e),
  })

  if (state.isError) return <QueryError error={state.error} />
  if (!data) return <Loading />
  return (
    <form
      className="grid min-w-0 gap-4"
      onSubmit={(e) => {
        e.preventDefault()
        m.mutate()
      }}
    >
      <Field label="Sites" group>
        <CheckList
          options={data.sites.map((s) => ({
            value: s.id,
            label: s.name,
            hint: s.group?.name,
          }))}
          value={picked}
          onChange={setSites}
          className="max-h-40"
        />
      </Field>
      <SiteAccessOptions
        see={see}
        onSee={setSee}
        headOffice={headOffice}
        onHeadOffice={setHeadOffice}
      />
      <DirectorySourceSelect
        sources={sources}
        value={directory.source}
        onChange={(source) => setDirectory({ ...directory, source })}
      />
      {asks && (
        <SiteAccessPreviewList
          preview={preview}
          directory={directory}
          sources={sources}
          onDirectory={setDirectory}
        />
      )}
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button
          writes="POST /api/rbac/site-access/"
          type="submit"
          disabled={
            !asks ||
            !preview.ready ||
            settled !== directory ||
            !changes ||
            taken ||
            m.isPending
          }
        >
          {m.isPending
            ? "Creating…"
            : made
              ? `Create ${made} group${made === 1 ? "" : "s"}`
              : "Save"}
        </Button>
      </DialogFooter>
    </form>
  )
}
