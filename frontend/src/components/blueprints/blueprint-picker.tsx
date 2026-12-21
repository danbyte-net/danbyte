import { useMemo } from "react"

import { ObjectPicker } from "@/components/object-picker"
import type {
  ObjectPickerProps,
  ObjectPickerSpec,
} from "@/components/object-picker"

/** The `?picker=1` shape of a blueprint. */
export interface BlueprintMini {
  id: string
  numid: number | null
  name: string
  slug: string
  version: number
  summary_text: string
}

const ENDPOINT = "/api/blueprints/"

/** The `?…` that narrows a list of blueprints to the ones a blueprint
 * may include: global ones for a global blueprint (`site` null), global
 * ones and its site's for a local one. */
export function includableQuery(site: string | null): string {
  return site ? `usable_at=${site}` : "global=1"
}

/** The blueprint preset of ObjectPicker: the blueprints the caller can see,
 * narrowed by `query` (see includableQuery). */
export function BlueprintPicker({
  label = "Blueprint",
  query = "",
  ...rest
}: Omit<ObjectPickerProps, "label"> & { label?: string; query?: string }) {
  const spec = useMemo<ObjectPickerSpec<BlueprintMini, BlueprintMini>>(
    () => ({
      noun: "blueprint",
      pickerEndpoint: `${ENDPOINT}?picker=1${query ? `&${query}` : ""}`,
      pickerQueryKey: ["blueprints-picker", query],
      optionState: (b) => ({ hint: `v${b.version}` }),
      detailEndpoint: (id) => `${ENDPOINT}${id}/`,
      detailQueryKey: (id) => ["blueprint", id],
      listEndpoint: query ? `${ENDPOINT}?${query}` : ENDPOINT,
      searchHint: "Search name…",
      filters: [],
      columns: [
        { header: "Name", cell: (b) => b.name },
        {
          header: "Version",
          cell: (b) => (
            <span className="text-muted-foreground">v{b.version}</span>
          ),
        },
        {
          header: "Makes",
          cell: (b) => (
            <span className="text-muted-foreground">
              {b.summary_text || "-"}
            </span>
          ),
        },
      ],
    }),
    [query]
  )
  return (
    <ObjectPicker<BlueprintMini, BlueprintMini>
      spec={spec}
      label={label}
      allSites
      {...rest}
    />
  )
}
