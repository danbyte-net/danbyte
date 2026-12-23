import { useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { Download, Eye } from "lucide-react"

import { apiErrorToast } from "@/lib/api-toast"
import { proven } from "@/lib/prove"
import { downloadBlob } from "@/lib/table-export"
import { IconTip } from "@/components/icon-tip"
import { CopyButton } from "@/components/kv-card"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

/** One shown value. */
export interface SecretPart {
  label: string
  value: string
}

const PART_LABEL: Record<string, string> = {
  password: "Password",
  private_key: "Private key",
  passphrase: "Passphrase",
  certificate: "Certificate",
  value: "Secret",
}

/** A stored credential as labelled parts, in the order they are used. */
export function secretParts(secret: Record<string, unknown>): SecretPart[] {
  return Object.entries(secret)
    .filter(([, v]) => v !== null && v !== undefined && v !== "")
    .map(([k, v]) => ({
      label: PART_LABEL[k] ?? k.replaceAll("_", " "),
      value: typeof v === "string" ? v : JSON.stringify(v, null, 2),
    }))
}

/** Shows a stored secret, one press after saying that it is recorded and
 * where. Every place that shows a secret uses this. The value lives in this
 * dialog only, and is gone when it closes. */
export function RevealSecret({
  title,
  label = "Show the password or key",
  objectType,
  load,
  writes,
  open: openProp,
  onOpenChange,
  filename,
}: {
  /** Whose secret: "netadmin", "Pre-shared key of Guest". */
  title: string
  /** What the button is called for a screen reader and its tooltip. */
  label?: string
  /** Where the entry lands, for the link. Left out for a login of one's own:
   * those entries are for administrators. */
  objectType?: string
  load: () => Promise<SecretPart[]>
  /** The request a change set would refuse, for the button's gate. */
  writes?: string
  /** Opened from elsewhere (a menu item) instead of by the eye. */
  open?: boolean
  onOpenChange?: (open: boolean) => void
  /** Offers the value as a file of this name. */
  filename?: string
}) {
  const [openHere, setOpenHere] = useState(false)
  const controlled = openProp !== undefined
  const open = controlled ? openProp : openHere
  const setOpen = (o: boolean) =>
    controlled ? onOpenChange?.(o) : setOpenHere(o)
  const [parts, setParts] = useState<SecretPart[] | null>(null)
  const show = useMutation({
    mutationFn: () => proven(load),
    // Never left in the query client: the mutation forgets it at once.
    gcTime: 0,
    onSuccess: setParts,
    onError: (e) => apiErrorToast(e, "Couldn't show the secret"),
  })
  const close = () => {
    setOpen(false)
    setParts(null)
    show.reset()
  }
  return (
    <>
      {!controlled && (
        <IconTip label={label}>
          <Button
            type="button"
            writes={writes}
            size="icon"
            variant="ghost"
            className="h-7 w-7"
            aria-label={label}
            onClick={() => setOpen(true)}
          >
            <Eye className="h-3.5 w-3.5" />
          </Button>
        </IconTip>
      )}
      <Dialog open={open} onOpenChange={(o) => !o && close()}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>
              {parts ? "Recorded in the " : "Showing it is recorded in the "}
              {objectType ? (
                <Link
                  to="/audit-log"
                  search={{ action: "reveal", type: objectType }}
                  className="link underline underline-offset-2"
                >
                  change log
                </Link>
              ) : (
                "change log"
              )}
              {parts ? "." : ", with your name."}
            </DialogDescription>
          </DialogHeader>
          {parts && (
            <div className="space-y-3">
              {parts.length === 0 && (
                <p className="text-sm text-muted-foreground">Nothing stored.</p>
              )}
              {parts.map((p) => (
                <div key={p.label} className="space-y-1">
                  <div className="text-xs text-muted-foreground">{p.label}</div>
                  <div className="flex items-start gap-2 rounded-md border border-border p-3">
                    <pre
                      tabIndex={0}
                      className="max-h-64 min-w-0 flex-1 overflow-auto font-mono text-sm break-all whitespace-pre-wrap"
                    >
                      {p.value}
                    </pre>
                    <CopyButton value={p.value} />
                  </div>
                </div>
              ))}
            </div>
          )}
          <DialogFooter>
            {parts ? (
              <>
                {filename && parts.length > 0 && (
                  <Button
                    variant="outline"
                    onClick={() =>
                      downloadBlob(filename, "text/plain", parts[0].value)
                    }
                  >
                    <Download className="h-3.5 w-3.5" /> Download
                  </Button>
                )}
                <Button onClick={close}>Done</Button>
              </>
            ) : (
              <>
                <Button variant="outline" onClick={close}>
                  Cancel
                </Button>
                <Button disabled={show.isPending} onClick={() => show.mutate()}>
                  Show
                </Button>
              </>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
