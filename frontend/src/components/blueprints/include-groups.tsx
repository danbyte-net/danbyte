import type { BlueprintIncludeGroup, BlueprintPlanObject } from "@/lib/api"
import { FoldableGroup } from "@/components/foldable-group"

// A review's rows under the include they came from (docs/features/
// blueprints.md#includes): the blueprint's own rows first, then one
// foldable group per include, "closet1 - Access closet v4".

/** `[group or null, rows]` in order: null for the blueprint's own rows and
 * the existing objects it uses. A nested include is a group of its own. */
export function splitByInclude(
  objects: BlueprintPlanObject[],
  includes: BlueprintIncludeGroup[] | undefined
): [BlueprintIncludeGroup | null, BlueprintPlanObject[]][] {
  const own = objects.filter((o) => !o.include)
  const out: [BlueprintIncludeGroup | null, BlueprintPlanObject[]][] = []
  if (own.length || !includes?.length) out.push([null, own])
  for (const g of includes ?? []) {
    const rows = objects.filter((o) => o.include === g.path)
    if (rows.length) out.push([g, rows])
  }
  return out
}

export function includeLabel(g: BlueprintIncludeGroup): string {
  return `${g.path} - ${g.name} v${g.version}`
}

/** The rows as ``children`` draws them, grouped under their include. */
export function IncludeGroups({
  objects,
  includes,
  children,
}: {
  objects: BlueprintPlanObject[]
  includes?: BlueprintIncludeGroup[]
  children: (rows: BlueprintPlanObject[]) => React.ReactNode
}) {
  if (!includes?.length) return <>{children(objects)}</>
  return (
    <>
      {splitByInclude(objects, includes).map(([g, rows]) =>
        g === null ? (
          <div key="" className="space-y-4">
            {children(rows)}
          </div>
        ) : (
          <FoldableGroup
            key={g.path}
            name={g.path}
            label={includeLabel(g)}
            count={rows.length}
            // Folded, unless something in it needs a look.
            defaultOpen={rows.some((o) => o.errors.length > 0 || o.adoptable)}
          >
            <div className="space-y-4 pt-1 pl-4">{children(rows)}</div>
          </FoldableGroup>
        )
      )}
    </>
  )
}
