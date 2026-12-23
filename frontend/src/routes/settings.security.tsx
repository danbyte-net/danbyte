import { createFileRoute } from "@tanstack/react-router"

import { PersonalLoginsRules } from "@/components/settings/personal-logins-rules"
import { ProveSettingCard } from "@/components/settings/prove-setting-card"
import {
  SecretStoreCard,
  SessionsCard,
  SshTerminalCard,
} from "@/components/settings/security-cards"
import { SettingsGrid } from "@/components/settings/settings-card"
import { SettingsPage } from "@/components/settings/settings-page"
import { TokenSecretsCard } from "@/components/settings/token-secrets-card"

export const Route = createFileRoute("/settings/security")({
  component: () => (
    <SettingsPage page="security">
      <SettingsGrid>
        <SessionsCard />
        <ProveSettingCard />
        <SshTerminalCard />
        <PersonalLoginsRules />
        <TokenSecretsCard />
        <SecretStoreCard />
      </SettingsGrid>
    </SettingsPage>
  ),
})
