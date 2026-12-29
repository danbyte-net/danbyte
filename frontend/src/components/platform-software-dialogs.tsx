import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { apiAll } from "@/lib/api-all"
import type {
  DeviceRoleOption,
  PlatformTarget,
  PlatformTargetWritePayload,
  PlatformVersion,
  PlatformVersionStatus,
  PlatformVersionWritePayload,
  SiteOption,
} from "@/lib/api"
import { useOpened } from "@/lib/edit-conflict"
import { useSaveObject } from "@/lib/save-object"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  FormCombobox,
  FormFooter,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { PlatformVersionStatusBadge } from "@/components/platform-version-status"

/** The versions of a platform; the tab, the form and the target dialog read
 * the same rows. */
export function usePlatformVersions(platformId: string | undefined) {
  return useQuery({
    queryKey: ["platform-versions", platformId],
    queryFn: () =>
      apiAll<PlatformVersion>(`/api/platform-versions/?platform=${platformId}`),
    enabled: !!platformId,
  })
}

/** What a changed version or target changes on screen. */
export function useSoftwareChanged(platformId: string) {
  const qc = useQueryClient()
  return () => {
    for (const queryKey of [
      ["platform-versions", platformId],
      ["platform-targets", platformId],
      ["platform-software", platformId],
      ["embedded-devices"],
      ["embedded-vms"],
      ["devices"],
      ["device"],
      ["virtual-machines"],
      ["virtual-machine"],
      ["lifecycle-versions"],
    ])
      void qc.invalidateQueries({ queryKey })
  }
}

interface DialogProps<T> {
  platformId: string
  /** The row to edit; null adds one. */
  item: T | null
  onClose: () => void
}

