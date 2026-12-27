import { useCallback } from "react"
import { useNavigate, useSearch } from "@tanstack/react-router"

/**
 * The open view of a page's 3D model, kept in the address: `?view3d=<id>`
 * opens it and `&bay3d=<bay>` selects a module bay in it, so a link shows a
 * colleague the same picture.
 */
export interface View3dSearch {
  view3d?: string
  bay3d?: string
}

/** The two parameters of a page's `validateSearch`. */
export function view3dSearch(s: Record<string, unknown>): View3dSearch {
  const view =
    typeof s.view3d === "string" && /^[a-z0-9-]{1,40}$/.test(s.view3d)
      ? s.view3d
      : null
  if (!view) return {}
  // A bay may be named "1", which the router reads as a number.
  const bay =
    typeof s.bay3d === "string" || typeof s.bay3d === "number"
      ? String(s.bay3d)
      : ""
  return { view3d: view, ...(bay ? { bay3d: bay } : {}) }
}

export function useView3d(): {
  openView: string | null
  pickBay: string | null
  onOpenView: (id: string | null) => void
} {
  const navigate = useNavigate()
  const { view3d, bay3d } = view3dSearch(useSearch({ strict: false }))
  const onOpenView = useCallback(
    (id: string | null) => {
      void navigate({
        to: ".",
        search: (prev: Record<string, unknown>) => ({
          ...prev,
          view3d: id ?? undefined,
          bay3d: undefined,
        }),
        replace: true,
        resetScroll: false,
      } as never)
    },
    [navigate]
  )
  return { openView: view3d ?? null, pickBay: bay3d ?? null, onOpenView }
}
