import { useMe } from "@/lib/use-me"
import { useUrlEnum } from "@/lib/use-url-state"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { SegmentedTabs } from "@/components/segmented-tabs"

const TABS = ["edit", "history"] as const

/** The form of a user, group or permission with its change log beside it:
 * these have no page of their own to carry the tab. The form stays mounted, so
 * a look at the log loses nothing that was typed. Administrators only, as the
 * log itself (docs/features/change-log.md#access). */
export function AccessLogTabs({
  objectType,
  objectId,
  children,
}: {
  objectType: string
  objectId: string
  children: React.ReactNode
}) {
  const { canManage, canManageDeployment } = useMe()
  const [tab, setTab] = useUrlEnum("tab", "edit", TABS)
  if (!canManage && !canManageDeployment) return <>{children}</>
  return (
    <>
      <SegmentedTabs
        value={tab}
        onValueChange={setTab}
        items={[
          { value: "edit", label: "Edit" },
          { value: "history", label: "Change log" },
        ]}
        className="mb-4"
      />
      <div className={tab === "edit" ? "contents" : "hidden"}>{children}</div>
      {tab === "history" && (
        <ChangeLogPanel
          objectType={objectType}
          objectId={objectId}
          withObject
        />
      )}
    </>
  )
}
