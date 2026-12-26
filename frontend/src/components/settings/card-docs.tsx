import { useContext } from "react"
import { BookOpen } from "lucide-react"

import { cardAnchor } from "@/lib/card-anchor"
import { docsUrl } from "@/lib/docs"
import { SETTINGS_CARDS } from "@/lib/settings-catalog"
import { IconTip } from "@/components/icon-tip"
import { SettingsPageContext } from "@/components/settings/levels"

// No literal: the settings search takes a card's labels for its fields.
const TIP = "Docs"

/** The way to what the docs say about a card (`docs` in the catalog); nothing
 * where there is no more than the list of settings. */
export function CardDocs({ title }: { title: string }) {
  const page = useContext(SettingsPageContext)
  const docs = SETTINGS_CARDS.find(
    (c) => c.page === page && cardAnchor(c.label) === cardAnchor(title)
  )?.docs
  if (!docs) return null
  return (
    <IconTip label={TIP}>
      <a
        href={docsUrl(docs)}
        target="_blank"
        rel="noreferrer"
        aria-label={`Docs: ${title}`}
        className="shrink-0 text-muted-foreground/60 hover:text-foreground"
      >
        <BookOpen className="size-3.5" />
      </a>
    </IconTip>
  )
}
