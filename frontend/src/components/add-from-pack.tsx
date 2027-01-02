import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { Package } from "lucide-react"

import { api } from "@/lib/api"
import type { ModelPackLimits } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { ModelPackInstallDialog } from "@/components/model-pack-install-dialog"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

/** On the list of something 3D model packs bring (racks, cabinets, cable
 * managers): the way to the library and to installing a pack. */
export function AddFromPack() {
  const { canDo } = useMe()
  const canView = canDo("devicetype", "view")
  const [installing, setInstalling] = useState(false)
  // Same gate as DCIM → Device library: the server says who may install.
  const limits = useQuery({
    queryKey: ["model-packs", "limits"],
    queryFn: () => api<ModelPackLimits>("/api/model-packs/limits/"),
    enabled: canView,
  })
  if (!limits.data?.can_install) return null
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button size="sm" variant="outline">
            <Package className="h-3.5 w-3.5" /> Add from pack
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem asChild>
            <Link to="/device-library/browse">Browse library</Link>
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => setInstalling(true)}>
            Install pack…
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <ModelPackInstallDialog open={installing} onOpenChange={setInstalling} />
    </>
  )
}
