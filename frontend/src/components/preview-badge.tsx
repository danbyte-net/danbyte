import { Badge } from "@/components/ui/badge"
import { InfoTip } from "@/components/ui/info-tip"

/** For an integration nobody has tried against the real product yet. */
export function PreviewBadge({ product }: { product: string }) {
  return (
    <span className="inline-flex items-center gap-1">
      <Badge variant="info" className="whitespace-nowrap">
        Preview
      </Badge>
      <InfoTip>
        Not tested with a real {product} yet. Check what it wants to import
        before you accept it, and tell us what is wrong.
      </InfoTip>
    </span>
  )
}
