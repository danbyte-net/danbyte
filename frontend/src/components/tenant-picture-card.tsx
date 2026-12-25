import { useQueryClient } from "@tanstack/react-query"

import type { Tenant, TenantPicker } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { FormSection } from "@/components/forms"
import { PictureUpload } from "@/components/picture-upload"
import { TenantTile } from "@/components/tenant-tile"

/** The tenant's picture, for superusers. It is saved at once, apart from the
 * form beside it: what is typed there stays. */
export function TenantPictureCard({ tenant }: { tenant: Tenant }) {
  const { me } = useMe()
  const qc = useQueryClient()
  if (!me.is_superuser) return null

  const saved = ({ picture }: TenantPicker) => {
    const same = <T extends { id: string | null }>(t: T): T =>
      t.id === tenant.id ? { ...t, picture } : t
    qc.setQueriesData<Tenant>({ queryKey: ["tenant"] }, (t) => t && same(t))
    // The switcher, without asking again.
    qc.setQueryData<TenantPicker | { id: null }>(
      ["tenant-active"],
      (t) => t && same(t)
    )
    qc.setQueryData<{ results: TenantPicker[] }>(
      ["tenants-picker"],
      (l) => l && { ...l, results: l.results.map(same) }
    )
    qc.invalidateQueries({ queryKey: ["tenants"] })
  }

  return (
    <FormSection title="Picture" card>
      <PictureUpload<TenantPicker>
        endpoint={`/api/tenants/${tenant.id}/picture/`}
        writes="/api/tenants/{}/picture/"
        has={!!tenant.picture}
        onChange={saved}
      >
        <TenantTile tenant={tenant} size="lg" />
      </PictureUpload>
    </FormSection>
  )
}
