import { useEffect, useState } from "react"

import type { SiteAccessSee } from "@/lib/api"
import { FormCheckbox } from "@/components/forms"

import { useSiteAccessPreview } from "./site-access"
import { SiteAccessPreviewList } from "./site-access-fields"

/** **Create a local IT group** on the Add site form, with the group the site
 * being typed would get. */
export function SiteAccessNew({
  name,
  see,
  checked,
  onChange,
}: {
  name: string
  see: SiteAccessSee
  checked: boolean
  onChange: (v: boolean) => void
}) {
  // Asked for once the typing pauses.
  const [settled, setSettled] = useState(name)
  useEffect(() => {
    const t = setTimeout(() => setSettled(name), 300)
    return () => clearTimeout(t)
  }, [name])
  const site = settled.trim()
  const preview = useSiteAccessPreview(
    checked && site ? { new_site: site, see, remember: false } : null
  )
  return (
    <div className="grid gap-3">
      <FormCheckbox
        label="Create a local IT group"
        checked={checked}
        onChange={onChange}
      />
      {checked && site && <SiteAccessPreviewList preview={preview} />}
    </div>
  )
}
