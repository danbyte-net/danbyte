import { useQuery } from "@tanstack/react-query"
import type { QueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { ChevronDown, Server } from "lucide-react"

import { api } from "@/lib/api"
import type { AddressHostStart } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// The device or VM behind an address a scan found open ports on: a person adds
// it, with the name and site the scan knows, and it gets the address and the
// services on it.

/** What the reader may add for an address; both need changing the address. */
function useMayAdd() {
  const { canDo } = useMe()
  const change = canDo("ipaddress", "change")
  return {
    device: change && canDo("device", "add"),
    vm: change && canDo("virtualmachine", "add"),
  }
}

/** "Add as" with a device or a VM, a button on the page of the address; in a
 * row of findings one icon. */
export function AddHostMenu({
  ipId,
  icon = false,
}: {
  ipId: string
  icon?: boolean
}) {
  const may = useMayAdd()
  if (!may.device && !may.vm) return null
  const items = (
    <DropdownMenuContent align="end">
      {may.device && (
        <DropdownMenuItem asChild>
          <Link to="/devices/new" search={{ address: ipId }}>
            Device
          </Link>
        </DropdownMenuItem>
      )}
      {may.vm && (
        <DropdownMenuItem asChild>
          <Link to="/virtual-machines/new" search={{ address: ipId }}>
            Virtual machine
          </Link>
        </DropdownMenuItem>
      )}
    </DropdownMenuContent>
  )
  if (!icon)
    return (
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button size="sm" variant="outline">
            <Server className="h-3.5 w-3.5" /> Add as
            <ChevronDown className="h-3.5 w-3.5" />
          </Button>
        </DropdownMenuTrigger>
        {items}
      </DropdownMenu>
    )
  return (
    <DropdownMenu>
      <Tooltip>
        <TooltipTrigger asChild>
          <DropdownMenuTrigger asChild>
            <Button
              size="icon"
              variant="ghost"
              className="size-7"
              aria-label="Add as"
            >
              <Server className="size-4" />
            </Button>
          </DropdownMenuTrigger>
        </TooltipTrigger>
        <TooltipContent variant="panel">Add as device or VM</TooltipContent>
      </Tooltip>
      {items}
    </DropdownMenu>
  )
}

/** What the form of a new device or VM starts from, for an address. */
export function useAddressStart(
  ipId: string | undefined,
  kind: "device" | "virtual-machine"
) {
  return useQuery({
    // Not under "discovery": saving refreshes that, and by then it has a host.
    queryKey: ["address-host", ipId],
    queryFn: () =>
      api<AddressHostStart>(`/api/discovery/addresses/${ipId}/${kind}/`),
    enabled: !!ipId,
    // The form starts from it once.
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
  })
}

/** The form page's subtitle. */
export function startedFrom(start: AddressHostStart): string {
  const from = { dns: "DNS", certificate: "its certificate", "": "" }[
    start.name_from
  ]
  return (
    `Gets ${start.ip_address} as its primary address.` +
    (from ? ` The name is from ${from}.` : "")
  )
}

/** What shows an address, its services and its findings, once it has a host. */
export function invalidateAddressHost(qc: QueryClient) {
  for (const key of ["discovery", "ip", "ips", "services", "services-list"])
    void qc.invalidateQueries({ queryKey: [key] })
}
