import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"

import { shareManagers } from "./rack-managers"
import type { ScenePayload } from "./world"

export const sceneKey = (planId: string) => ["floor-plan-scene", planId]

/** The 3D room's one-fetch structural payload. Live status is NOT here - the
 * scene keeps consuming the same `["floor-plan-state", id]` poll the 2D canvas
 * uses, so switching views never doubles the polling. */
export function useScene(
  planId: string,
  { enabled = true }: { enabled?: boolean } = {}
) {
  return useQuery({
    queryKey: sceneKey(planId),
    queryFn: async () =>
      shareManagers(
        await api<ScenePayload>(`/api/floor-plans/${planId}/scene/`)
      ),
    staleTime: 30_000,
    enabled: enabled && !!planId,
  })
}
