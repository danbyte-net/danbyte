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
        Not tried against a real {product} yet. Look through the review before
        you accept anything, and report what is off.
      </InfoTip>
    </span>
  )
}
