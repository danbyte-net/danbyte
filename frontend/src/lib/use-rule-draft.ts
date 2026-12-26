import { useEffect, useRef } from "react"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { FormDraft } from "@/lib/use-form-fill"

interface RuleDraft extends FormDraft {
  kind: string
  /** The rule it changes; empty for a new one. */
  id: string
}

/** `?draft=` of a rule's form: made in the chat, opened here. */
export const draftSearch = (s: Record<string, unknown>): { draft?: string } =>
  typeof s.draft === "string" && s.draft ? { draft: s.draft } : {}

/** The draft of a link. It is kept for a day, for the person who had it made. */
export function useRuleDraft(kind: string, draft?: string, id = "") {
  const q = useQuery({
    queryKey: ["rule-draft", draft],
    queryFn: () => api<RuleDraft>(`/api/assistant/drafts/${draft}/`),
    enabled: !!draft,
    retry: false,
    staleTime: Infinity,
  })
  // One of another rule doesn't belong in this form.
  const fits = q.data?.kind === kind && q.data.id === id
  return {
    draft: draft && fits ? q.data : undefined,
    loading: !!draft && q.isLoading,
    gone: !!draft && (q.isError || (!!q.data && !fits)),
  }
}

/** Puts a draft in the form, once. */
export function useDraft(
  draft: FormDraft | undefined,
  fill: (d: FormDraft) => void
) {
  const done = useRef<FormDraft | undefined>(undefined)
  useEffect(() => {
    if (!draft || done.current === draft) return
    done.current = draft
    fill(draft)
  })
}
