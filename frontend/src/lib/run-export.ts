import { toast } from "sonner"

import {
  backgroundRun,
  backgroundRunAction,
  backgroundRunFile,
  ioExportFile,
} from "@/lib/api"
import type { BackgroundRun } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { downloadBlob } from "@/lib/table-export"

const POLL_MS = 1500

/**
 * Export rows to a file and save it. A large export is made in the background:
 * the toast then counts along and the file is saved when it is ready. Whoever
 * leaves meanwhile finds it on the Import page, and the bell says when.
 */
export async function saveExport(
  slug: string,
  opts: Parameters<typeof ioExportFile>[1]
): Promise<void> {
  const id = toast.loading("Exporting…")
  try {
    const out = await ioExportFile(slug, opts)
    if ("blob" in out) downloadBlob(out.filename, out.blob.type, out.blob)
    else await follow(out.run, id)
  } catch (e) {
    apiErrorToast(e)
  } finally {
    toast.dismiss(id)
  }
}

async function follow(run: BackgroundRun, id: string | number) {
  let now = run
  while (now.state === "queued" || now.state === "running") {
    toast.loading(exportNote(now), {
      id,
      action: {
        label: "Cancel",
        onClick: () => void backgroundRunAction(run.id, "cancel"),
      },
    })
    await new Promise((done) => setTimeout(done, POLL_MS))
    now = await backgroundRun(run.id)
  }
  if (now.state === "done") saveLink(backgroundRunFile(run.id, "download"))
  else if (now.state === "failed") toast.error(now.detail || "Export stopped.")
}

export function exportNote(run: BackgroundRun): string {
  if (run.state === "queued") return `${run.waiting}…`
  const of = run.total === null ? "" : ` of ${run.total.toLocaleString()}`
  return `Exporting… ${run.done.toLocaleString()}${of}`
}

/** Let the browser save a same-origin attachment, without holding it here. */
export function saveLink(url: string) {
  const a = document.createElement("a")
  a.href = url
  a.download = ""
  document.body.append(a)
  a.click()
  a.remove()
}
