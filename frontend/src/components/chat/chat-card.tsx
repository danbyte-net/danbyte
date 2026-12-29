import { Link } from "@tanstack/react-router"
import { ExternalLink, MapPin } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ColorBadge } from "@/components/cells/color-badge"
import { TagList } from "@/components/cells/tag-list"
import type { Tag } from "@/lib/api"

export interface ChatCardFact {
  label: string
  value: string
  url?: string | null
}

export interface ChatCardData {
  type: string
  type_label?: string
  tags?: Tag[]
  id: string
  title: string
  url?: string | null
  description?: string
  status?: { name: string; color: string } | null
  image?: string | null
  latitude?: number | null
  longitude?: number | null
  facts: ChatCardFact[]
  created?: boolean
  updated?: boolean
  /** Went into a change set instead of live. */
  proposed?: "create" | "update" | "delete" | null
  change_set?: { id: string; name: string } | null
  /** A rule that isn't saved yet: `url` opens it in its form. */
  draft?: string
}

const PROPOSED = {
  create: "proposed",
  update: "change proposed",
  delete: "delete proposed",
}

const TYPE_LABEL: Record<string, string> = {
  device: "Device",
  virtualmachine: "Virtual machine",
  site: "Site",
  rack: "Rack",
  cabinet: "Cabinet",
  prefix: "Prefix",
  ipaddress: "IP address",
  cluster: "Cluster",
  circuit: "Circuit",
  vlan: "VLAN",
  devicetype: "Device type",
  compliancerule: "Compliance rule",
  tagrule: "Automatic tag",
}

/** The object an answer is about, rendered rather than described: a picture
 * of the model where there is one, where it sits, and a way through to it. */
export function ChatCard({ card }: { card: ChatCardData }) {
  const placed = card.latitude != null && card.longitude != null
  return (
    <div className="overflow-hidden rounded-lg border border-border bg-card">
      <div className="flex items-start gap-3 p-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge variant="secondary">
              {TYPE_LABEL[card.type] ?? (card.type_label || card.type)}
            </Badge>
            {card.draft && <Badge variant="outline">not saved</Badge>}
            {card.created && <Badge variant="success">created</Badge>}
            {card.updated && !card.created && (
              <Badge variant="warning">updated</Badge>
            )}
            {card.proposed && (
              <Badge variant="info">{PROPOSED[card.proposed]}</Badge>
            )}
            {card.status && (
              <ColorBadge name={card.status.name} color={card.status.color} />
            )}
          </div>
          <div className="mt-1 flex items-center gap-1.5">
            {card.url && !card.draft ? (
              <Link to={card.url} className="link text-[13px] font-medium">
                {card.title}
              </Link>
            ) : (
              <span className="text-[13px] font-medium">{card.title}</span>
            )}
            {card.url && !card.draft && (
              <ExternalLink className="h-3 w-3 shrink-0 text-muted-foreground" />
            )}
          </div>
          {card.description && (
            <p className="mt-0.5 text-[12px] text-muted-foreground">
              {card.description}
            </p>
          )}
        </div>
        {card.image && (
          <img
            src={card.image}
            alt=""
            className="h-12 w-28 shrink-0 rounded border border-border object-contain"
          />
        )}
      </div>

      {!!card.tags?.length && (
        <TagList
          tags={card.tags}
          className="border-t border-border px-3 py-2"
        />
      )}

      {card.facts.length > 0 && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 border-t border-border px-3 py-2 text-[12px]">
          {card.facts.map((fact) => (
            <FactRow key={fact.label} fact={fact} />
          ))}
        </dl>
      )}

      {card.draft && card.url && (
        <div className="border-t border-border px-3 py-2">
          <Button variant="outline" size="xs" asChild>
            <Link
              to={card.url.split("?")[0]}
              search={{ draft: card.draft } as never}
            >
              Open in the form
            </Link>
          </Button>
        </div>
      )}

      {card.change_set && (
        <div className="flex items-center gap-1.5 border-t border-border px-3 py-2 text-[12px]">
          <span className="text-muted-foreground">For review in</span>
          <Link
            to="/change-sets/$id"
            params={{ id: card.change_set.id }}
            className="link min-w-0 truncate font-medium"
          >
            {card.change_set.name}
          </Link>
        </div>
      )}

      {placed && (
        <a
          href={`https://www.openstreetmap.org/?mlat=${card.latitude}&mlon=${card.longitude}#map=13/${card.latitude}/${card.longitude}`}
          target="_blank"
          rel="noreferrer"
          className="flex items-center gap-1.5 border-t border-border px-3 py-2 text-[11px] text-muted-foreground hover:bg-muted/50"
        >
          <MapPin className="h-3 w-3" />
          {card.latitude?.toFixed(4)}, {card.longitude?.toFixed(4)}
          <span className="ml-auto">Open map</span>
        </a>
      )}
    </div>
  )
}

function FactRow({ fact }: { fact: ChatCardFact }) {
  return (
    <>
      <dt className="text-muted-foreground">{fact.label}</dt>
      <dd className="min-w-0 truncate">
        {fact.url ? (
          <Link to={fact.url} className="link">
            {fact.value}
          </Link>
        ) : (
          fact.value
        )}
      </dd>
    </>
  )
}
