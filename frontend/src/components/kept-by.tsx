import { Link } from "@tanstack/react-router"

import { toSetting } from "@/lib/settings-catalog"
import { useMe } from "@/lib/use-me"

/** Where the secret a form takes is kept: the store in use, by name, from the
 * server. One line, the same in every form. */
export function KeptBy({
  managed = true,
  inDatabase = false,
  store,
  label = true,
}: {
  /** Off: read from a path somebody manages themselves. */
  managed?: boolean
  /** Kept with the record itself, encrypted, whatever store is in use. */
  inDatabase?: boolean
  /** The store an existing secret was written to, when that is known. */
  store?: string
  /** False beside a checkbox that says "Kept by Danbyte" already. */
  label?: boolean
}) {
  const { me, canManageDeployment } = useMe()
  const kept = me.secret_store
  const where = inDatabase
    ? kept?.stores.local || "Danbyte's encrypted store"
    : (store && kept?.stores[store]) || kept?.in
  if (!kept && !inDatabase && managed) return null
  return (
    <div className="space-y-0.5 text-xs">
      {label && managed && <p className="font-medium">Kept by Danbyte</p>}
      <p className="text-muted-foreground">
        {!managed ? (
          "Read from a path you manage"
        ) : where ? (
          `In ${where}`
        ) : canManageDeployment ? (
          <>
            No secret store is set up.{" "}
            <Link {...toSetting("security.secrets")} className="link">
              Set one up
            </Link>
          </>
        ) : (
          "No secret store is set up. An administrator has to do that first."
        )}
      </p>
    </div>
  )
}
