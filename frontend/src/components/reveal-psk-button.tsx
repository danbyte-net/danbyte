import { useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { Eye } from "lucide-react"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { Button } from "@/components/ui/button"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { CopyButton } from "@/components/kv-card"

/** Fetch a pre-shared key on demand - an SSID's (#68), an IPsec
 * profile's (#168) or an FHRP group's authentication key (#383);
 * `endpoint` is the object's collection, `label` what the key is called.
 *
 * The key is never part of the page payload: it lives in the deployment's
 * secret store and each reveal is its own audited request, so the change log
 * records who looked and when. */
export function RevealPskButton({
  id,
  endpoint = "/api/wireless-lans",
  label = "Pre-shared key",
  field = "psk",
}: {
  id: string
  endpoint?: string
  label?: string
  /** Which key: the action is `reveal-<field>/` and answers `{<field>}`. */
  field?: "psk" | "ppk"
}) {
  const [value, setValue] = useState<string | null>(null)
  const reveal = useMutation({
    mutationFn: () =>
      api<Partial<Record<"psk" | "ppk", string>>>(
        `${endpoint}/${id}/reveal-${field}/`,
        { method: "POST" }
      ),
    onSuccess: (r) => setValue(r[field] ?? ""),
    onError: (e) => apiErrorToast(e, "Couldn't reveal the key"),
  })
  return (
    <>
      <Button
        type="button"
        size="icon"
        variant="ghost"
        className="h-6 w-6"
        title={`Reveal the ${label.toLowerCase()}`}
        disabled={reveal.isPending}
        onClick={() => reveal.mutate()}
      >
        <Eye className="h-3.5 w-3.5" />
      </Button>
      <AlertDialog
        open={value != null}
        onOpenChange={(o) => !o && setValue(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{label}</AlertDialogTitle>
          </AlertDialogHeader>
          <div className="flex items-center gap-2 rounded-md border border-border p-3">
            <code className="min-w-0 flex-1 font-mono text-sm break-all">
              {value}
            </code>
            {value && <CopyButton value={value} />}
          </div>
          <AlertDialogFooter>
            <AlertDialogAction onClick={() => setValue(null)}>
              Done
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
