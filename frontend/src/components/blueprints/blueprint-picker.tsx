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

/** The blueprint preset of ObjectPicker: the blueprints the caller can see. */
export function BlueprintPicker({
  label = "Blueprint",
  ...rest
}: Omit<ObjectPickerProps, "label"> & { label?: string }) {
  const spec = useMemo<ObjectPickerSpec<BlueprintMini, BlueprintMini>>(
    () => ({
      noun: "blueprint",
      pickerEndpoint: `${ENDPOINT}?picker=1`,
      pickerQueryKey: ["blueprints-picker"],
      optionState: (b) => ({ hint: `v${b.version}` }),
      detailEndpoint: (id) => `${ENDPOINT}${id}/`,
      detailQueryKey: (id) => ["blueprint", id],
      listEndpoint: ENDPOINT,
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
    []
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
