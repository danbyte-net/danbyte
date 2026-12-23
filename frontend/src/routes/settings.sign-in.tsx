import { createFileRoute } from "@tanstack/react-router"

import { LdapCards } from "@/components/settings/ldap-cards"
import { SettingsPage } from "@/components/settings/settings-page"
import { SingleSignOn } from "@/components/settings/single-sign-on"

export const Route = createFileRoute("/settings/sign-in")({
  component: () => (
    <SettingsPage
      page="sign-in"
      tabs={[
        { value: "ldap", label: "LDAP", cards: <LdapCards /> },
        { value: "sso", label: "Single sign-on", cards: <SingleSignOn /> },
      ]}
    />
  ),
})
