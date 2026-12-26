import { useState } from "react"
import { Rocket } from "lucide-react"

import { useMe } from "@/lib/use-me"
import { OutsideSet } from "@/components/change-sets/outside-set"
import { Button } from "@/components/ui/button"
import { DeployBlueprintWizard } from "@/components/blueprints/deploy-wizard"

/** "Deploy blueprint" and its wizard. Shown to anyone holding `deploy` on
 * blueprints; the site is checked by the wizard's review. */
export function DeployBlueprintButton({
  blueprintId,
  siteId,
  variant = "default",
}: {
  blueprintId?: string
  siteId?: string
  variant?: "default" | "outline"
}) {
  const { canDo } = useMe()
  const [open, setOpen] = useState(false)
  if (!canDo("blueprint", "deploy")) return null
  return (
    <>
      <OutsideSet what="Blueprint deployments">
        {(blocked) => (
          <Button
            writes="POST /api/blueprints/{}/stage/"
            disabled={blocked}
            size="sm"
            variant={variant}
            onClick={() => setOpen(true)}
          >
            <Rocket className="h-3.5 w-3.5" /> Deploy blueprint
          </Button>
        )}
      </OutsideSet>
      <DeployBlueprintWizard
        open={open}
        onOpenChange={setOpen}
        blueprintId={blueprintId}
        siteId={siteId}
      />
    </>
  )
}
