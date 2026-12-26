import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link, useRouterState } from "@tanstack/react-router"
import { Truck, X } from "lucide-react"

import { api } from "@/lib/api"
import type { DeliveryCard as Card } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { contentsText } from "@/components/delivery-bits"
import { Button } from "@/components/ui/button"

/** One corner card for every incoming delivery the reader was told about
 * and has not opened or closed (docs/features/deliveries.md#being-told).
 * Never blocks: it sits in the corner until opened or closed, and the
 * server remembers which. */
export function IncomingDeliveriesCard() {
  const { canDo } = useMe()
  const enabled = canDo("delivery", "view")
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["delivery-card"],
    queryFn: () => api<Card>("/api/deliveries/card/"),
    enabled,
    refetchInterval: 120_000,
    refetchOnWindowFocus: true,
    retry: false,
  })
  const close = useMutation({
    mutationFn: () =>
      api<Card>("/api/deliveries/card/close/", { method: "POST", body: "{}" }),
    onSuccess: (r) => qc.setQueryData(["delivery-card"], r),
  })
  const card = q.data
  if (!enabled || !card || card.deliveries === 0) return null
  // Out of the way on the deliveries pages themselves.
  if (pathname.startsWith("/deliveries")) return null

  const to = card.to ?? []
  const where = to.length === 1 ? to[0] : `${to.length} sites`
  const title =
    card.deliveries === 1
      ? `Delivery on the way to ${where}`
      : `${card.deliveries} deliveries on the way to ${where}`
  const link = card.first
    ? ({ to: "/deliveries/$id", params: { id: card.first } } as const)
    : ({ to: "/deliveries" } as const)

  return (
    <div
      role="status"
      className="fixed right-4 bottom-4 z-40 w-80 rounded-lg border border-border bg-popover p-3 text-popover-foreground shadow-lg"
    >
      <div className="flex items-start gap-2">
        <Truck className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
        <div className="grid min-w-0 flex-1 gap-1">
          <span className="text-[13px] font-medium">{title}</span>
          <span className="text-xs text-muted-foreground">
            {contentsText(card.devices ?? 0, card.parts ?? 0)}
          </span>
          <Link
            {...link}
            className="link mt-1 text-xs"
            onClick={() => close.mutate()}
          >
            Open
          </Link>
        </div>
        <Button
          writes="POST /api/deliveries/card/close/"
          size="icon"
          variant="ghost"
          className="h-6 w-6"
          aria-label="Close"
          disabled={close.isPending}
          onClick={() => close.mutate()}
        >
          <X className="h-3.5 w-3.5" />
        </Button>
      </div>
    </div>
  )
}
