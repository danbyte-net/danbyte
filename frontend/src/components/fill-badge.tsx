import { Badge } from "@/components/ui/badge"

/** How full a cable pathway is, of its fill limit. */
export function FillBadge({ share }: { share: number }) {
  return (
    <Badge
      variant={
        share >= 1 ? "destructive" : share >= 0.7 ? "warning" : "secondary"
      }
      className="num shrink-0"
    >
      {Math.round(share * 100)} % full
    </Badge>
  )
}
