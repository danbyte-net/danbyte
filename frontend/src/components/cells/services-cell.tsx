import { Link } from "@tanstack/react-router"

import type { SoftwareService } from "@/lib/api"
import { servicePortsLabel } from "@/components/service-ports-field"
import { Button } from "@/components/ui/button"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { dash } from "@/components/cells/dash"

/** As many stand in the cell; more open from their count. */
const SHOWN = 3

function One({ service: s }: { service: SoftwareService }) {
  return (
    <span className="inline-flex items-baseline gap-1.5 whitespace-nowrap">
      <Link to="/services/$id" params={{ id: s.id }} className="link">
        {s.name}
      </Link>
      <span className="font-mono text-xs text-muted-foreground">
        {servicePorts(s)}
      </span>
    </span>
  )
}

const servicePorts = (s: SoftwareService) =>
  servicePortsLabel(s.protocol_ports ?? {}, s.protocol, s.ports)

/** "http tcp/80, https tcp/443", for a file or a search. */
export const servicesText = (services: readonly SoftwareService[]) =>
  services.map((s) => `${s.name} ${servicePorts(s)}`).join(", ")

/** The services a program answers on. */
export function ServicesCell({
  services,
}: {
  services: readonly SoftwareService[]
}) {
  if (services.length === 0) return dash
  if (services.length <= SHOWN)
    return (
      <span className="flex flex-wrap gap-x-3 gap-y-0.5">
        {services.map((s) => (
          <One key={s.id} service={s} />
        ))}
      </span>
    )
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button size="xs" variant="outline" className="num">
          {services.length} services
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-auto max-w-sm p-3">
        <ul className="grid max-h-72 gap-1 overflow-y-auto text-sm">
          {services.map((s) => (
            <li key={s.id}>
              <One service={s} />
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  )
}
