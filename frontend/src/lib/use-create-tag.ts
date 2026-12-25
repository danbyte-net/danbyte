import { useMutation, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { Tag } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"

/** Makes a tag of a name alone, for a form that needs one that isn't there. The pickers
 * have it before `onDone` is told. */
export function useCreateTag(onDone: (tag: Tag, name: string) => void) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (name: string) =>
      api<Tag>("/api/tags/", {
        method: "POST",
        body: JSON.stringify({ name }),
      }),
    onSuccess: async (tag, name) => {
      await qc.invalidateQueries({ queryKey: ["tags-picker"] })
      void qc.invalidateQueries({ queryKey: ["tags"] })
      onDone(tag, name)
    },
    onError: (err) => apiErrorToast(err),
  })
}
