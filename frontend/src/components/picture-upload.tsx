import { useRef } from "react"
import type { ReactNode } from "react"
import { useMutation } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { Button } from "@/components/ui/button"

const ACCEPT = "image/png,image/jpeg,image/gif,image/webp"

/** The picture as it is now with Upload and Remove, which act at once. */
export function PictureUpload<T>({
  endpoint,
  writes,
  has,
  onChange,
  children,
}: {
  /** Takes a POST with `file` and a DELETE, and answers with a `T`. */
  endpoint: string
  /** `endpoint` with its ids left open, for a change set to refuse. */
  writes?: string
  has: boolean
  onChange: (saved: T) => void
  children: ReactNode
}) {
  const file = useRef<HTMLInputElement>(null)
  const upload = useMutation({
    mutationFn: (f: File) => {
      const fd = new FormData()
      fd.append("file", f)
      return api<T>(endpoint, { method: "POST", body: fd })
    },
    onSuccess: (saved) => {
      onChange(saved)
      toast.success("Saved")
    },
    onError: (err) => apiErrorToast(err, "Couldn't save the picture."),
  })
  const remove = useMutation({
    mutationFn: () => api<T>(endpoint, { method: "DELETE" }),
    onSuccess: (saved) => {
      onChange(saved)
      toast.success("Picture removed")
    },
    onError: (err) => apiErrorToast(err),
  })
  const busy = upload.isPending || remove.isPending

  return (
    <div className="flex items-center gap-3">
      {children}
      <input
        ref={file}
        type="file"
        accept={ACCEPT}
        className="hidden"
        aria-label="Picture file"
        onChange={(e) => {
          const f = e.target.files?.[0]
          if (f) upload.mutate(f)
          e.target.value = ""
        }}
      />
      <Button
        type="button"
        variant="outline"
        size="sm"
        writes={writes && `POST ${writes}`}
        disabled={busy}
        onClick={() => file.current?.click()}
      >
        {upload.isPending ? "Uploading…" : "Upload"}
      </Button>
      {has && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          writes={writes && `DELETE ${writes}`}
          disabled={busy}
          onClick={() => remove.mutate()}
        >
          {remove.isPending ? "Removing…" : "Remove"}
        </Button>
      )}
    </div>
  )
}
