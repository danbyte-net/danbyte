import { useQuery } from "@tanstack/react-query"
import { Upload } from "lucide-react"

import { browserReaches, libraryUrl } from "@/lib/library-browser"
import { Button } from "@/components/ui/button"
import { EmptyState } from "@/components/empty-state"

/** The library, when this server can't reach it: through this browser when it
 * can, else a file carried over (docs/dcim/model-packs.md#without-internet). */
export function LibraryOffline({
  detail,
  catalogUrl,
  canUse,
  reading,
  onBrowser,
  onUpload,
  uploading,
}: {
  /** Why the server can't, when it said. */
  detail: string
  catalogUrl: string
  /** Whether the user may add anything at all. */
  canUse: boolean
  reading: boolean
  onBrowser: () => void
  onUpload: () => void
  uploading: boolean
}) {
  const probe = useQuery({
    queryKey: ["library-browser-reaches", catalogUrl],
    queryFn: () => browserReaches(catalogUrl),
    enabled: canUse && !!catalogUrl,
    staleTime: 60_000,
    retry: false,
  })
  if (!canUse)
    return (
      <EmptyState title="This server can't reach the library">
        <p>{detail}</p>
      </EmptyState>
    )
  const reaches = probe.data === true
  return (
    <EmptyState title="This server can't reach the library">
      {probe.isLoading ? (
        <p>Checking your browser…</p>
      ) : reaches ? (
        <p>Your browser can reach it.</p>
      ) : (
        <>
          <p>
            Your browser can't either. Download the file on another computer and
            upload it here.
          </p>
          {catalogUrl && (
            <p className="mt-1">
              <a
                href={libraryUrl(catalogUrl, "community/all.zip")}
                target="_blank"
                rel="noreferrer"
                className="link font-mono text-xs break-all"
              >
                {libraryUrl(catalogUrl, "community/all.zip")}
              </a>
            </p>
          )}
        </>
      )}
      <div className="mt-3 flex flex-wrap justify-center gap-2">
        {reaches && (
          <Button size="sm" onClick={onBrowser} disabled={reading || uploading}>
            {reading ? "Reading…" : "Use my browser"}
          </Button>
        )}
        <Button
          size="sm"
          variant="outline"
          onClick={onUpload}
          disabled={reading || uploading}
        >
          <Upload className="h-3.5 w-3.5" />
          {uploading ? "Uploading…" : "Upload a file…"}
        </Button>
      </div>
    </EmptyState>
  )
}
