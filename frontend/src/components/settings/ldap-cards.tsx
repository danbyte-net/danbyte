import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { TenantLdapSettings } from "@/lib/api"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import {
  DEPLOYMENT_LDAP,
  LdapDirectory,
  TENANT_LDAP,
} from "@/components/settings/ldap-directory"
import { LevelContext, useCardLevel } from "@/components/settings/levels"
import { useSettingsScopes } from "@/components/settings/use-settings-scopes"

/** The LDAP server for all tenants, or this tenant's own. The two are not a
 * default and its exception: a tenant's own is asked first, the common one
 * after it. The three cards are one server's, so they share the choice. */
export function LdapCards() {
  const held = useSettingsScopes()
  const own = useQuery({
    queryKey: [TENANT_LDAP.cacheKey],
    queryFn: () => api<TenantLdapSettings>(TENANT_LDAP.settings),
    enabled: held.tenant,
  })
  const { levels, level, setLevel } = useCardLevel(
    "LDAP server",
    ["deployment", "tenant"],
    held.tenant ? own.data?.override_ldap : false
  )
  if (own.isError) return <QueryError error={own.error} />
  if (!level) return <Loading />
  return (
    <LevelContext.Provider value={{ levels, value: level, onChange: setLevel }}>
      {level === "deployment" ? (
        <LdapDirectory key="deployment" endpoints={DEPLOYMENT_LDAP} />
      ) : (
        <LdapDirectory key="tenant" endpoints={TENANT_LDAP} tenantMode />
      )}
    </LevelContext.Provider>
  )
}