/** Mounted while open, so its fields start from the row it is about. */
export function PlatformVersionDialog({
  platformId,
  item,
  onClose,
}: DialogProps<PlatformVersion>) {
  const opened = useOpened(item ?? undefined)
  const saveObject = useSaveObject({ stay: true })
  const changed = useSoftwareChanged(platformId)
  const { fieldErrors, handleApiError } = useFieldErrors()
  const [version, setVersion] = useState(item?.version ?? "")
  const [status, setStatus] = useState<PlatformVersionStatus>(
    item?.status ?? "not_approved"
  )
  const [checksum, setChecksum] = useState(item?.checksum ?? "")
  const [address, setAddress] = useState(item?.file_address ?? "")
  const [notesUrl, setNotesUrl] = useState(item?.release_notes_url ?? "")
  const [note, setNote] = useState(item?.note ?? "")

  const mutation = useMutation({
    mutationFn: () => {
      const payload: PlatformVersionWritePayload = {
        platform_id: platformId,
        version: version.trim(),
        status,
        checksum: checksum.trim(),
        file_address: address.trim(),
        release_notes_url: notesUrl.trim(),
        note: note.trim(),
      }
      return saveObject<PlatformVersion>({
        objectType: "api.platformversion",
        endpoint: "/api/platform-versions/",
        id: item?.id,
        base: opened,
        payload,
      })
    },
    onSuccess: (saved) => {
      changed()
      toast.success(`${item ? "Updated" : "Added"} ${saved.version}`)
      onClose()
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>{item ? "Edit version" : "Add version"}</DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            mutation.mutate()
          }}
          className="grid gap-4"
        >
          <div className="grid grid-cols-2 gap-3">
            <FormText
              label="Version"
              required
              autoFocus={!item}
              value={version}
              onChange={setVersion}
              mono
              placeholder="17.9.5"
              error={fieldErrors.version}
            />
            <FormSelect
              label="Status"
              value={status}
              onChange={(v) => setStatus(v as PlatformVersionStatus)}
              options={(["approved", "not_approved"] as const).map((v) => ({
                value: v,
                label: <PlatformVersionStatusBadge status={v} />,
              }))}
              error={fieldErrors.status}
            />
          </div>
          <FormText
            label="File address"
            info="Danbyte keeps the address and never opens it. Leave passwords out."
            value={address}
            onChange={setAddress}
            mono
            placeholder="https://files.example.com/image.bin"
            error={fieldErrors.file_address}
          />
          <FormText
            label="Checksum"
            info="MD5, SHA-1, SHA-256 or SHA-512."
            value={checksum}
            onChange={setChecksum}
            mono
            error={fieldErrors.checksum}
          />
          <FormText
            label="Release notes"
            type="url"
            value={notesUrl}
            onChange={setNotesUrl}
            placeholder="https://"
            error={fieldErrors.release_notes_url}
          />
          <FormTextarea
            label="Note"
            value={note}
            onChange={setNote}
            error={fieldErrors.note}
          />
          <FormFooter
            onCancel={onClose}
            submitting={mutation.isPending}
            submitLabel={item ? "Save changes" : "Add version"}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

function usePicker<T>(key: string, path: string) {
  const q = useQuery({
    queryKey: [key],
    queryFn: () => apiAll<T>(path),
    staleTime: 10 * 60_000,
  })
  return q.data?.results ?? []
}

export function PlatformTargetDialog({
  platformId,
  item,
  onClose,
}: DialogProps<PlatformTarget>) {
  const opened = useOpened(item ?? undefined)
  const saveObject = useSaveObject({ stay: true })
  const changed = useSoftwareChanged(platformId)
  const { fieldErrors, handleApiError } = useFieldErrors()
  const [version, setVersion] = useState(item?.version ?? "")
  const [typeId, setTypeId] = useState(item?.device_type?.id ?? null)
  const [roleId, setRoleId] = useState(item?.role?.id ?? null)
  const [siteId, setSiteId] = useState(item?.site?.id ?? null)

  const versions = usePlatformVersions(platformId)
  const types = usePicker<{ id: string; name: string }>(
    "device-types-picker",
    "/api/device-types/?picker=1"
  )
  const roles = usePicker<DeviceRoleOption>(
    "device-roles-picker",
    "/api/device-roles/?picker=1"
  )
  const sites = usePicker<SiteOption>("sites-picker", "/api/sites/?picker=1")

  const mutation = useMutation({
    mutationFn: () => {
      const payload: PlatformTargetWritePayload = {
        platform_id: platformId,
        device_type_id: typeId,
        role_id: roleId,
        site_id: siteId,
        version: version.trim(),
      }
      return saveObject<PlatformTarget>({
        objectType: "api.platformtarget",
        endpoint: "/api/platform-targets/",
        id: item?.id,
        base: opened,
        payload,
      })
    },
    onSuccess: () => {
      changed()
      toast.success(item ? "Updated the target" : "Added the target")
      onClose()
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>{item ? "Edit target" : "Add target"}</DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            mutation.mutate()
          }}
          className="grid gap-4"
        >
          <FormCombobox
            label="Device type"
            value={typeId}
            onChange={setTypeId}
            options={types.map((t) => ({ value: t.id, label: t.name }))}
            noneLabel="Any device type"
            placeholder="Any device type"
            searchPlaceholder="Search device types…"
            emptyText="No device types."
            error={fieldErrors.device_type_id}
          />
          <FormCombobox
            label="Role"
            value={roleId}
            onChange={setRoleId}
            options={roles.map((r) => ({
              value: r.id,
              label: r.name,
              color: r.color,
              badge: true,
            }))}
            noneLabel="Any role"
            placeholder="Any role"
            searchPlaceholder="Search roles…"
            emptyText="No roles."
            error={fieldErrors.role_id}
          />
          <FormCombobox
            label="Site"
            value={siteId}
            onChange={setSiteId}
            options={sites.map((s) => ({ value: s.id, label: s.name }))}
            noneLabel="Any site"
            placeholder="Any site"
            searchPlaceholder="Search sites…"
            emptyText="No sites."
            error={fieldErrors.site_id}
          />
          <FormText
            label="Target version"
            required
            value={version}
            onChange={setVersion}
            mono
            placeholder="17.9.5"
            suggestions={(versions.data?.results ?? []).map((v) => v.version)}
            error={fieldErrors.version}
          />
          <FormFooter
            onCancel={onClose}
            submitting={mutation.isPending}
            submitLabel={item ? "Save changes" : "Add target"}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
