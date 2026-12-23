import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { changedOnly } from "@/lib/changed-only"
import { api, type DeploymentSettings } from "@/lib/api"
import { useFieldErrors } from "@/components/forms/use-field-errors"

/**
 * Shared access to the single deployment-settings object for the split
 * deployment pages (General, Security, Sites, Maps, …). Every page reads the
 * same cached `["deployment-email"]` query (one fetch) and writes through the
 * same per-card mutation: `save.mutate({ key, patch })` sends the patch alone,
 * so a save never puts back what somebody else changed since the page was
 * read, and `savingKey` drives the per-card "Saving…" state.
 */
export function useDeploymentSettings() {
  const qc = useQueryClient()
  const { data } = useQuery({
    queryKey: ["deployment-email"],
    queryFn: () => api<DeploymentSettings>("/api/deployment/email/"),
  })
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const [savingKey, setSavingKey] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (v: { key: string; patch: Partial<DeploymentSettings> }) =>
      api<DeploymentSettings>("/api/deployment/email/", {
        method: "PUT",
        body: JSON.stringify(changedOnly(v.patch, data)),
      }),
    onMutate: (v) => setSavingKey(v.key),
    onSettled: () => setSavingKey(null),
    onSuccess: (d) => {
      reset()
      qc.setQueryData(["deployment-email"], d)
      qc.invalidateQueries({ queryKey: ["me"] })
      toast.success("Saved")
    },
    onError: (e) => {
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })
  return { data, save, savingKey, fieldErrors }
}
