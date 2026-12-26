import { useEffect, useRef, useState } from "react"
import type { ReactNode } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import type { QueryClient } from "@tanstack/react-query"

import {
  isRunActive,
  RunPanel,
  useBackgroundRun,
} from "@/components/background-run"
import { EmptyState } from "@/components/empty-state"
import { TenantTile } from "@/components/tenant-tile"
import { Button } from "@/components/ui/button"
import { Combobox } from "@/components/ui/combobox"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { apiAll } from "@/lib/api-all"
import type { TenantPicker } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { useSwitchTenant } from "@/lib/use-switch-tenant"

/** A large tenant on its way out. It goes on when this is closed. */
export function TenantDeletingDialog({
  runId,
  name,
  onClose,
}: {
  runId: string
  name: string
  onClose: (deleted: boolean) => void
}) {
  const qc = useQueryClient()
  const { data: run } = useBackgroundRun(runId)
  const active = !run || isRunActive(run)
  const deleted = run?.state === "done"
  const was = useRef(true)
  useEffect(() => {
    // A tenant that is gone is not asked for again.
    if (was.current && !active) refreshTenants(qc, deleted)
    was.current = active
  }, [active, deleted, qc])
  return (
    <Dialog open onOpenChange={(o) => !o && onClose(deleted)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete tenant {name}</DialogTitle>
        </DialogHeader>
        <RunPanel
          id={runId}
          hint="It goes on when you close this. You get a notification."
        />
        <DialogFooter>
          <Button variant="outline" onClick={() => onClose(deleted)}>
            Close
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function refreshTenants(qc: QueryClient, deleted = false) {
  const keys = ["tenants", "tenants-picker", "me"]
  for (const key of deleted ? keys : [...keys, "tenant"])
    void qc.invalidateQueries({ queryKey: [key] })
}

/** The pages that work without a tenant: where the run is followed and
 * another tenant is chosen. */
const OPEN = /^\/(tenants|import\/runs)(\/|$)/

/**
 * Whoever is in a tenant that is being deleted is told so, instead of a page
 * whose every request is refused. It stays until they choose another one:
 * nobody is moved to another tenant without a word.
 */
export function TenantDeletingGate({
  pathname,
  children,
}: {
  pathname: string
  children: ReactNode
}) {
  const { me } = useMe()
  const qc = useQueryClient()
  const [was, setWas] = useState<{ id: string; name: string } | null>(null)
  const now = me.tenant_deleting ?? null
  if (now && now.id !== was?.id) setWas(now)
  // It was not deleted after all.
  if (!now && was && me.active_tenant?.id === was.id) setWas(null)

  const going = !!now
  useEffect(() => {
    if (!going) return
    const again = setInterval(
      () => void qc.invalidateQueries({ queryKey: ["me"] }),
      5000
    )
    return () => clearInterval(again)
  }, [going, qc])

  if (!was || OPEN.test(pathname)) return children
  return (
    <div className="p-4 lg:p-6">
      <EmptyState
        title={`${was.name} ${going ? "is being deleted" : "was deleted"}.`}
      >
        <ChooseTenant />
      </EmptyState>
    </div>
  )
}

function ChooseTenant() {
  const list = useQuery({
    queryKey: ["tenants-picker"],
    queryFn: () => apiAll<TenantPicker>("/api/tenants/?picker=1"),
    staleTime: 0,
  })
  const go = useSwitchTenant()
  const tenants = (list.data?.results ?? []).filter((t) => t.is_active)
  if (!list.data) return null
  if (!tenants.length) return "There is no other tenant for you."
  return (
    <>
      Choose another tenant to go on.
      <div className="mx-auto mt-3 w-72 text-left">
        <Combobox
          aria-label="Tenant"
          value=""
          onChange={(id) => id && go.mutate({ id })}
          options={tenants.map((t) => ({
            value: t.id,
            label: t.name,
            leading: <TenantTile tenant={t} size="sm" />,
          }))}
          placeholder="Tenant"
          searchPlaceholder="Search tenants…"
          emptyText="No matches."
          disabled={go.isPending}
        />
      </div>
    </>
  )
}
