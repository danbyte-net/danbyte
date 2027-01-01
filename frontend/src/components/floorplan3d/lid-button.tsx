import { useMutation, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useCableWaysMode } from "@/lib/cable-ways-pref"
import { lidShown } from "@/lib/rack-pathways"
import { useMe } from "@/lib/use-me"
import { BarButton } from "@/components/map-toolbar"
import { WriteGate } from "@/components/change-sets/write-gate"

import type { ScenePathway } from "./way-geometry"

/** Takes a cable manager's lid off, or puts it on. Nothing without a lid,
 * or for who may not change the rack's pathways. */
export function LidButton({
  rackId,
  pathway: p,
}: {
  rackId: string
  pathway: ScenePathway
}) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const on = lidShown(p.lid, useCableWaysMode())
  const save = useMutation({
    mutationFn: () => {
      const lid = on ? "off" : "on"
      return p.id
        ? api(`/api/rack-pathways/${p.id}/`, {
            method: "PATCH",
            body: JSON.stringify({ lid }),
          })
        : api("/api/rack-pathways/", {
            method: "POST",
            body: JSON.stringify({ rack_id: rackId, key: p.key, lid }),
          })
    },
    onSuccess: () => {
      for (const queryKey of [
        ["rack-pathways", rackId],
        ["rack-scene"],
        ["floor-plan-scene"],
      ])
        void qc.invalidateQueries({ queryKey })
    },
    onError: (e) => apiErrorToast(e),
  })
  if (!p.has_lid || !canDo("rackpathway", p.id ? "change" : "add")) return null
  return (
    <WriteGate
      writes={
        p.id ? "PATCH /api/rack-pathways/{}/" : "POST /api/rack-pathways/"
      }
    >
      <BarButton
        variant="outline"
        className="mt-2 w-full"
        disabled={save.isPending}
        onClick={() => save.mutate()}
      >
        {on ? "Take lid off" : "Put lid on"}
      </BarButton>
    </WriteGate>
  )
}
