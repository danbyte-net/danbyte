import type { ReactNode } from "react"
import { Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { DeviceUps } from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { energyText, minutesText, wattsText } from "@/lib/ups"
import { Badge } from "@/components/ui/badge"
import { InfoTip } from "@/components/ui/info-tip"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Section } from "@/components/ui/section"

const num = (v: ReactNode) => <span className="num">{v}</span>
const count = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`

function runtimeText(r: NonNullable<DeviceUps["runtime"]>) {
  return `${r.at_least ? "at least " : ""}${minutesText(r.minutes)}`
}

/** The device overview's *UPS* card (docs/dcim/ups.md): what it can carry,
 * what hangs on it, its batteries and how long they last. */
export function DeviceUpsCard({ deviceId }: { deviceId: string }) {
  const { formatDate } = useDateFormat()
  const q = useQuery({
    queryKey: ["device-ups", deviceId],
    queryFn: () =>
      api<{ ups: DeviceUps | null }>(`/api/devices/${deviceId}/ups/`),
  })
  const title = q.data?.ups?.kind === "battery" ? "Battery cabinet" : "UPS"
  if (q.isLoading)
    return (
      <Section title={title} boxed>
        <Loading />
      </Section>
    )
  if (q.isError) return <QueryError error={q.error} />
  const u = q.data?.ups
  if (!u) return null

  const rows: KvRow[] = []
  if (u.kind === "ups" && u.load) {
    const pct = u.load_pct
    const over =
      u.one_lost_kw != null && u.load.allocated_w / 1000 > u.one_lost_kw
    rows.push(
      {
        label: "Rated",
        value:
          u.rated_kw != null
            ? num(
                `${u.rated_kw} kW${
                  u.power_modules
                    ? `, ${count(u.power_modules, "power module")}`
                    : ""
                }`
              )
            : dash,
      },
      {
        label: "Load",
        value: (
          <span className="inline-flex flex-wrap items-center gap-2">
            {num(
              `${wattsText(u.load.allocated_w)}, ${count(u.load.devices, "device")}`
            )}
            {pct != null && (
              <Badge
                variant={
                  pct > 100 ? "destructive" : pct > 80 ? "warning" : "secondary"
                }
              >
                {pct} %
              </Badge>
            )}
            <InfoTip>
              The allocated draw of every power port that gets its power from
              this UPS, through PDUs and power panels too.
              {u.load.no_draw > 0 &&
                ` ${count(u.load.no_draw, "power port")} without an allocated draw.`}
              {u.load.open_feeds > 0 &&
                ` ${count(u.load.open_feeds, "power feed")} without a cable.`}
            </InfoTip>
          </span>
        ),
      }
    )
    if (u.one_lost_kw != null)
      rows.push({
        label: "One module lost",
        value: (
          <span className="inline-flex items-center gap-2">
            {num(`${u.one_lost_kw} kW left`)}
            {over && <Badge variant="destructive">Less than the load</Badge>}
          </span>
        ),
      })
  }
  rows.push({
    label: "Batteries",
    value: u.strings ? (
      num(`${count(u.strings, "string")}${u.wh ? `, ${energyText(u.wh)}` : ""}`)
    ) : (
      <span className="text-muted-foreground">None</span>
    ),
  })
  u.batteries.forEach((b, i) => {
    for (const g of b.incomplete)
      rows.push({
        label: g.group,
        value: (
          <span className="inline-flex flex-wrap items-center gap-2">
            <Badge variant="warning">
              {g.fitted} of {g.bays} fitted
            </Badge>
            {i > 0 && (
              <span className="text-muted-foreground">
                in {b.device?.name ?? "a hidden cabinet"}
              </span>
            )}
          </span>
        ),
      })
  })
  const cabinets = u.batteries.slice(1)
  if (cabinets.length)
    rows.push({
      label: "Battery cabinets",
      value: (
        <span className="inline-flex flex-wrap gap-x-2">
          {cabinets.map((c, i) =>
            c.device ? (
              <Link
                key={c.device.id}
                to="/devices/$id"
                params={{ id: c.device.id }}
                className="link font-mono"
              >
                {c.device.name}
              </Link>
            ) : (
              <span key={i} className="text-muted-foreground">
                Hidden
              </span>
            )
          )}
        </span>
      ),
    })
  if (u.kind === "ups")
    rows.push({
      label: "Runtime",
      value:
        u.runtime || u.runtime_full ? (
          num(
            [
              u.runtime && `${runtimeText(u.runtime)} at this load`,
              u.runtime_full && `${runtimeText(u.runtime_full)} at full load`,
            ]
              .filter(Boolean)
              .join(", ")
          )
        ) : (
          <span className="inline-flex items-center gap-1.5">
            {dash}
            <InfoTip>
              {!u.strings
                ? "No battery string is complete."
                : u.has_table
                  ? "The load is outside the type's runtime table, or nothing is connected."
                  : `The type has no runtime for ${count(u.strings, "string")}.`}
            </InfoTip>
          </span>
        ),
    })
  if (u.replace_by)
    rows.push({
      label: "Replace batteries by",
      value: num(formatDate(u.replace_by)),
    })
  if (u.panels?.length)
    rows.push({
      label: "Power panels",
      value: (
        <span className="inline-flex flex-wrap gap-x-2">
          {u.panels.map((p) => (
            <Link
              key={p.id}
              to="/power-panels/$id"
              params={{ id: p.id }}
              className="link"
            >
              {p.name}
            </Link>
          ))}
        </span>
      ),
    })
  return <KvCard title={title} rows={rows} />
}
