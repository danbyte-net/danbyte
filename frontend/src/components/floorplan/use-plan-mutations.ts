import { useRef } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { FloorPlan } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"

/** Writes to the plan itself: its fields (PATCH) and the background image
 * (multipart). View defaults go through `useViewDefaults`. */
export function usePlanMutations(id: string) {
  const qc = useQueryClient()

  // ── Background image upload / opacity ──────────────────────────────────
  const uploadBackground = useMutation({
    mutationFn: async (file: File | null) => {
      const fd = new FormData()
      if (file) fd.append("background_image", file)
      else fd.append("clear", "1")
      return api<FloorPlan>(`/api/floor-plans/${id}/background/`, {
        method: "POST",
        body: fd,
      })
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["floor-plan", id] }),
    onError: (err) => apiErrorToast(err),
  })

  const patchPlan = useMutation({
    mutationFn: (patch: Record<string, unknown>) =>
      api<FloorPlan>(`/api/floor-plans/${id}/`, {
        method: "PATCH",
        body: JSON.stringify(patch),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["floor-plan", id] })
      // The 3D room draws the background layers too.
      void qc.invalidateQueries({ queryKey: ["floor-plan-scene", id] })
    },
    onError: (err) => apiErrorToast(err),
  })

  return { uploadBackground, patchPlan }
}

type ViewDefaultsPatch = Record<string, unknown>

/** Saves some of the plan's view defaults (`plan.state`): only the keys
 * given, merged on the server into what is stored now, so two editors
 * changing different keys keep each other's (#574). The plan in the cache
 * takes the change at once and the server's merged state when it answers;
 * the 3D scene does not depend on it and is left alone (#572). */
export function useViewDefaults(id: string) {
  const qc = useQueryClient()
  const key = ["floor-plan", id]
  // Saves still on their way: a later answer must not undo an earlier
  // click's key that the server has not answered for yet.
  const pending = useRef(new Map<number, ViewDefaultsPatch>())
  const seq = useRef(0)

  const withState = (state: (prev: FloorPlan["state"]) => FloorPlan["state"]) =>
    qc.setQueryData<FloorPlan>(key, (p) =>
      p ? { ...p, state: state(p.state) } : p
    )

  const save = useMutation({
    mutationFn: ({ patch }: { n: number; patch: ViewDefaultsPatch }) =>
      api<{ state: FloorPlan["state"] }>(
        `/api/floor-plans/${id}/view-defaults/`,
        { method: "PATCH", body: JSON.stringify(patch) }
      ),
    onSuccess: (data, { n }) => {
      pending.current.delete(n)
      const rest = Object.assign({}, ...pending.current.values())
      withState(() => ({ ...data.state, ...rest }))
    },
    onError: (err, { n }) => {
      pending.current.delete(n)
      apiErrorToast(err)
      void qc.invalidateQueries({ queryKey: key })
    },
  })

  return (patch: ViewDefaultsPatch) => {
    const n = ++seq.current
    pending.current.set(n, patch)
    // A plan read already on its way would land the old state over this.
    void qc.cancelQueries({ queryKey: key })
    withState((prev) => ({ ...prev, ...patch }))
    save.mutate({ n, patch })
  }
}
