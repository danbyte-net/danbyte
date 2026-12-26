import { useEffect, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Copy } from "lucide-react"

import { api } from "@/lib/api"
import type { ServiceNowSetupScripts } from "@/lib/api"
import { copyWithToast } from "@/lib/clipboard"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { FormText } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"

// The server checks this too; here it only saves a refused request.
const USER_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$/

type Script = "setup" | "undo"

/** The scripts an admin pastes into ServiceNow. Needs no saved connection. */
export function ServiceNowSetupScriptDialog({
  onOpenChange,
}: {
  onOpenChange: (open: boolean) => void
}) {
  const [which, setWhich] = useState<Script>("setup")
  const [user, setUser] = useState("danbyte.sync")
  const [asked, setAsked] = useState(user)
  const valid = USER_NAME.test(user)

  useEffect(() => {
    if (!valid) return
    const t = setTimeout(() => setAsked(user), 300)
    return () => clearTimeout(t)
  }, [user, valid])

  const q = useQuery({
    queryKey: ["servicenow-setup-script", asked],
    queryFn: () =>
      api<ServiceNowSetupScripts>(
        `/api/servicenow-connections/setup-script/?${new URLSearchParams({ user: asked })}`
      ),
  })
  // Never a script for another name than the one in the field.
  const script =
    valid && q.data && q.data.user === user ? q.data[which] : undefined

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent size="3xl" className="w-0">
        <DialogHeader>
          <DialogTitle>ServiceNow setup script</DialogTitle>
        </DialogHeader>
        <div className="min-w-0 space-y-4">
          <SegmentedTabs<Script>
            label="Script"
            value={which}
            onValueChange={setWhich}
            items={[
              { value: "setup", label: "Setup" },
              { value: "undo", label: "Undo" },
            ]}
          />
          {which === "setup" && (
            <FormText
              label="ServiceNow user"
              value={user}
              onChange={setUser}
              mono
              autoComplete="off"
              error={
                valid ? undefined : "Letters, digits, dots, dashes, underscores"
              }
            />
          )}
          {q.isError ? (
            <QueryError error={q.error} />
          ) : script ? (
            <pre
              tabIndex={0}
              className="h-64 overflow-auto rounded-md border border-border bg-muted/40 p-3 font-mono text-xs"
            >
              {script}
            </pre>
          ) : (
            <div className="h-64 rounded-md border border-border">
              {valid && <Loading />}
            </div>
          )}
          <ol className="list-decimal space-y-1 pl-5 text-xs text-muted-foreground">
            <li>In ServiceNow, elevate your role to security_admin.</li>
            <li>
              System Definition → Scripts - Background: paste, scope global, run
              outside working hours. It clears the instance's caches.
            </li>
            {which === "setup" && (
              <>
                <li>
                  System OAuth → Application Registry → New → New Inbound
                  Integration Experience → Client credentials grant. User{" "}
                  <span className="font-mono">{valid ? user : "…"}</span>, scope{" "}
                  <span className="font-mono">useraccount</span>.
                </li>
                <li>Copy the client ID and secret into the connection.</li>
              </>
            )}
          </ol>
          <div className="flex justify-end">
            <Button
              type="button"
              disabled={!script}
              onClick={() =>
                script && void copyWithToast(script, "Script copied")
              }
            >
              <Copy className="h-3.5 w-3.5" /> Copy script
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
