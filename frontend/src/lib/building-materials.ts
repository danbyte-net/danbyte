import { useQuery } from "@tanstack/react-query"

import type {
  BuildingMaterialRef,
  FloorPlan,
  FloorPlanWall,
  MaterialTexture,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"

/** The textures the floor plan can draw, and the color each has when its
 * material has none. */
export const TEXTURES: {
  value: MaterialTexture
  label: string
  color: string
}[] = [
  { value: "plain", label: "Plain", color: "#d4d4d8" },
  { value: "concrete", label: "Concrete", color: "#a3a3a0" },
  { value: "brick", label: "Brick", color: "#a65a45" },
  { value: "blocks", label: "Blocks", color: "#b3b1ab" },
  { value: "drywall", label: "Drywall", color: "#e7e5e0" },
  { value: "wood", label: "Wood", color: "#b08457" },
  { value: "metal", label: "Metal", color: "#a8adb3" },
  { value: "glass", label: "Glass", color: "#a9cfd8" },
  { value: "ceiling_tiles", label: "Ceiling tiles", color: "#ecebe7" },
]

export const textureLabel = (t: string) =>
  TEXTURES.find((x) => x.value === t)?.label ?? t

/** The color something made of `m` is drawn in, null without one: its own,
 * else the material's, else the texture's. */
export function materialColor(
  own: string | undefined,
  m: Pick<BuildingMaterialRef, "color" | "texture"> | null | undefined
): string | null {
  if (own) return own
  if (!m) return null
  return m.color || TEXTURES.find((t) => t.value === m.texture)?.color || null
}

/** Walls as they are drawn on `plan`: each with the material it is made of
 * (its own, else the plan's) and the thickness that gives. */
export function drawnWalls<
  TWall extends Pick<FloorPlanWall, "material" | "thickness_mm">,
>(
  walls: readonly TWall[],
  plan: Pick<FloorPlan, "wall_material"> | null | undefined
): TWall[] {
  const fallback = plan?.wall_material ?? null
  return walls.map((w) => {
    const material = w.material ?? fallback
    return material
      ? {
          ...w,
          material,
          thickness_mm: w.thickness_mm ?? material.thickness_mm,
        }
      : w
  })
}

export function useBuildingMaterials() {
  return useQuery({
    queryKey: ["building-materials-picker"],
    queryFn: () =>
      apiAll<BuildingMaterialRef>("/api/building-materials/?picker=1"),
    staleTime: 5 * 60_000,
  })
}
